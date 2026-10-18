cmake_minimum_required(VERSION 3.16)
project(pulse-agent VERSION 1.0.0 LANGUAGES CXX)

# ── C++ Standard ──
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)  # IDE intellisense (clangd, VSCode)

# ── Pass version to source code via macro ──
add_compile_definitions(PULSE_AGENT_VERSION="${PROJECT_VERSION}")

# ── Find system dependencies ──
find_package(CURL REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(HIREDIS REQUIRED hiredis)

# ── Fetch nlohmann/json (header-only) ──
include(FetchContent)
FetchContent_Declare(json
    GIT_REPOSITORY https://github.com/nlohmann/json.git
    GIT_TAG        v3.11.3
)
FetchContent_MakeAvailable(json)

# ── pulse-agent executable ──
add_executable(pulse-agent
    src/main.cpp
    src/docker_client.cpp
    src/metric_parser.cpp
    src/redis_publisher.cpp
    src/logger.cpp
    src/config.cpp
)

target_include_directories(pulse-agent PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CURL_INCLUDE_DIRS}
    ${HIREDIS_INCLUDE_DIRS}
)

target_link_libraries(pulse-agent PRIVATE
    ${CURL_LIBRARIES}
    ${HIREDIS_LIBRARIES}
    nlohmann_json::nlohmann_json
)

# ── Statically link C++ runtime to prevent GLIBCXX mismatch in minimal runtime images ──
target_link_options(pulse-agent PRIVATE
    -static-libstdc++
    -static-libgcc
)

# ── Strict compiler warnings ──
target_compile_options(pulse-agent PRIVATE
    -Wall -Wextra -Wpedantic -Werror
    -Wno-unused-parameter  # Allow unused params (e.g., libcurl callbacks)
)

# ── Debug build: AddressSanitizer + UndefinedBehaviorSanitizer ──
if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    target_compile_options(pulse-agent PRIVATE
        -fsanitize=address,undefined
        -fno-omit-frame-pointer
        -g
    )
    target_link_options(pulse-agent PRIVATE
        -fsanitize=address,undefined
    )
endif()

# ── CTest ──
enable_testing()
add_test(NAME agent_help    COMMAND pulse-agent --help)
add_test(NAME agent_version COMMAND pulse-agent --version)

# ── Optional: Valgrind memory check ──
find_program(VALGRIND valgrind)
if(VALGRIND)
    add_custom_target(memcheck
        COMMAND ${VALGRIND}
            --leak-check=full
            --show-reachable=yes
            --error-exitcode=1
            --track-origins=yes
            $<TARGET_FILE:pulse-agent> --help
        DEPENDS pulse-agent
        COMMENT "Running Valgrind memory check"
    )
endif()

# ── Install ──
install(TARGETS pulse-agent DESTINATION bin)
