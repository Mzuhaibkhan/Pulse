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
                               const std::string& password,
                               const std::string& pipeline_id,
                               const std::string& agent_version,
                               const std::string& host_hostname)
    : host_(host)
    , port_(port)
    , password_(password)
    , pipeline_id_(pipeline_id)
    , agent_version_(agent_version)
    , host_hostname_(host_hostname)
    , stream_key_("pulse:telemetry:" + pipeline_id)   // Phase 4.1: stream key (was channel_)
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
              << " stream="    << stream_key_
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

    // Phase 2 (Redis hardening): authenticate before any other command.
    // %b keeps the password binary-safe; the password itself is never logged.
    if (!password_.empty()) {
        redisReply* reply = static_cast<redisReply*>(
            redisCommand(context_, "AUTH %b", password_.data(), password_.size())
        );
        if (!reply || reply->type == REDIS_REPLY_ERROR) {
            std::cerr << "[RedisPublisher] AUTH failed: "
                      << (reply ? reply->str : context_->errstr)
                      << " (" << host_ << ":" << port_ << ")\n";
            if (reply) freeReplyObject(reply);
            redisFree(context_);
            context_ = nullptr;
            return false;
        }
        freeReplyObject(reply);
    }

    std::cerr << "[RedisPublisher] Connected to Redis at "
              << host_ << ":" << port_
              << ", auth=" << (password_.empty() ? "off" : "on")
              << ", stream=" << stream_key_ << "\n";

    // Reset backoff on success
    backoff_ms_ = INITIAL_BACKOFF_MS;
    return true;
}

// ═══════════════════════════════════════════════════════════════════
// is_connected / get_buffer_size / get_published_count / get_dropped_count
// ═══════════════════════════════════════════════════════════════════

bool     RedisPublisher::is_connected()      const { return context_ != nullptr && context_->err == 0; }
size_t   RedisPublisher::get_buffer_size()    const { return publish_buffer_.size(); }
std::uint64_t RedisPublisher::get_published_count() const { return published_count_; }
std::uint64_t RedisPublisher::get_dropped_count()   const { return dropped_count_; }

// ═══════════════════════════════════════════════════════════════════
// publish_batch  (Phase 4.2 — primary API)
// ═══════════════════════════════════════════════════════════════════

/**
 * Phase 4.2: Publish all container metrics for one scrape cycle in a
 * single XADD call.
 *
 * This replaces the old pattern of calling publish() once per container,
 * which issued N PUBLISH (or N XADD) round-trips per scrape cycle.
 *
 * At 50 containers: 50 round-trips → 1 round-trip/cycle.
 * The backend subscriber (subscriber.py) transparently unpacks the
 * "containers" array and dispatches each metric to the control loop.
 */
bool RedisPublisher::publish_batch(const std::vector<ContainerMetrics>& batch) {
    if (batch.empty()) {
        return true;  // Nothing to publish
    }

    std::string payload = serialize_batch(batch);

    if (ensure_connected()) {
        if (xadd_raw(payload)) {
            // On success, drain any payloads buffered during a prior outage
            drain_buffer();
            return true;
        }
        // xadd_raw failed — fall through to buffering
    }

    // Buffer the payload (ring buffer: drop oldest when full)
    publish_buffer_.push_back(std::move(payload));
    if (publish_buffer_.size() > MAX_BUFFER_SIZE) {
        publish_buffer_.pop_front();
        ++dropped_count_;
        std::cerr << "[RedisPublisher] Buffer full — dropped oldest batch payload."
                  << " dropped_total=" << dropped_count_ << "\n";
    }
    return false;
}

// ═══════════════════════════════════════════════════════════════════
// publish  (legacy single-container wrapper)
// ═══════════════════════════════════════════════════════════════════

/**
 * Legacy API: publish a single container's metrics.
 * Wraps publish_batch() with a one-element vector.
 * Kept for backward compatibility; main.cpp now calls publish_batch().
 */
bool RedisPublisher::publish(const ContainerMetrics& metrics) {
    return publish_batch({metrics});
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
        if (xadd_raw(front)) {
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
// xadd_raw  (Phase 4.1 — replaces publish_raw / PUBLISH)
// ═══════════════════════════════════════════════════════════════════

/**
 * Phase 4.1: Issue a Redis XADD command instead of PUBLISH.
 *
 * Command:
 *   XADD pulse:telemetry:{pipeline_id} MAXLEN ~ 10000 * payload {json_payload}
 *
 * - MAXLEN ~ 10000: soft cap on stream length (amortised O(1) trimming)
 * - *: auto-generate entry ID (millisecond timestamp + monotonic sequence)
 * - payload: single field containing the full JSON batch string
 *
 * The backend subscriber consumes via XREADGROUP and ACKs with XACK.
 * Unacknowledged entries remain in the Pending Entries List (PEL) and
 * are redelivered on the next backend restart.
 */
bool RedisPublisher::xadd_raw(const std::string& json_payload) {
    if (!is_connected()) return false;

    // XADD {stream_key} MAXLEN ~ {MAXLEN} * payload {payload_bytes}
    redisReply* reply = static_cast<redisReply*>(
        redisCommand(context_,
                     "XADD %s MAXLEN ~ %d * payload %b",
                     stream_key_.c_str(),
                     STREAM_MAXLEN,
                     json_payload.data(),
                     json_payload.size())
    );

    // nullptr = connection lost during command (hiredis sets context_->err)
    if (!reply) {
        std::cerr << "[RedisPublisher] XADD failed: connection lost\n";
        return false;
    }

    if (reply->type == REDIS_REPLY_ERROR) {
        std::cerr << "[RedisPublisher] XADD Redis error: " << reply->str << "\n";
        freeReplyObject(reply);
        return false;
    }

    freeReplyObject(reply);
    ++published_count_;
    return true;
}

// ═══════════════════════════════════════════════════════════════════
// serialize_batch  (Phase 4.2)
// ═══════════════════════════════════════════════════════════════════

/**
 * Phase 4.2: Serialize all container metrics into one JSON payload.
 *
 * Format:
 * {
 *   "pipeline_id":   "prod-payments",
 *   "timestamp":     "2026-10-02T...",       (ISO 8601, UTC)
 *   "agent_version": "1.1.0",
 *   "host_hostname": "worker-01",
 *   "containers": [
 *     {
 *       "container_id":   "a1b2c3...",
 *       "container_name": "web-1",
 *       "metrics": {
 *         "cpu_usage_pct":    ...,
 *         "memory_usage_mb":  ...,
 *         ...
 *       }
 *     },
 *     ...
 *   ]
 * }
 *
 * The timestamp in the envelope is the scrape-cycle start time.
 * Each container entry reuses its own per-container timestamp
 * (set by metric_parser.cpp) for fine-grained timing.
 *
 * Compact JSON (no whitespace) minimises payload size over the network.
 */
std::string RedisPublisher::serialize_batch(const std::vector<ContainerMetrics>& batch) {
    json payload;

    // ── Envelope fields ──
    // Use the timestamp of the first container as the cycle timestamp.
    // All containers in a batch are scraped in the same ~3-second window.
    const std::string& cycle_ts = batch.empty() ? "" : batch[0].timestamp;

    payload["pipeline_id"]   = pipeline_id_;
    payload["timestamp"]     = cycle_ts;
    payload["agent_version"] = agent_version_;
    payload["host_hostname"] = host_hostname_;

    // ── Containers array ──
    json containers = json::array();
    for (const auto& metrics : batch) {
        json container_entry;
        container_entry["container_id"]   = metrics.container_id;
        container_entry["container_name"] = metrics.container_name;

        // Per-container timestamp (may differ slightly from cycle_ts)
        container_entry["timestamp"] = metrics.timestamp;
        container_entry["collection_duration_ms"] = metrics.collection_duration_ms;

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

        container_entry["metrics"] = m;
        containers.push_back(container_entry);
    }
    payload["containers"] = containers;

    // Compact JSON — no whitespace — minimises bytes-on-wire
    return payload.dump();
}
