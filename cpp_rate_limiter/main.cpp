#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

#include <chrono>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <condition_variable>
#include <array>
#include <mutex>
#include <optional>
#include <queue>
#include <sstream>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

namespace {

using Clock = std::chrono::steady_clock;

struct Bucket {
  double tokens{0.0};
  Clock::time_point last{Clock::now()};
};

struct Config {
  int port = 8081;
  double refill_per_sec = 5.0;
  double burst = 10.0;
  int threads = 0;
  std::size_t max_header_bytes = 32 * 1024;
  std::size_t max_body_bytes = 128 * 1024;
};

Config load_config() {
  Config cfg;
  if (const char* p = std::getenv("RATE_LIMIT_PORT")) cfg.port = std::atoi(p);
  if (const char* p = std::getenv("RATE_LIMIT_RPS")) cfg.refill_per_sec = std::atof(p);
  if (const char* p = std::getenv("RATE_LIMIT_BURST")) cfg.burst = std::atof(p);
  if (const char* p = std::getenv("RATE_LIMIT_THREADS")) cfg.threads = std::atoi(p);
  if (const char* p = std::getenv("RATE_LIMIT_MAX_HEADER_BYTES")) cfg.max_header_bytes = std::stoul(p);
  if (const char* p = std::getenv("RATE_LIMIT_MAX_BODY_BYTES")) cfg.max_body_bytes = std::stoul(p);
  return cfg;
}

std::string trim(std::string s) {
  auto is_ws = [](unsigned char c) { return std::isspace(c) != 0; };
  while (!s.empty() && is_ws(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
  while (!s.empty() && is_ws(static_cast<unsigned char>(s.back()))) s.pop_back();
  return s;
}

struct JsonFieldResult {
  std::optional<std::string> key;
  std::optional<double> cost;
  bool ok{false};
};

static inline void skip_ws(const std::string& s, std::size_t& i) {
  while (i < s.size() && std::isspace(static_cast<unsigned char>(s[i]))) i++;
}

static inline bool consume_char(const std::string& s, std::size_t& i, char c) {
  skip_ws(s, i);
  if (i >= s.size() || s[i] != c) return false;
  i++;
  return true;
}

static std::optional<std::string> parse_json_string(const std::string& s, std::size_t& i) {
  skip_ws(s, i);
  if (i >= s.size() || s[i] != '"') return std::nullopt;
  i++;

  std::string out;
  out.reserve(32);
  while (i < s.size()) {
    char c = s[i++];
    if (c == '"') return out;
    if (c == '\\') {
      if (i >= s.size()) return std::nullopt;
      char esc = s[i++];
      switch (esc) {
        case '"':
        case '\\':
        case '/':
          out.push_back(esc);
          break;
        case 'b':
          out.push_back('\b');
          break;
        case 'f':
          out.push_back('\f');
          break;
        case 'n':
          out.push_back('\n');
          break;
        case 'r':
          out.push_back('\r');
          break;
        case 't':
          out.push_back('\t');
          break;
        default:
          return std::nullopt;
      }
      continue;
    }
    if (static_cast<unsigned char>(c) < 0x20) return std::nullopt;
    out.push_back(c);
  }
  return std::nullopt;
}

static std::optional<double> parse_json_number(const std::string& s, std::size_t& i) {
  skip_ws(s, i);
  std::size_t start = i;
  if (i < s.size() && (s[i] == '-' || s[i] == '+')) i++;

  bool any_digit = false;
  while (i < s.size() && std::isdigit(static_cast<unsigned char>(s[i]))) {
    any_digit = true;
    i++;
  }

  if (i < s.size() && s[i] == '.') {
    i++;
    bool frac_digit = false;
    while (i < s.size() && std::isdigit(static_cast<unsigned char>(s[i]))) {
      frac_digit = true;
      i++;
    }
    if (!any_digit && !frac_digit) return std::nullopt;
    any_digit = any_digit || frac_digit;
  }

  if (!any_digit) return std::nullopt;

  if (i < s.size() && (s[i] == 'e' || s[i] == 'E')) {
    i++;
    if (i < s.size() && (s[i] == '-' || s[i] == '+')) i++;
    bool exp_digit = false;
    while (i < s.size() && std::isdigit(static_cast<unsigned char>(s[i]))) {
      exp_digit = true;
      i++;
    }
    if (!exp_digit) return std::nullopt;
  }

  try {
    return std::stod(s.substr(start, i - start));
  } catch (...) {
    return std::nullopt;
  }
}

static JsonFieldResult parse_allow_body(const std::string& body) {
  JsonFieldResult r;
  std::size_t i = 0;

  if (!consume_char(body, i, '{')) return r;
  skip_ws(body, i);
  if (i < body.size() && body[i] == '}') {
    i++;
    skip_ws(body, i);
    r.ok = (i == body.size());
    return r;
  }

  while (i < body.size()) {
    auto k = parse_json_string(body, i);
    if (!k.has_value()) return r;
    if (!consume_char(body, i, ':')) return r;

    skip_ws(body, i);
    if (body.compare(i, 4, "null") == 0) {
      i += 4;
    } else if (i < body.size() && body[i] == '"') {
      auto v = parse_json_string(body, i);
      if (!v.has_value()) return r;
      if (*k == "key") r.key = *v;
    } else {
      auto num = parse_json_number(body, i);
      if (!num.has_value()) return r;
      if (*k == "cost") r.cost = *num;
    }

    skip_ws(body, i);
    if (i >= body.size()) return r;
    if (body[i] == ',') {
      i++;
      continue;
    }
    if (body[i] == '}') {
      i++;
      skip_ws(body, i);
      r.ok = (i == body.size());
      return r;
    }
    return r;
  }
  return r;
}

std::string http_response(int status, const std::string& status_text, const std::string& body,
                          bool keep_alive = false) {
  std::ostringstream oss;
  oss << "HTTP/1.1 " << status << " " << status_text << "\r\n";
  oss << "Content-Type: application/json\r\n";
  oss << "Content-Length: " << body.size() << "\r\n";
  oss << "Connection: " << (keep_alive ? "keep-alive" : "close") << "\r\n";
  oss << "\r\n";
  oss << body;
  return oss.str();
}

struct Decision {
  bool allowed{false};
  double remaining{0.0};
  int retry_after_ms{0};
};

class TokenBucketLimiter {
 public:
  explicit TokenBucketLimiter(Config cfg) : cfg_(cfg) {}

  Decision allow(const std::string& key, double cost) {
    if (cost <= 0) cost = 1.0;

    auto now = Clock::now();

    Shard& s = shard_for(key);
    std::lock_guard<std::mutex> lock(s.mu);
    auto [it, inserted] = s.buckets.try_emplace(key, Bucket{cfg_.burst, now});
    Bucket& b = it->second;
    double elapsed = std::chrono::duration_cast<std::chrono::duration<double>>(now - b.last).count();

    b.tokens = std::min(cfg_.burst, b.tokens + elapsed * cfg_.refill_per_sec);
    b.last = now;

    Decision d;
    if (b.tokens >= cost) {
      b.tokens -= cost;
      d.allowed = true;
      d.remaining = b.tokens;
      return d;
    }

    d.allowed = false;
    d.remaining = b.tokens;
    double deficit = cost - b.tokens;
    double sec = (cfg_.refill_per_sec <= 0.0) ? 1.0 : (deficit / cfg_.refill_per_sec);
    d.retry_after_ms = static_cast<int>(sec * 1000.0);
    return d;
  }

 private:
  struct Shard {
    std::mutex mu;
    std::unordered_map<std::string, Bucket> buckets;
  };

  static constexpr std::size_t kShards = 64;

  Shard& shard_for(const std::string& key) {
    std::size_t h = std::hash<std::string>{}(key);
    return shards_[h % kShards];
  }

  Config cfg_;
  std::array<Shard, kShards> shards_;
};

struct HttpRequest {
  std::string method;
  std::string path;
  std::unordered_map<std::string, std::string> headers;
  std::string body;
};

std::optional<std::size_t> parse_content_length_strict(const std::string& v) {
  if (v.empty()) return std::nullopt;
  for (char c : v) {
    if (!std::isdigit(static_cast<unsigned char>(c))) return std::nullopt;
  }
  try {
    return static_cast<std::size_t>(std::stoull(v));
  } catch (...) {
    return std::nullopt;
  }
}

std::optional<HttpRequest> parse_http_request_strict(const std::string& header, const std::string& body) {
  std::istringstream iss(header);
  std::string request_line;
  if (!std::getline(iss, request_line)) return std::nullopt;
  if (!request_line.empty() && request_line.back() == '\r') request_line.pop_back();
  request_line = trim(request_line);

  HttpRequest req;
  std::string version;
  {
    std::istringstream rl(request_line);
    rl >> req.method >> req.path >> version;
  }
  if (req.method.empty() || req.path.empty() || version.empty()) return std::nullopt;
  if (!(version == "HTTP/1.1" || version == "HTTP/1.0")) return std::nullopt;

  std::string line;
  while (std::getline(iss, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.empty()) continue;
    auto pos = line.find(':');
    if (pos == std::string::npos) return std::nullopt;
    std::string k = trim(line.substr(0, pos));
    std::string v = trim(line.substr(pos + 1));
    if (k.empty()) return std::nullopt;
    for (auto& c : k) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    req.headers[k] = v;
  }

  req.body = body;
  return req;
}

std::optional<std::size_t> find_content_length_strict(const std::unordered_map<std::string, std::string>& headers) {
  auto it = headers.find("content-length");
  if (it == headers.end()) return std::nullopt;
  return parse_content_length_strict(trim(it->second));
}

bool has_header_token(const std::unordered_map<std::string, std::string>& headers, const std::string& key,
                      const std::string& token_lower) {
  auto it = headers.find(key);
  if (it == headers.end()) return false;
  std::string v = it->second;
  for (auto& c : v) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
  return v.find(token_lower) != std::string::npos;
}

std::string handle_request(const HttpRequest& req, TokenBucketLimiter& limiter, bool keep_alive) {
  if (req.method == "GET" && req.path == "/healthz") {
    return http_response(200, "OK", "{\"ok\":true}", keep_alive);
  }

  if (req.method == "POST" && req.path == "/v1/allow") {
    auto parsed = parse_allow_body(req.body);
    if (!parsed.ok) {
      return http_response(400, "Bad Request", "{\"error\":\"bad json\"}", keep_alive);
    }
    if (!parsed.key.has_value()) {
      return http_response(400, "Bad Request", "{\"error\":\"missing key\"}", keep_alive);
    }

    Decision d = limiter.allow(*parsed.key, parsed.cost.value_or(1.0));
    if (d.allowed) {
      std::ostringstream oss;
      oss << "{\"allowed\":true,\"remaining\":" << d.remaining << "}";
      return http_response(200, "OK", oss.str(), keep_alive);
    }

    std::ostringstream oss;
    oss << "{\"allowed\":false,\"remaining\":" << d.remaining << ",\"retry_after_ms\":"
        << d.retry_after_ms << "}";
    return http_response(429, "Too Many Requests", oss.str(), keep_alive);
  }

  return http_response(404, "Not Found", "{\"error\":\"not found\"}", keep_alive);
}

}  // namespace

namespace {

struct ConnectionHandler {
  Config cfg;
  TokenBucketLimiter* limiter;

  void operator()(int client_fd) const {
    timeval tv;
    tv.tv_sec = 2;
    tv.tv_usec = 0;
    ::setsockopt(client_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    auto send_resp = [&](const std::string& resp) {
      ::send(client_fd, resp.data(), resp.size(), 0);
    };

    std::string buf;
    buf.reserve(8192);
    char tmp[4096];

    while (true) {
      bool header_done = false;
      std::size_t header_end = std::string::npos;

      while (!header_done) {
        header_end = buf.find("\r\n\r\n");
        if (header_end != std::string::npos) {
          header_done = true;
          break;
        }

        ssize_t n = ::recv(client_fd, tmp, sizeof(tmp), 0);
        if (n <= 0) {
          ::close(client_fd);
          return;
        }
        buf.append(tmp, tmp + n);
        if (buf.size() > cfg.max_header_bytes) {
          send_resp(http_response(431, "Request Header Fields Too Large", "{\"error\":\"header too large\"}"));
          ::close(client_fd);
          return;
        }
      }

      std::string header = buf.substr(0, header_end);
      std::string already_body = buf.substr(header_end + 4);
      buf.clear();
      buf = std::move(already_body);

      auto parsed = parse_http_request_strict(header, buf);
      if (!parsed.has_value()) {
        send_resp(http_response(400, "Bad Request", "{\"error\":\"bad request\"}"));
        ::close(client_fd);
        return;
      }
      HttpRequest req = *parsed;

      bool keep_alive = false;
      if (req.headers.count("connection")) {
        std::string v = req.headers["connection"];
        for (auto& c : v) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        if (v.find("keep-alive") != std::string::npos) keep_alive = true;
        if (v.find("close") != std::string::npos) keep_alive = false;
      } else {
        keep_alive = true;
      }

      if (has_header_token(req.headers, "transfer-encoding", "chunked")) {
        send_resp(http_response(400, "Bad Request", "{\"error\":\"chunked not supported\"}", keep_alive));
        if (!keep_alive) {
          ::close(client_fd);
          return;
        }
        continue;
      }

      std::size_t content_length = 0;
      bool need_body = (req.method == "POST");
      if (need_body) {
        auto cl = find_content_length_strict(req.headers);
        if (!cl.has_value()) {
          send_resp(http_response(411, "Length Required", "{\"error\":\"missing content-length\"}", keep_alive));
          if (!keep_alive) {
            ::close(client_fd);
            return;
          }
          continue;
        }
        content_length = *cl;
        if (content_length > cfg.max_body_bytes) {
          send_resp(http_response(413, "Payload Too Large", "{\"error\":\"body too large\"}", keep_alive));
          ::close(client_fd);
          return;
        }
      }

      while (buf.size() < content_length) {
        ssize_t n = ::recv(client_fd, tmp, sizeof(tmp), 0);
        if (n <= 0) {
          ::close(client_fd);
          return;
        }
        buf.append(tmp, tmp + n);
        if (buf.size() > cfg.max_body_bytes) {
          send_resp(http_response(413, "Payload Too Large", "{\"error\":\"body too large\"}", keep_alive));
          ::close(client_fd);
          return;
        }
      }
      if (buf.size() > content_length) buf.resize(content_length);
      req.body = buf;
      buf.clear();

      std::string response = handle_request(req, *limiter, keep_alive);
      send_resp(response);

      if (!keep_alive) {
        ::close(client_fd);
        return;
      }
    }
  }
};

class ThreadPool {
 public:
  ThreadPool(int n, ConnectionHandler handler) : handler_(std::move(handler)) {
    if (n <= 0) n = 1;
    for (int i = 0; i < n; i++) {
      workers_.emplace_back([this]() { this->worker_loop(); });
    }
  }

  ~ThreadPool() {
    {
      std::lock_guard<std::mutex> lock(mu_);
      stopping_ = true;
    }
    cv_.notify_all();
    for (auto& t : workers_) {
      if (t.joinable()) t.join();
    }
  }

  void submit(int client_fd) {
    {
      std::lock_guard<std::mutex> lock(mu_);
      q_.push(client_fd);
    }
    cv_.notify_one();
  }

 private:
  void worker_loop() {
    while (true) {
      int client_fd = -1;
      {
        std::unique_lock<std::mutex> lock(mu_);
        cv_.wait(lock, [&]() { return stopping_ || !q_.empty(); });
        if (stopping_ && q_.empty()) return;
        client_fd = q_.front();
        q_.pop();
      }
      handler_(client_fd);
    }
  }

  ConnectionHandler handler_;
  std::mutex mu_;
  std::condition_variable cv_;
  std::queue<int> q_;
  bool stopping_{false};
  std::vector<std::thread> workers_;
};

}  // namespace

int main() {
  Config cfg = load_config();
  TokenBucketLimiter limiter(cfg);

  int threads = cfg.threads;
  if (threads <= 0) {
    threads = static_cast<int>(std::thread::hardware_concurrency());
    if (threads <= 0) threads = 4;
  }
  ThreadPool pool(threads, ConnectionHandler{cfg, &limiter});

  int server_fd = ::socket(AF_INET, SOCK_STREAM, 0);
  if (server_fd < 0) {
    std::cerr << "socket() failed\n";
    return 1;
  }

  int opt = 1;
  ::setsockopt(server_fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

  sockaddr_in addr;
  std::memset(&addr, 0, sizeof(addr));
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = INADDR_ANY;
  addr.sin_port = htons(static_cast<uint16_t>(cfg.port));

  if (::bind(server_fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
    std::cerr << "bind() failed\n";
    return 1;
  }

  if (::listen(server_fd, 128) < 0) {
    std::cerr << "listen() failed\n";
    return 1;
  }

  std::cerr << "cpp_rate_limiter listening on 0.0.0.0:" << cfg.port << " threads=" << threads << "\n";

  while (true) {
    int client = ::accept(server_fd, nullptr, nullptr);
    if (client < 0) continue;
    pool.submit(client);
  }

  return 0;
}
