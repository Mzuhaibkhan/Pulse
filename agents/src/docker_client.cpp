// ═══════════════════════════════════════════════════════════════════
// INCLUDES
// ═══════════════════════════════════════════════════════════════════
#include "docker_client.h"
#include <nlohmann/json.hpp>
#include <algorithm>        // std::transform
#include <cctype>           // ::tolower
#include <stdexcept>
#include <iostream>

using json = nlohmann::json;

// ═══════════════════════════════════════════════════════════════════
// CONSTRUCTOR
// ═══════════════════════════════════════════════════════════════════

DockerClient::DockerClient(const std::string& endpoint)
    : socket_path_()
    , base_url_("http://localhost")
    , curl_handle_(nullptr)
    , last_container_count_(0)
    , circuit_state_(CircuitState::CLOSED)
    , consecutive_failures_(0)
    , circuit_open_time_()
{
    // Step 0: Resolve the endpoint BEFORE acquiring the CURL handle, so an
    // invalid value cannot leak it. Accepted forms mirror DOCKER_HOST:
    //   tcp://host:port  — Docker API over TCP (e.g. docker-socket-proxy)
    //   unix:///path     — Unix socket
    //   /path            — Unix socket (legacy DOCKER_SOCKET form)
    const std::string tcp_scheme = "tcp://";
    const std::string unix_scheme = "unix://";
    if (endpoint.rfind(tcp_scheme, 0) == 0) {
        std::string authority = endpoint.substr(tcp_scheme.size());
        while (!authority.empty() && authority.back() == '/') {
            authority.pop_back();
        }
        if (authority.empty() || authority.find('/') != std::string::npos) {
            throw DockerApiError("Invalid Docker TCP endpoint (expected tcp://host:port): " + endpoint);
        }
        base_url_ = "http://" + authority;
    } else if (endpoint.rfind(unix_scheme, 0) == 0) {
        socket_path_ = endpoint.substr(unix_scheme.size());
        if (socket_path_.empty()) {
            throw DockerApiError("Docker socket path must not be empty");
        }
    } else if (endpoint.find("://") != std::string::npos) {
        throw DockerApiError("Unsupported Docker endpoint scheme (use tcp:// or unix://): " + endpoint);
    } else {
        if (endpoint.empty()) {
            throw DockerApiError("Docker socket path must not be empty");
        }
        socket_path_ = endpoint;
    }

    // Step 1: Initialize libcurl globally (safe to call multiple times)
    curl_global_init(CURL_GLOBAL_DEFAULT);

    // Step 2: Create a CURL easy handle
    curl_handle_ = curl_easy_init();
    if (!curl_handle_) {
        throw DockerApiError("Failed to initialize libcurl handle");
    }

    // Step 3: Configure the transport
    if (!socket_path_.empty()) {
        // Unix Domain Socket communication
        curl_easy_setopt(curl_handle_, CURLOPT_UNIX_SOCKET_PATH, socket_path_.c_str());
    } else {
        // TCP: never route Docker API calls through an http_proxy/HTTPS_PROXY
        // picked up from the environment.
        curl_easy_setopt(curl_handle_, CURLOPT_NOPROXY, "*");
    }

    // Step 4: Set timeouts
    curl_easy_setopt(curl_handle_, CURLOPT_TIMEOUT, 5L);        // 5 second total timeout
    curl_easy_setopt(curl_handle_, CURLOPT_CONNECTTIMEOUT, 3L); // 3 second connect timeout

    // Step 5: Required for thread safety (even though we're single-threaded)
    curl_easy_setopt(curl_handle_, CURLOPT_NOSIGNAL, 1L);

    // Step 6: Disable SSL verification (Unix socket doesn't use SSL)
    curl_easy_setopt(curl_handle_, CURLOPT_SSL_VERIFYPEER, 0L);
}

// ═══════════════════════════════════════════════════════════════════
// DESTRUCTOR
// ═══════════════════════════════════════════════════════════════════

DockerClient::~DockerClient() {
    if (curl_handle_) {
        curl_easy_cleanup(curl_handle_);
        curl_handle_ = nullptr;
    }
    // Note: Do NOT call curl_global_cleanup() here — it's process-wide
    // and should only be called once at program exit.
}

// ═══════════════════════════════════════════════════════════════════
// MOVE SEMANTICS
// ═══════════════════════════════════════════════════════════════════

DockerClient::DockerClient(DockerClient&& other) noexcept
    : socket_path_(std::move(other.socket_path_))
    , base_url_(std::move(other.base_url_))
    , curl_handle_(other.curl_handle_)
    , last_container_count_(other.last_container_count_)
    , circuit_state_(other.circuit_state_)
    , consecutive_failures_(other.consecutive_failures_)
    , circuit_open_time_(other.circuit_open_time_)
{
    other.curl_handle_ = nullptr;  // Prevent double-free
}

DockerClient& DockerClient::operator=(DockerClient&& other) noexcept {
    if (this != &other) {
        // Clean up existing handle
        if (curl_handle_) {
            curl_easy_cleanup(curl_handle_);
        }
        // Transfer ownership
        socket_path_ = std::move(other.socket_path_);
        base_url_ = std::move(other.base_url_);
        curl_handle_ = other.curl_handle_;
        last_container_count_ = other.last_container_count_;
        circuit_state_ = other.circuit_state_;
        consecutive_failures_ = other.consecutive_failures_;
        circuit_open_time_ = other.circuit_open_time_;
        other.curl_handle_ = nullptr;
    }
    return *this;
}

// ═══════════════════════════════════════════════════════════════════
// list_containers
// ═══════════════════════════════════════════════════════════════════

std::vector<ContainerInfo> DockerClient::list_containers(
    const std::vector<std::string>& exclude_names,
    const std::string& exclude_label_key,
    const std::string& exclude_label_value)
{
    std::vector<ContainerInfo> result;

    // Circuit breaker check
    if (!should_attempt_request()) {
        // Circuit is OPEN — skip this poll entirely
        return result;
    }

    try {
        // Step 1: Fetch list of running containers from Docker API
        std::string response = http_get(
            "/containers/json?filters=%7B%22status%22%3A%5B%22running%22%5D%7D"
            // URL-encoded: {"status":["running"]}
        );

        // Step 2: Parse JSON response
        json containers_json = json::parse(response);

        // Step 3: Iterate and filter
        for (const auto& container : containers_json) {
            ContainerInfo info;

            // Extract fields
            info.id = container.value("Id", "");
            info.short_id = info.id.substr(0, 12);

            // Names is a JSON array, take first element
            if (container.contains("Names") && !container["Names"].empty()) {
                info.name = clean_container_name(
                    container["Names"][0].get<std::string>()
                );
            }

            info.image = container.value("Image", "");

            // Extract labels
            if (container.contains("Labels") && container["Labels"].is_object()) {
                for (auto& [key, value] : container["Labels"].items()) {
                    info.labels[key] = value.get<std::string>();
                }
            }

            // ── EXCLUSION FILTER ──

            // Check 1: Name-based exclusion
            bool excluded = false;
            for (const auto& exclude_name : exclude_names) {
                if (contains_case_insensitive(info.name, exclude_name)) {
                    excluded = true;
                    break;
                }
            }

            // Check 2: Label-based exclusion
            if (!excluded && !exclude_label_key.empty()) {
                auto it = info.labels.find(exclude_label_key);
                if (it != info.labels.end() && it->second == exclude_label_value) {
                    excluded = true;
                }
            }

            if (!excluded) {
                result.push_back(std::move(info));
            }
        }

        // Record success for circuit breaker
        record_success();
        last_container_count_ = result.size();

    } catch (const json::parse_error& e) {
        record_failure();
        std::cerr << "Failed to parse Docker container list: " << e.what() << "\n";
    } catch (const DockerApiError& e) {
        record_failure();
        std::cerr << "Docker API error listing containers: " << e.what() << "\n";
    } catch (const std::exception& e) {
        record_failure();
        std::cerr << "Unexpected error listing containers: " << e.what() << "\n";
    }

    return result;
}

// ═══════════════════════════════════════════════════════════════════
// get_container_stats
// ═══════════════════════════════════════════════════════════════════

std::string DockerClient::get_container_stats(const std::string& container_id) {
    // Circuit breaker check
    if (!should_attempt_request()) {
        throw DockerApiError("Circuit breaker OPEN — Docker daemon unavailable", 0);
    }

    try {
        std::string endpoint = "/containers/" + container_id + "/stats?stream=false";
        std::string response = http_get(endpoint);
        record_success();
        return response;

    } catch (const DockerApiError& e) {
        // HTTP 404 = container removed mid-poll — NOT a daemon failure
        if (e.http_status_code == 404) {
            // Don't trip circuit breaker for vanished containers
            throw;  // Re-throw for caller to handle (skip this container)
        }
        // All other errors indicate Docker daemon problems
        record_failure();
        throw;
    }
}

// ═══════════════════════════════════════════════════════════════════
// http_get
// ═══════════════════════════════════════════════════════════════════

std::string DockerClient::http_get(const std::string& endpoint) {
    std::string response_body;

    // For Unix sockets the "localhost" host is ignored, but libcurl requires
    // a valid URL format; for TCP base_url_ is http://host:port
    std::string url = base_url_ + endpoint;

    curl_easy_setopt(curl_handle_, CURLOPT_URL, url.c_str());
    curl_easy_setopt(curl_handle_, CURLOPT_WRITEFUNCTION, write_callback);
    curl_easy_setopt(curl_handle_, CURLOPT_WRITEDATA, &response_body);
    curl_easy_setopt(curl_handle_, CURLOPT_HTTPGET, 1L);

    CURLcode res = curl_easy_perform(curl_handle_);

    if (res != CURLE_OK) {
        throw DockerApiError(
            std::string("CURL error: ") + curl_easy_strerror(res), 0
        );
    }

    long http_code = 0;
    curl_easy_getinfo(curl_handle_, CURLINFO_RESPONSE_CODE, &http_code);

    if (http_code != 200) {
        throw DockerApiError(
            "Docker API returned HTTP " + std::to_string(http_code),
            static_cast<int>(http_code)
        );
    }

    return response_body;
}

// ═══════════════════════════════════════════════════════════════════
// Circuit Breaker Methods
// ═══════════════════════════════════════════════════════════════════

bool DockerClient::should_attempt_request() {
    switch (circuit_state_) {
        case CircuitState::CLOSED:
            return true;

        case CircuitState::OPEN: {
            auto elapsed = std::chrono::steady_clock::now() - circuit_open_time_;
            auto elapsed_sec = std::chrono::duration_cast<std::chrono::seconds>(elapsed).count();
            if (elapsed_sec >= CIRCUIT_RECOVERY_SECONDS) {
                circuit_state_ = CircuitState::HALF_OPEN;
                return true;  // Allow one probe request
            }
            return false;  // Still in recovery period
        }

        case CircuitState::HALF_OPEN:
            return true;  // Allow the probe request

        default:
            return true;
    }
}

void DockerClient::record_success() {
    circuit_state_ = CircuitState::CLOSED;
    consecutive_failures_ = 0;
}

void DockerClient::record_failure() {
    consecutive_failures_++;
    if (consecutive_failures_ >= CIRCUIT_FAILURE_THRESHOLD) {
        circuit_state_ = CircuitState::OPEN;
        circuit_open_time_ = std::chrono::steady_clock::now();
        std::cerr << "Circuit breaker TRIPPED\n";
    }
}

// ═══════════════════════════════════════════════════════════════════
// Utility Methods
// ═══════════════════════════════════════════════════════════════════

CircuitState DockerClient::get_circuit_state() const {
    return circuit_state_;
}

size_t DockerClient::get_last_container_count() const {
    return last_container_count_;
}

std::string DockerClient::clean_container_name(const std::string& raw_name) {
    if (!raw_name.empty() && raw_name[0] == '/') {
        return raw_name.substr(1);
    }
    return raw_name;
}

bool DockerClient::contains_case_insensitive(
    const std::string& haystack, const std::string& needle)
{
    if (needle.empty()) return false;
    if (needle.size() > haystack.size()) return false;

    std::string haystack_lower = haystack;
    std::string needle_lower = needle;

    std::transform(haystack_lower.begin(), haystack_lower.end(),
                   haystack_lower.begin(), ::tolower);
    std::transform(needle_lower.begin(), needle_lower.end(),
                   needle_lower.begin(), ::tolower);

    return haystack_lower.find(needle_lower) != std::string::npos;
}

size_t DockerClient::write_callback(
    char* ptr, size_t size, size_t nmemb, std::string* data)
{
    size_t total = size * nmemb;
    data->append(ptr, total);
    return total;
}
