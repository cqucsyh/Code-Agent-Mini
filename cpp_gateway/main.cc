#include <drogon/drogon.h>

#include <curl/curl.h>

#include <atomic>
#include <condition_variable>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

namespace {

std::string getenv_or(const char* key, const std::string& def) {
  const char* v = std::getenv(key);
  if (!v || !*v) return def;
  return std::string(v);
}

struct CurlResponse {
  long status{0};
  std::string body;
  std::string error;
};

size_t write_to_string(char* ptr, size_t size, size_t nmemb, void* userdata) {
  auto* s = static_cast<std::string*>(userdata);
  s->append(ptr, ptr + (size * nmemb));
  return size * nmemb;
}

CurlResponse http_post_json(const std::string& url, const std::string& json_body, long timeout_ms) {
  CurlResponse out;

  CURL* curl = curl_easy_init();
  if (!curl) {
    out.error = "curl_easy_init failed";
    return out;
  }

  curl_easy_setopt(curl, CURLOPT_URL, url.c_str());
  curl_easy_setopt(curl, CURLOPT_POST, 1L);
  curl_easy_setopt(curl, CURLOPT_POSTFIELDS, json_body.c_str());
  curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, static_cast<long>(json_body.size()));
  curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, write_to_string);
  curl_easy_setopt(curl, CURLOPT_WRITEDATA, &out.body);
  curl_easy_setopt(curl, CURLOPT_TIMEOUT_MS, timeout_ms);
  curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT_MS, timeout_ms);

  struct curl_slist* headers = nullptr;
  headers = curl_slist_append(headers, "Content-Type: application/json");
  headers = curl_slist_append(headers, "Accept: application/json");
  curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);

  CURLcode rc = curl_easy_perform(curl);
  if (rc != CURLE_OK) {
    out.error = curl_easy_strerror(rc);
  }

  curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &out.status);

  curl_slist_free_all(headers);
  curl_easy_cleanup(curl);
  return out;
}

struct StreamState {
  std::mutex mu;
  std::condition_variable cv;
  std::deque<std::string> q;
  std::atomic<bool> stopped{false};
  std::atomic<bool> finished{false};
  std::string curl_error;

  void push(std::string chunk) {
    {
      std::lock_guard<std::mutex> lock(mu);
      q.emplace_back(std::move(chunk));
    }
    cv.notify_one();
  }

  void close() {
    finished.store(true, std::memory_order_relaxed);
    cv.notify_all();
  }
};

size_t write_to_queue(char* ptr, size_t size, size_t nmemb, void* userdata) {
  auto* st = static_cast<StreamState*>(userdata);
  if (!st) return 0;
  if (st->stopped.load(std::memory_order_relaxed)) return 0;
  const size_t n = size * nmemb;
  st->push(std::string(ptr, n));
  return n;
}

}  // namespace

int main() {
  curl_global_init(CURL_GLOBAL_ALL);

  const std::string worker_url = getenv_or("WORKER_URL", "http://127.0.0.1:8001");
  const std::string rate_limiter_url = getenv_or("RATE_LIMITER_URL", "http://127.0.0.1:8081");
  const long timeout_ms = std::stol(getenv_or("GATEWAY_HTTP_TIMEOUT_MS", "30000"));

  drogon::app().registerHandler(
      "/api/health",
      [](const drogon::HttpRequestPtr&, std::function<void(const drogon::HttpResponsePtr&)>&& cb) {
        Json::Value v;
        v["ok"] = true;
        auto resp = drogon::HttpResponse::newHttpJsonResponse(v);
        cb(resp);
      },
      {drogon::Get});

  drogon::app().registerHandler(
      "/api/chat",
      [worker_url, rate_limiter_url, timeout_ms](const drogon::HttpRequestPtr& req,
                                                std::function<void(const drogon::HttpResponsePtr&)>&& cb) {
        auto json = req->getJsonObject();
        if (!json) {
          auto resp = drogon::HttpResponse::newHttpJsonResponse(Json::Value{{"error", "invalid json"}});
          resp->setStatusCode(drogon::k400BadRequest);
          cb(resp);
          return;
        }

        std::string session_id = (*json).get("session_id", "").asString();
        if (session_id.empty()) {
          session_id = drogon::utils::getUuid();
          (*json)["session_id"] = session_id;
        }

        Json::Value allow_body;
        allow_body["key"] = session_id;
        allow_body["cost"] = 1.0;
        const std::string allow_url = rate_limiter_url + "/v1/allow";
        CurlResponse allow = http_post_json(allow_url, allow_body.toStyledString(), timeout_ms);
        if (allow.status == 429) {
          auto resp = drogon::HttpResponse::newHttpResponse();
          resp->setStatusCode(drogon::k429TooManyRequests);
          resp->setContentTypeCode(drogon::CT_APPLICATION_JSON);
          resp->setBody(allow.body);
          cb(resp);
          return;
        }

        const std::string chat_url = worker_url + "/v1/chat";
        CurlResponse r = http_post_json(chat_url, (*json).toStyledString(), timeout_ms);
        if (!r.error.empty()) {
          Json::Value v;
          v["error"] = "worker_unavailable";
          v["detail"] = r.error;
          auto resp = drogon::HttpResponse::newHttpJsonResponse(v);
          resp->setStatusCode(drogon::k502BadGateway);
          cb(resp);
          return;
        }

        auto resp = drogon::HttpResponse::newHttpResponse();
        resp->setStatusCode(static_cast<drogon::HttpStatusCode>(r.status > 0 ? r.status : 200));
        resp->setContentTypeCode(drogon::CT_APPLICATION_JSON);
        resp->setBody(r.body);
        cb(resp);
      },
      {drogon::Post});

  drogon::app().registerHandler(
      "/api/chat/stream",
      [worker_url, rate_limiter_url, timeout_ms](const drogon::HttpRequestPtr& req,
                                                std::function<void(const drogon::HttpResponsePtr&)>&& cb) {
        auto json = req->getJsonObject();
        if (!json) {
          Json::Value v;
          v["error"] = "invalid json";
          auto resp = drogon::HttpResponse::newHttpJsonResponse(v);
          resp->setStatusCode(drogon::k400BadRequest);
          cb(resp);
          return;
        }

        std::string session_id = (*json).get("session_id", "").asString();
        if (session_id.empty()) {
          session_id = drogon::utils::getUuid();
          (*json)["session_id"] = session_id;
        }

        Json::Value allow_body;
        allow_body["key"] = session_id;
        allow_body["cost"] = 1.0;
        const std::string allow_url = rate_limiter_url + "/v1/allow";
        CurlResponse allow = http_post_json(allow_url, allow_body.toStyledString(), timeout_ms);
        if (allow.status == 429) {
          auto resp = drogon::HttpResponse::newHttpResponse();
          resp->setStatusCode(drogon::k429TooManyRequests);
          resp->setContentTypeCode(drogon::CT_APPLICATION_JSON);
          resp->setBody(allow.body);
          cb(resp);
          return;
        }

        auto state = std::make_shared<StreamState>();

        std::thread pull_thread([worker_url, json, timeout_ms, state]() mutable {
          CURL* curl = curl_easy_init();
          if (!curl) {
            state->curl_error = "curl_easy_init failed";
            state->push("event: error\ndata: {\"error\":\"curl_init_failed\"}\n\n");
            state->close();
            return;
          }

          const std::string url = worker_url + "/v1/chat/stream";
          const std::string body = json->toStyledString();

          curl_easy_setopt(curl, CURLOPT_URL, url.c_str());
          curl_easy_setopt(curl, CURLOPT_POST, 1L);
          curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body.c_str());
          curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, static_cast<long>(body.size()));
          curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, write_to_queue);
          curl_easy_setopt(curl, CURLOPT_WRITEDATA, state.get());
          curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT_MS, timeout_ms);
          curl_easy_setopt(curl, CURLOPT_TIMEOUT_MS, 0L);
          curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L);

          struct curl_slist* headers = nullptr;
          headers = curl_slist_append(headers, "Content-Type: application/json");
          headers = curl_slist_append(headers, "Accept: text/event-stream");
          headers = curl_slist_append(headers, "Connection: keep-alive");
          curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);

          CURLcode rc = curl_easy_perform(curl);
          if (rc != CURLE_OK && !state->stopped.load(std::memory_order_relaxed)) {
            state->curl_error = curl_easy_strerror(rc);
            state->push("event: error\ndata: {\"error\":\"worker_stream_failed\",\"detail\":\"" +
                        state->curl_error + "\"}\n\n");
          }

          curl_slist_free_all(headers);
          curl_easy_cleanup(curl);
          state->close();
        });

        pull_thread.detach();

        auto stream_resp = drogon::HttpResponse::newStreamResponse(
            [state](char* buffer, std::size_t bufferSize) -> std::size_t {
              if (buffer == nullptr || bufferSize == 0) {
                state->stopped.store(true, std::memory_order_relaxed);
                state->close();
                return 0;
              }

              std::unique_lock<std::mutex> lock(state->mu);
              state->cv.wait(lock, [&]() {
                return !state->q.empty() || state->finished.load(std::memory_order_relaxed);
              });

              if (state->q.empty()) {
                return 0;
              }

              std::string& front = state->q.front();
              const std::size_t n = std::min(bufferSize, front.size());
              std::memcpy(buffer, front.data(), n);
              if (n == front.size()) {
                state->q.pop_front();
              } else {
                front.erase(0, n);
              }
              return n;
            },
            "",
            drogon::CT_CUSTOM,
            "text/event-stream");

        stream_resp->addHeader("Cache-Control", "no-cache");
        stream_resp->addHeader("Connection", "keep-alive");
        stream_resp->addHeader("X-Accel-Buffering", "no");
        cb(stream_resp);
      },
      {drogon::Post});

  const int port = std::stoi(getenv_or("GATEWAY_PORT", "9000"));
  drogon::app().addListener("0.0.0.0", port);
  drogon::app().run();

  curl_global_cleanup();
  return 0;
}
