#pragma once

#include <string>
#include <deque>
#include <cstdint>
#include <chrono>
#include <hiredis/hiredis.h>
#include "metric_parser.h"

// ═══════════════════════════════════════════════════════════════════
// RedisPublisher — Publishes metric payloads to Redis Pub/Sub
// ═══════════════════════════════════════════════════════════════════

/**
 * Manages the connection to Redis and publishes serialized metric
 * payloads to a pipeline-specific Pub/Sub channel.
 *
 * Key features:
 * - Automatic reconnection with exponential backoff (100ms → 5000ms)
 * - Bounded ring buffer (100 payloads) for surviving short Redis outages
 * - Buffer drain on successful reconnection (replays missed data)
 * - Internal counters for health monitoring (published, dropped, buffered)
 *
 * Channel naming convention:
 *   pulse:telemetry:{pipeline_id}
 *   Example: pulse:telemetry:prod-payments
 *
 * Thread safety: NOT thread-safe. Designed for single-threaded polling loop.
 */
class RedisPublisher {
public:
    /**
     * Construct a RedisPublisher.
     *
     * @param host           Redis hostname (e.g., "redis" for Docker DNS)
     * @param port           Redis port (default: 6379)
     * @param pipeline_id    Pipeline identifier for channel naming and payload tagging
     * @param agent_version  Version string to embed in payloads (e.g., "1.0.0")
     * @param host_hostname  Hostname of the machine running the agent (auto-resolved if empty)
     *
     * Sets channel_ = "pulse:telemetry:" + pipeline_id.
     * If host_hostname is empty, resolves via gethostname() syscall.
     */
    RedisPublisher(const std::string& host,
                   int port,
                   const std::string& pipeline_id,
                   const std::string& agent_version = "1.0.0",
                   const std::string& host_hostname = "");

    /**
     * Destructor — disconnects from Redis and logs final counters.
     */
    ~RedisPublisher();

    // Non-copyable; owns a hiredis context handle
    RedisPublisher(const RedisPublisher&) = delete;
    RedisPublisher& operator=(const RedisPublisher&) = delete;

    /**
     * Establish connection to Redis.
     *
     * Uses redisConnectWithTimeout (1.5s). Resets backoff on success.
     *
     * @return true if connected successfully, false otherwise
     */
    bool connect();

    /**
     * Serialize metrics and publish to Redis Pub/Sub channel.
     *
     * On success:   publishes immediately and drains any backlog.
     * On failure:   buffers up to MAX_BUFFER_SIZE payloads (ring-buffer;
     *               oldest is dropped when full).
     *
     * @param metrics  ContainerMetrics to serialize and publish
     * @return true if published immediately, false if buffered or dropped
     */
    bool publish(const ContainerMetrics& metrics);

    /**
     * @return true if context_ is non-null and has no error flag
     */
    bool is_connected() const;

    /** Number of payloads currently in the ring buffer (unsent). */
    size_t get_buffer_size() const;

    /** Total successfully published payloads since construction. */
    uint64_t get_published_count() const;

    /** Total dropped payloads (buffer overflow) since construction. */
    uint64_t get_dropped_count() const;

private:
    // ── Configuration ──
    std::string host_;
    int         port_;
    std::string pipeline_id_;
    std::string agent_version_;
    std::string host_hostname_;
    std::string channel_;          ///< "pulse:telemetry:{pipeline_id}"

    // ── Connection ──
    redisContext* context_;

    // ── Publish Buffer (ring buffer, bounded) ──
    static constexpr size_t MAX_BUFFER_SIZE = 100;
    std::deque<std::string> publish_buffer_;

    // ── Statistics ──
    uint64_t published_count_;
    uint64_t dropped_count_;

    // ── Reconnection Backoff ──
    int backoff_ms_;
    std::chrono::steady_clock::time_point last_connect_attempt_;
    static constexpr int INITIAL_BACKOFF_MS = 100;
    static constexpr int MAX_BACKOFF_MS     = 5000;

    /**
     * Serialize ContainerMetrics to the enriched JSON payload format:
     * {
     *   "pipeline_id":           "...",
     *   "container_id":          "...",
     *   "container_name":        "...",
     *   "timestamp":             "...",
     *   "agent_version":         "...",
     *   "host_hostname":         "...",
     *   "collection_duration_ms": N,
     *   "metrics": {
     *     "cpu_usage_pct":       ...,
     *     "memory_usage_mb":     ...,
     *     "memory_limit_mb":     ...,
     *     "memory_usage_pct":    ...,
     *     "disk_read_bytes":     ...,
     *     "disk_write_bytes":    ...,
     *     "network_rx_bytes":    ...,
     *     "network_tx_bytes":    ...,
     *     "tcp_connections":     ...,
     *     "packet_drops":        ...,
     *     "pids_current":        ...
     *   }
     * }
     */
    std::string serialize(const ContainerMetrics& metrics);

    /**
     * Ensure a valid Redis connection, using non-blocking exponential backoff.
     *
     * Returns immediately without sleeping if backoff window has not elapsed.
     * Doubles backoff_ms_ (up to MAX_BACKOFF_MS) on each failed attempt.
     *
     * @return true if connected, false if still waiting or connection failed
     */
    bool ensure_connected();

    /**
     * Drain the ring buffer by replaying buffered payloads in FIFO order.
     * Called after every successful publish. Stops if Redis drops again.
     */
    void drain_buffer();

    /**
     * Issue a Redis PUBLISH command for a single serialized payload.
     *
     * Uses binary-safe %b format specifier so embedded quotes/nulls in
     * JSON are handled correctly.
     *
     * @return true on success, false on any Redis or reply error
     */
    bool publish_raw(const std::string& json_payload);
};
