#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <optional>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

using Clock = std::chrono::steady_clock;

struct Args {
  std::string host = "127.0.0.1";
  int port = 8081;
  int threads = 32;
  int requests = 20000;
  std::string key_mode = "same";  // same | per-thread | unique
  std::string base_key = "bench";
  double cost = 1.0;
  bool keep_alive = true;
  int connect_timeout_ms = 500;
  int io_timeout_ms = 2000;
};

static void usage(const char* prog) {
  std::cerr << "Usage: " << prog
            << " [--host 127.0.0.1] [--port 8081] [--threads 32] [--requests 20000]"
            << " [--key-mode same|per-thread|unique] [--key bench] [--cost 1.0]"
            << " [--keep-alive 1|0] [--connect-timeout-ms 500] [--io-timeout-ms 2000]\n";
}

static std::optional<std::string> get_arg_value(int& i, int argc, char** argv) {
  if (i + 1 >= argc) return std::nullopt;
  return std::string(argv[++i]);
}

static std::optional<int> parse_int(const std::string& s) {
  try {
    std::size_t pos = 0;
    int v = std::stoi(s, &pos);
    if (pos != s.size()) return std::nullopt;
    return v;
  } catch (...) {
    return std::nullopt;
  }
}

static std::optional<double> parse_double(const std::string& s) {
  try {
    std::size_t pos = 0;
    double v = std::stod(s, &pos);
    if (pos != s.size()) return std::nullopt;
    return v;
  } catch (...) {
    return std::nullopt;
  }
}

static std::optional<Args> parse_args(int argc, char** argv) {
  Args a;
  for (int i = 1; i < argc; i++) {
    std::string k = argv[i];
    if (k == "--host") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      a.host = *v;
    } else if (k == "--port") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.port = *n;
    } else if (k == "--threads") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.threads = *n;
    } else if (k == "--requests") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.requests = *n;
    } else if (k == "--key-mode") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      a.key_mode = *v;
    } else if (k == "--key") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      a.base_key = *v;
    } else if (k == "--cost") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto d = parse_double(*v);
      if (!d) return std::nullopt;
      a.cost = *d;
    } else if (k == "--keep-alive") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.keep_alive = (*n != 0);
    } else if (k == "--connect-timeout-ms") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.connect_timeout_ms = *n;
    } else if (k == "--io-timeout-ms") {
      auto v = get_arg_value(i, argc, argv);
      if (!v) return std::nullopt;
      auto n = parse_int(*v);
      if (!n) return std::nullopt;
      a.io_timeout_ms = *n;
    } else if (k == "-h" || k == "--help") {
      usage(argv[0]);
      std::exit(0);
    } else {
      return std::nullopt;
    }
  }

  if (a.threads <= 0 || a.requests <= 0) return std::nullopt;
  if (!(a.key_mode == "same" || a.key_mode == "per-thread" || a.key_mode == "unique")) return std::nullopt;
  return a;
}

static double percentile(const std::vector<double>& sorted, double p) {
  if (sorted.empty()) return 0.0;
  double k = (sorted.size() - 1) * p;
  std::size_t f = static_cast<std::size_t>(k);
  std::size_t c = std::min(f + 1, sorted.size() - 1);
  if (f == c) return sorted[f];
  return sorted[f] + (sorted[c] - sorted[f]) * (k - f);
}

static int connect_tcp(const std::string& host, int port, int timeout_ms) {
  addrinfo hints;
  std::memset(&hints, 0, sizeof(hints));
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;

  addrinfo* res = nullptr;
  std::string port_s = std::to_string(port);
  if (::getaddrinfo(host.c_str(), port_s.c_str(), &hints, &res) != 0) {
    return -1;
  }

  int fd = -1;
  for (addrinfo* p = res; p != nullptr; p = p->ai_next) {
    fd = ::socket(p->ai_family, p->ai_socktype, p->ai_protocol);
    if (fd < 0) continue;

    timeval tv;
    tv.tv_sec = timeout_ms / 1000;
    tv.tv_usec = (timeout_ms % 1000) * 1000;
    ::setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    ::setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    if (::connect(fd, p->ai_addr, p->ai_addrlen) == 0) {
      break;
    }
    ::close(fd);
    fd = -1;
  }
  ::freeaddrinfo(res);
  return fd;
}

static bool send_all(int fd, const char* data, std::size_t n) {
  std::size_t off = 0;
  while (off < n) {
    ssize_t w = ::send(fd, data + off, n - off, 0);
    if (w <= 0) return false;
    off += static_cast<std::size_t>(w);
  }
  return true;
}

static std::optional<std::string> recv_until(int fd, const std::string& needle, std::size_t max_bytes) {
  std::string buf;
  buf.reserve(8192);
  char tmp[4096];
  while (buf.find(needle) == std::string::npos) {
    ssize_t n = ::recv(fd, tmp, sizeof(tmp), 0);
    if (n <= 0) return std::nullopt;
    buf.append(tmp, tmp + n);
    if (buf.size() > max_bytes) return std::nullopt;
  }
  return buf;
}

static std::optional<std::size_t> parse_content_length(const std::string& header) {
  std::istringstream iss(header);
  std::string line;
  while (std::getline(iss, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    auto pos = line.find(':');
    if (pos == std::string::npos) continue;
    std::string k = line.substr(0, pos);
    std::string v = line.substr(pos + 1);
    for (auto& c : k) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    while (!v.empty() && std::isspace(static_cast<unsigned char>(v.front()))) v.erase(v.begin());
    while (!v.empty() && std::isspace(static_cast<unsigned char>(v.back()))) v.pop_back();
    if (k == "content-length") {
      try {
        return static_cast<std::size_t>(std::stoull(v));
      } catch (...) {
        return std::nullopt;
      }
    }
  }
  return std::nullopt;
}

static std::optional<int> parse_status_code(const std::string& header) {
  auto eol = header.find("\r\n");
  std::string first = (eol == std::string::npos) ? header : header.substr(0, eol);
  std::istringstream iss(first);
  std::string ver;
  int code = 0;
  iss >> ver >> code;
  if (!iss || code <= 0) return std::nullopt;
  return code;
}

struct WorkerResult {
  std::vector<double> lat_ms;
  std::uint64_t ok{0};
  std::uint64_t limited{0};
  std::uint64_t errors{0};
};

static std::string make_body(const std::string& key, double cost) {
  std::ostringstream oss;
  oss << "{\"key\":\"";
  for (char c : key) {
    if (c == '"' || c == '\\') oss << '\\';
    oss << c;
  }
  oss << "\",\"cost\":";
  oss << std::setprecision(16) << cost;
  oss << "}";
  return oss.str();
}

static std::string make_request(const Args& a, const std::string& body) {
  std::ostringstream oss;
  oss << "POST /v1/allow HTTP/1.1\r\n";
  oss << "Host: " << a.host << ":" << a.port << "\r\n";
  oss << "Content-Type: application/json\r\n";
  oss << "Content-Length: " << body.size() << "\r\n";
  oss << "Connection: " << (a.keep_alive ? "keep-alive" : "close") << "\r\n";
  oss << "\r\n";
  oss << body;
  return oss.str();
}

static WorkerResult worker(const Args& a, int tid, int n) {
  WorkerResult r;
  r.lat_ms.reserve(static_cast<std::size_t>(n));

  int fd = -1;
  auto ensure_conn = [&]() -> bool {
    if (fd >= 0) return true;
    fd = connect_tcp(a.host, a.port, a.connect_timeout_ms);
    if (fd < 0) return false;

    timeval tv;
    tv.tv_sec = a.io_timeout_ms / 1000;
    tv.tv_usec = (a.io_timeout_ms % 1000) * 1000;
    ::setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    ::setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    return true;
  };

  for (int i = 0; i < n; i++) {
    std::string key;
    if (a.key_mode == "same") {
      key = a.base_key;
    } else if (a.key_mode == "unique") {
      key = a.base_key + "-" + std::to_string(tid) + "-" + std::to_string(i);
    } else {
      key = a.base_key + "-" + std::to_string(tid);
    }

    auto body = make_body(key, a.cost);
    auto req = make_request(a, body);

    auto t0 = Clock::now();

    if (!ensure_conn() || !send_all(fd, req.data(), req.size())) {
      if (fd >= 0) ::close(fd);
      fd = -1;
      r.errors++;
      auto dt = std::chrono::duration_cast<std::chrono::duration<double, std::milli>>(Clock::now() - t0).count();
      r.lat_ms.push_back(dt);
      continue;
    }

    auto raw = recv_until(fd, "\r\n\r\n", 64 * 1024);
    if (!raw.has_value()) {
      if (fd >= 0) ::close(fd);
      fd = -1;
      r.errors++;
      auto dt = std::chrono::duration_cast<std::chrono::duration<double, std::milli>>(Clock::now() - t0).count();
      r.lat_ms.push_back(dt);
      continue;
    }

    auto header_end = raw->find("\r\n\r\n");
    std::string header = raw->substr(0, header_end);
    std::string body_buf = raw->substr(header_end + 4);

    auto code = parse_status_code(header);
    auto cl = parse_content_length(header);
    if (!code.has_value() || !cl.has_value()) {
      if (fd >= 0) ::close(fd);
      fd = -1;
      r.errors++;
      auto dt = std::chrono::duration_cast<std::chrono::duration<double, std::milli>>(Clock::now() - t0).count();
      r.lat_ms.push_back(dt);
      continue;
    }

    std::size_t need = *cl;
    while (body_buf.size() < need) {
      char tmp[4096];
      ssize_t nread = ::recv(fd, tmp, sizeof(tmp), 0);
      if (nread <= 0) {
        if (fd >= 0) ::close(fd);
        fd = -1;
        r.errors++;
        break;
      }
      body_buf.append(tmp, tmp + nread);
      if (body_buf.size() > 1024 * 1024) {
        if (fd >= 0) ::close(fd);
        fd = -1;
        r.errors++;
        break;
      }
    }

    if (code == 200) {
      r.ok++;
    } else if (code == 429) {
      r.limited++;
    } else {
      r.errors++;
    }

    auto dt = std::chrono::duration_cast<std::chrono::duration<double, std::milli>>(Clock::now() - t0).count();
    r.lat_ms.push_back(dt);

    if (!a.keep_alive) {
      if (fd >= 0) ::close(fd);
      fd = -1;
    }
  }

  if (fd >= 0) ::close(fd);
  return r;
}

}  // namespace

int main(int argc, char** argv) {
  auto args = parse_args(argc, argv);
  if (!args.has_value()) {
    usage(argv[0]);
    return 2;
  }
  Args a = *args;

  int per = a.requests / a.threads;
  int rem = a.requests % a.threads;

  std::vector<std::thread> ts;
  ts.reserve(static_cast<std::size_t>(a.threads));

  std::vector<WorkerResult> results(static_cast<std::size_t>(a.threads));

  auto t_start = Clock::now();
  for (int t = 0; t < a.threads; t++) {
    int n = per + (t < rem ? 1 : 0);
    ts.emplace_back([&, t, n]() { results[static_cast<std::size_t>(t)] = worker(a, t, n); });
  }
  for (auto& t : ts) t.join();
  double elapsed_s = std::chrono::duration_cast<std::chrono::duration<double>>(Clock::now() - t_start).count();

  std::vector<double> all;
  std::uint64_t ok = 0, limited = 0, errors = 0;
  std::size_t total = 0;
  for (auto& r : results) {
    ok += r.ok;
    limited += r.limited;
    errors += r.errors;
    total += r.lat_ms.size();
  }
  all.reserve(total);
  for (auto& r : results) {
    all.insert(all.end(), r.lat_ms.begin(), r.lat_ms.end());
  }
  std::sort(all.begin(), all.end());

  double avg = 0.0;
  if (!all.empty()) {
    avg = std::accumulate(all.begin(), all.end(), 0.0) / static_cast<double>(all.size());
  }

  double qps = (elapsed_s > 0.0) ? (static_cast<double>(ok + limited + errors) / elapsed_s) : 0.0;

  std::cout << "=== cpp_rate_limiter C++ bench ===\n";
  std::cout << "target: http://" << a.host << ":" << a.port << "  threads=" << a.threads
            << "  requests=" << a.requests << "  keep_alive=" << (a.keep_alive ? 1 : 0)
            << "  key_mode=" << a.key_mode << "\n";
  std::cout << "elapsed_s: " << std::fixed << std::setprecision(3) << elapsed_s << "  qps: " << qps << "\n";
  std::cout << "ok: " << ok << "  limited(429): " << limited << "  errors: " << errors << "\n";
  std::cout << "lat_ms avg: " << std::setprecision(3) << avg << "  p50: " << percentile(all, 0.50)
            << "  p95: " << percentile(all, 0.95) << "  p99: " << percentile(all, 0.99) << "\n";

  return 0;
}
