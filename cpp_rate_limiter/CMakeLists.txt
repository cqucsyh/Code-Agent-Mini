cmake_minimum_required(VERSION 3.16)
project(cpp_rate_limiter LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_executable(cpp_rate_limiter main.cpp)

add_executable(bench_rate_limiter bench_client.cpp)

if (CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(cpp_rate_limiter PRIVATE -O2 -Wall -Wextra -Wpedantic)
  target_compile_options(bench_rate_limiter PRIVATE -O2 -Wall -Wextra -Wpedantic)
endif()
