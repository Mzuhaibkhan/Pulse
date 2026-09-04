cmake_minimum_required(VERSION 3.14)
project(pulse_agent)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Dependencies
find_package(CURL REQUIRED)

include(FetchContent)
FetchContent_Declare(json
  URL https://github.com/nlohmann/json/releases/download/v3.11.2/json.tar.xz
)
FetchContent_MakeAvailable(json)

include_directories(include)

add_executable(pulse-agent
    src/test_docker_client.cpp
    src/docker_client.cpp
    src/metric_parser.cpp
)
target_link_libraries(pulse-agent CURL::libcurl nlohmann_json::nlohmann_json)
