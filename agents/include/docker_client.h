#pragma once

#include <string>
#include <vector>
#include <map>
#include <chrono>
#include <stdexcept>
#include <curl/curl.h>

// ═══════════════════════════════════════════════════════════════════
// Data Structures
// ═══════════════════════════════════════════════════════════════════

/**
 * Represents a single running Docker container discovered by the agent.
 */
struct ContainerInfo {
    std::string id;                              // Full 64-char container ID
    std::string short_id;                        // First 12 chars (for display)
    std::string name;                            // Cleaned name (no leading '/')
    std::string image;                           // Image name (e.g., "nginx:alpine")
    std::map<std::string, std::string> labels;   // All container labels
};

/**
 * Circuit breaker states for Docker socket resilience.
 *
 * CLOSED:    Normal operation — all requests proceed
 * OPEN:      Docker daemon unresponsive — all requests blocked for recovery period
 * HALF_OPEN: Recovery probe — one request allowed through to test if daemon is back
 */
enum class CircuitState {
    CLOSED,     // Normal operation
    OPEN,       // Tripped — blocking requests
    HALF_OPEN   // Testing recovery
};

/**
 * Custom exception for Docker API errors.
 */
class DockerApiError : public std::runtime_error {
public:
    int http_status_code;
    explicit DockerApiError(const std::string& message, int status_code = 0)
        : std::runtime_error(message), http_status_code(status_code) {}
};

// ═══════════════════════════════════════════════════════════════════
// DockerClient Class
// ═══════════════════════════════════════════════════════════════════

/**
 * Communicates with the Docker Engine API over a Unix Domain Socket or TCP.
 *
 * Unix socket mode uses libcurl's CURLOPT_UNIX_SOCKET_PATH to perform HTTP
 * requests over the Docker socket. TCP mode (tcp://host:port) talks plain
 * HTTP to a Docker API endpoint — in the Docker stack this is the read-only
 * docker-socket-proxy-agent, so the agent never mounts the host socket
 * (Phase 4). Maintains a single persistent CURL handle to avoid reconnection
 * overhead on every poll cycle.
 *
 * Implements a circuit breaker pattern to prevent CPU spin-looping
 * when the Docker daemon is unresponsive.
 *
 * Thread safety: NOT thread-safe. Each agent instance should own
 * exactly one DockerClient. The agent runs a single-threaded polling loop.
 */
class DockerClient {
public:
    /**
     * Construct a DockerClient connected to the specified Docker endpoint.
     *
     * @param endpoint  One of:
     *                    - "tcp://host:port"  → plain HTTP to http://host:port
     *                    - "unix:///path"     → Unix socket at /path
     *                    - "/path"            → Unix socket at /path (legacy form)
     *                  Default: /var/run/docker.sock
     * @throws DockerApiError  If libcurl initialization fails or the endpoint
     *                         scheme is unsupported
     *
     * Implementation:
     *   1. Call curl_easy_init() — if returns nullptr, throw DockerApiError
     *   2. Unix endpoint: set CURLOPT_UNIX_SOCKET_PATH, base URL http://localhost
     *      TCP endpoint:  base URL http://host:port, bypass any HTTP proxy env
     *   3. Set CURLOPT_TIMEOUT to 5 (seconds)
     *   4. Set CURLOPT_CONNECTTIMEOUT to 3 (seconds)
     *   5. Set CURLOPT_NOSIGNAL to 1 (required for multi-threaded libcurl safety)
     *   6. Initialize circuit breaker to CLOSED state
     *   7. Initialize consecutive_failures_ to 0
     */
    explicit DockerClient(const std::string& endpoint = "/var/run/docker.sock");

    /**
     * Destructor — cleans up CURL handle.
     *
     * Implementation:
     *   1. If curl_handle_ != nullptr, call curl_easy_cleanup(curl_handle_)
     *   2. Set curl_handle_ = nullptr (defensive)
     */
    ~DockerClient();

    // ── Copy/Move semantics ──
    // Deleted: DockerClient owns a CURL handle that cannot be safely copied
    DockerClient(const DockerClient&) = delete;
    DockerClient& operator=(const DockerClient&) = delete;
    // Move is allowed (transfers ownership)
    DockerClient(DockerClient&& other) noexcept;
    DockerClient& operator=(DockerClient&& other) noexcept;

    /**
     * List all running containers, filtered by exclusion rules.
     *
     * @param exclude_names       Container names to exclude (substring match, case-insensitive)
     * @param exclude_label_key   Label key to check for exclusion
     * @param exclude_label_value Label value that triggers exclusion
     * @return Vector of ContainerInfo for all monitored (non-excluded) containers
     *
     * Implementation:
     *   1. Check circuit breaker via should_attempt_request()
     *      → If returns false, return empty vector (circuit is OPEN)
     *   2. Call http_get("/containers/json?filters={\"status\":[\"running\"]}")
     *   3. Parse response as JSON array using nlohmann::json::parse()
     *   4. For each element in the array:
     *      a. Extract "Id" → id (full 64-char)
     *      b. Extract "Id".substr(0, 12) → short_id
     *      c. Extract "Names"[0] → raw_name, then clean_container_name(raw_name) → name
     *      d. Extract "Image" → image
     *      e. Extract "Labels" → labels (map<string, string>)
     *      f. FILTER CHECK — exclude if:
     *         - Any string in exclude_names is a case-insensitive substring of name → SKIP
     *         - labels[exclude_label_key] == exclude_label_value → SKIP
     *      g. If not excluded, push_back ContainerInfo into result vector
     *   5. Call record_success() (circuit breaker)
     *   6. Return result vector
     *
     * Error handling:
     *   - JSON parse failure → record_failure(), return empty vector, log ERROR
     *   - CURL failure → record_failure(), return empty vector, log ERROR
     *   - HTTP non-200 → record_failure(), return empty vector, log ERROR
     */
    std::vector<ContainerInfo> list_containers(
        const std::vector<std::string>& exclude_names = {},
        const std::string& exclude_label_key = "com.pulse.role",
        const std::string& exclude_label_value = "infrastructure"
    );

    /**
     * Fetch raw JSON stats for a specific container.
     *
     * @param container_id  Full or short container ID
     * @return Raw JSON string from Docker stats API
     * @throws DockerApiError  If the request fails and circuit is not OPEN
     *
     * Implementation:
     *   1. Check circuit breaker via should_attempt_request()
     *      → If returns false, throw DockerApiError("Circuit breaker OPEN")
     *   2. Construct endpoint: "/containers/" + container_id + "/stats?stream=false"
     *   3. Call http_get(endpoint)
     *   4. Call record_success()
     *   5. Return raw JSON string
     *
     * Error handling:
     *   - HTTP 404 → Container was removed during this poll cycle
     *     → Do NOT record_failure() (not a Docker daemon problem)
     *     → Throw DockerApiError with status 404 — caller catches and skips
     *   - HTTP 500 → Docker daemon internal error
     *     → record_failure()
     *     → Throw DockerApiError with status 500
     *   - CURL error → record_failure(), throw DockerApiError
     */
    std::string get_container_stats(const std::string& container_id);

    /**
     * Get current circuit breaker state.
     * Used by main.cpp to log circuit state in cycle summaries.
     */
    CircuitState get_circuit_state() const;

    /**
     * Get the count of containers from the last successful list_containers() call.
     * Returns 0 if list_containers() has never succeeded.
     */
    size_t get_last_container_count() const;

private:
    std::string socket_path_;   // Empty in TCP mode
    std::string base_url_;      // "http://localhost" (Unix socket) or "http://host:port" (TCP)
    CURL* curl_handle_;
    size_t last_container_count_;

    // ── Circuit Breaker State ──
    CircuitState circuit_state_;
    int consecutive_failures_;
    std::chrono::steady_clock::time_point circuit_open_time_;

    // Circuit breaker configuration constants
    static constexpr int CIRCUIT_FAILURE_THRESHOLD = 3;     // Failures before OPEN
    static constexpr int CIRCUIT_RECOVERY_SECONDS = 30;     // Time in OPEN before HALF_OPEN

    /**
     * Perform an HTTP GET request against the configured Docker endpoint.
     *
     * @param endpoint  The HTTP path (e.g., "/containers/json")
     * @return Response body as a string
     * @throws DockerApiError  On CURL errors or non-200 HTTP responses
     *
     * Implementation:
     *   1. Create empty response string: std::string response_body
     *   2. Set CURLOPT_URL to base_url_ + endpoint
     *      (For Unix sockets the "localhost" host is ignored — the connection
     *       goes through the socket, but libcurl requires a valid URL format)
     *   3. Set CURLOPT_WRITEFUNCTION to write_callback
     *   4. Set CURLOPT_WRITEDATA to &response_body
     *   5. Set CURLOPT_HTTPGET to 1L (ensure GET method)
     *   6. Call curl_easy_perform(curl_handle_)
     *   7. If result != CURLE_OK:
     *      → Throw DockerApiError(curl_easy_strerror(result))
     *   8. Get HTTP response code via curl_easy_getinfo(CURLINFO_RESPONSE_CODE)
     *   9. If response_code != 200:
     *      → Throw DockerApiError("HTTP " + to_string(response_code), response_code)
     *  10. Return response_body
     */
    std::string http_get(const std::string& endpoint);

    /**
     * Check if the circuit breaker allows a request to proceed.
     *
     * Implementation:
     *   switch (circuit_state_):
     *     case CLOSED:    return true  (always allow)
     *     case OPEN:
     *       elapsed = now() - circuit_open_time_
     *       if elapsed >= CIRCUIT_RECOVERY_SECONDS:
     *         circuit_state_ = HALF_OPEN
     *         return true  (allow one probe request)
     *       else:
     *         return false  (still in recovery period)
     *     case HALF_OPEN:  return true  (the probe request)
     */
    bool should_attempt_request();

    /**
     * Record a successful Docker API call.
     * Resets circuit breaker to CLOSED and clears failure counter.
     *
     * Implementation:
     *   circuit_state_ = CLOSED
     *   consecutive_failures_ = 0
     */
    void record_success();

    /**
     * Record a failed Docker API call.
     * Increments failure counter and trips circuit if threshold reached.
     *
     * Implementation:
     *   consecutive_failures_++
     *   if consecutive_failures_ >= CIRCUIT_FAILURE_THRESHOLD:
     *     circuit_state_ = OPEN
     *     circuit_open_time_ = steady_clock::now()
     *     // Log: "Circuit breaker TRIPPED — Docker daemon unresponsive"
     */
    void record_failure();

    /**
     * Clean a Docker container name by stripping the leading '/'.
     *
     * Docker API returns container names as "/container_name".
     * This function strips the leading slash for clean display.
     *
     * Implementation:
     *   if (!raw_name.empty() && raw_name[0] == '/'):
     *     return raw_name.substr(1)
     *   return raw_name
     */
    std::string clean_container_name(const std::string& raw_name);

    /**
     * Case-insensitive substring check.
     *
     * @return true if `needle` is a case-insensitive substring of `haystack`
     *
     * Implementation:
     *   Convert both strings to lowercase using std::transform + ::tolower
     *   Return haystack_lower.find(needle_lower) != std::string::npos
     */
    bool contains_case_insensitive(const std::string& haystack, const std::string& needle);

    /**
     * libcurl write callback — appends received data to a string.
     *
     * This is a static function because libcurl requires a C-style function pointer.
     * The `data` parameter is set via CURLOPT_WRITEDATA to point to our response string.
     *
     * Implementation:
     *   data->append(ptr, size * nmemb)
     *   return size * nmemb  (tells libcurl we consumed all bytes)
     */
    static size_t write_callback(char* ptr, size_t size, size_t nmemb, std::string* data);
};
