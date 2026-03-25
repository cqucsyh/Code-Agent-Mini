FROM debian:stable-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    g++ cmake make \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY . ./

RUN rm -rf build \
  && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  && cmake --build build -j

EXPOSE 8081

ENV RATE_LIMIT_PORT=8081
ENV RATE_LIMIT_RPS=5
ENV RATE_LIMIT_BURST=10

CMD ["/src/build/cpp_rate_limiter"]
