FROM debian:stable-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    g++ cmake make \
    libcurl4-openssl-dev \
    libjsoncpp-dev \
    uuid-dev \
    libpq-dev \
    libsqlite3-dev \
    default-libmysqlclient-dev \
    libhiredis-dev \
    libyaml-cpp-dev \
    libdrogon-dev \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY . ./

RUN rm -rf build \
  && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  && cmake --build build -j

EXPOSE 9000

ENV GATEWAY_PORT=9000
ENV WORKER_URL=http://worker:8001
ENV RATE_LIMITER_URL=http://cpp-rate-limiter:8081
ENV GATEWAY_HTTP_TIMEOUT_MS=30000

CMD ["/src/build/dm_agent_gateway"]
