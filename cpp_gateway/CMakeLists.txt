cmake_minimum_required(VERSION 3.16)
project(dm_agent_gateway LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Drogon CONFIG REQUIRED)
find_package(CURL REQUIRED)

add_executable(dm_agent_gateway main.cc)

target_link_libraries(dm_agent_gateway PRIVATE Drogon::Drogon CURL::libcurl)

if (CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(dm_agent_gateway PRIVATE -O2 -Wall -Wextra -Wpedantic)
endif()
