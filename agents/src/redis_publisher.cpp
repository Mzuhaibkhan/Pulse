#include "redis_publisher.h"

#include <nlohmann/json.hpp>
#include <chrono>
#include <cstring>    // gethostname
#include <algorithm>  // std::min
#include <iostream>

#ifdef _WIN32
  #include <windows.h>
#else
  #include <unistd.h>
#endif

using json = nlohmann::json;
using namespace std::chrono;

// ═══════════════════════════════════════════════════════════════════
// Constructor
// ═══════════════════════════════════════════════════════════════════

RedisPublisher::RedisPublisher(const std::string& host,
                               int port,
                               const std::string& pipeline_id,
                               const std::string& agent_version,
                               const std::string& host_hostname)
    : host_(host)
    , port_(port)
    , pipeline_id_(pipeline_id)
    , agent_version_(agent_version)
    , host_hostname_(host_hostname)
    , channel_("pulse:telemetry:" + pipeline_id)
    , context_(nullptr)
    , published_count_(0)
    , dropped_count_(0)
    , backoff_ms_(INITIAL_BACKOFF_MS)
    , last_connect_attempt_(steady_clock::time_point{})  // epoch → triggers immediate first attempt
{
    // Auto-resolve hostname when not provided
    if (host_hostname_.empty()) {
#ifdef _WIN32
        char hostname[256];
        DWORD size = sizeof(hostname);
        if (GetComputerNameA(hostname, &size)) {
            host_hostname_ = std::string(hostname);
        } else {
            host_hostname_ = "unknown";
        }
#else
        char hostname[256];
        if (gethostname(hostname, sizeof(hostname)) == 0) {
            host_hostname_ = std::string(hostname);
        } else {
            host_hostname_ = "unknown";
        }
#endif
    }
}

// ═══════════════════════════════════════════════════════════════════
// Destructor
// ═══════════════════════════════════════════════════════════════════

RedisPublisher::~RedisPublisher() {
    std::cerr << "[RedisPublisher] Shutting down."
              << " published=" << published_count_
              << " dropped="   << dropped_count_
              << " buffered="  << publish_buffer_.size()
              << "\n";

    if (context_) {
        redisFree(context_);
        context_ = nullptr;
    }
}

// ═══════════════════════════════════════════════════════════════════
// connect
// ═══════════════════════════════════════════════════════════════════

bool RedisPublisher::connect() {
    // Already connected — nothing to do
    if (context_ && context_->err == 0) {
        return true;
    }

    // Free any stale error context
    if (context_) {
        redisFree(context_);
        context_ = nullptr;
    }

    // 1.5-second total timeout (1s + 500,000 µs)
    struct timeval timeout = {1, 500000};
    context_ = redisConnectWithTimeout(host_.c_str(), port_, timeout);

    if (!context_) {
        std::cerr << "[RedisPublisher] redisConnectWithTimeout returned NULL for "
                  << host_ << ":" << port_ << "\n";
        return false;
    }

    if (context_->err) {
        std::cerr << "[RedisPublisher] Connection error: " << context_->errstr
                  << " (" << host_ << ":" << port_ << ")\n";
        redisFree(context_);
        context_ = nullptr;
        return false;
    }

    std::cerr << "[RedisPublisher] Connected to Redis at "
              << host_ << ":" << port_
              << ", channel=" << channel_ << "\n";

    // Reset backoff on success
    backoff_ms_ = INITIAL_BACKOFF_MS;
    return true;
}

// ═══════════════════════════════════════════════════════════════════
// is_connected
// ═══════════════════════════════════════════════════════════════════

bool RedisPublisher::is_connected() const {
    return context_ != nullptr && context_->err == 0;
}

// ═══════════════════════════════════════════════════════════════════
// get_buffer_size / get_published_count / get_dropped_count
// ═══════════════════════════════════════════════════════════════════

size_t   RedisPublisher::get_buffer_size()    const { return publish_buffer_.size(); }
uint64_t RedisPublisher::get_published_count() const { return published_count_; }
uint64_t RedisPublisher::get_dropped_count()   const { return dropped_count_; }

// ═══════════════════════════════════════════════════════════════════
// publish  (main API)
// ═══════════════════════════════════════════════════════════════════

bool RedisPublisher::publish(const ContainerMetrics& metrics) {
    std::string payload = serialize(metrics);

    if (ensure_connected()) {
        if (publish_raw(payload)) {
            // On success, try to drain any buffered payloads from a prior outage
            drain_buffer();
            return true;
        }
        // publish_raw failed — fall through to buffering
    }

    // Buffer the payload (ring buffer: drop oldest when full)
    publish_buffer_.push_back(std::move(payload));
    if (publish_buffer_.size() > MAX_BUFFER_SIZE) {
        publish_buffer_.pop_front();
        ++dropped_count_;
        std::cerr << "[RedisPublisher] Buffer full — dropped oldest payload."
                  << " dropped_total=" << dropped_count_ << "\n";
    }
    return false;
}

// ═══════════════════════════════════════════════════════════════════
// ensure_connected  (non-blocking exponential backoff)
// ═══════════════════════════════════════════════════════════════════

bool RedisPublisher::ensure_connected() {
    if (is_connected()) return true;

    auto now     = steady_clock::now();
    auto elapsed = duration_cast<milliseconds>(now - last_connect_attempt_).count();

    // Not enough time since last attempt — return immediately, don't block
    if (elapsed < backoff_ms_) {
        return false;
    }

    last_connect_attempt_ = now;
    bool success = connect();

    if (!success) {
        // Double backoff, capped at MAX_BACKOFF_MS
        backoff_ms_ = std::min(backoff_ms_ * 2, MAX_BACKOFF_MS);
        std::cerr << "[RedisPublisher] Reconnect failed, next attempt in "
                  << backoff_ms_ << "ms\n";
    }

    return success;
}

// ═══════════════════════════════════════════════════════════════════
// drain_buffer
// ═══════════════════════════════════════════════════════════════════

void RedisPublisher::drain_buffer() {
    if (publish_buffer_.empty()) return;

    int drained = 0;
    while (!publish_buffer_.empty()) {
        const std::string& front = publish_buffer_.front();
        if (publish_raw(front)) {
            publish_buffer_.pop_front();
            ++drained;
        } else {
            // Redis went down again mid-drain — stop and keep remaining buffer
            break;
        }
    }

    if (drained > 0) {
        std::cerr << "[RedisPublisher] Drained " << drained
                  << " buffered payloads. remaining=" << publish_buffer_.size() << "\n";
    }
}

// ═══════════════════════════════════════════════════════════════════
// publish_raw
// ═══════════════════════════════════════════════════════════════════

bool RedisPublisher::publish_raw(const std::string& json_payload) {
    if (!is_connected()) return false;

    // Use binary-safe %b to handle embedded quotes or any special chars in JSON
    redisReply* reply = static_cast<redisReply*>(
        redisCommand(context_,
                     "PUBLISH %s %b",
                     channel_.c_str(),
                     json_payload.data(),
                     json_payload.size())
    );

    // nullptr = connection lost during command (hiredis sets context_->err)
    if (!reply) {
        std::cerr << "[RedisPublisher] PUBLISH failed: connection lost\n";
        return false;
    }

    if (reply->type == REDIS_REPLY_ERROR) {
        std::cerr << "[RedisPublisher] PUBLISH Redis error: " << reply->str << "\n";
        freeReplyObject(reply);
        return false;
    }

    freeReplyObject(reply);
    ++published_count_;
    return true;
}

// ═══════════════════════════════════════════════════════════════════
// serialize
// ═══════════════════════════════════════════════════════════════════

std::string RedisPublisher::serialize(const ContainerMetrics& metrics) {
    json payload;

    // ── Envelope fields ──
    payload["pipeline_id"]           = pipeline_id_;
    payload["container_id"]          = metrics.container_id;
    payload["container_name"]        = metrics.container_name;
    payload["timestamp"]             = metrics.timestamp;
    payload["agent_version"]         = agent_version_;
    payload["host_hostname"]         = host_hostname_;
    payload["collection_duration_ms"] = metrics.collection_duration_ms;

    // ── Nested metrics object ──
    json m;
    m["cpu_usage_pct"]    = metrics.cpu_usage_pct;
    m["memory_usage_mb"]  = metrics.memory_usage_mb;
    m["memory_limit_mb"]  = metrics.memory_limit_mb;
    m["memory_usage_pct"] = metrics.memory_usage_pct;
    m["disk_read_bytes"]  = metrics.disk_read_bytes;
    m["disk_write_bytes"] = metrics.disk_write_bytes;
    m["network_rx_bytes"] = metrics.network_rx_bytes;
    m["network_tx_bytes"] = metrics.network_tx_bytes;
    m["tcp_connections"]  = metrics.tcp_connections;
    m["packet_drops"]     = metrics.packet_drops;
    m["pids_current"]     = metrics.pids_current;

    payload["metrics"] = m;

    // Compact JSON — no whitespace — minimises payload size over Pub/Sub
    return payload.dump();
}
