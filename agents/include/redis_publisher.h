#pragma once

#include <string>
#include <deque>
#include <vector>
#include <cstdint>
#include <chrono>
#include <hiredis/hiredis.h>
#include "metric_parser.h"
using namespace std;

// ═══════════════════════════════════════════════════════════════════
// RedisPublisher — Publishes metric payloads to Redis Streams (XADD)
// ═══════════════════════════════════════════════════════════════════

/**
 * Manages the connection to Redis and publishes telemetry payloads
 * to a pipeline-specific Redis Stream via XADD.
 *
 * UPGRADE (Phase 4.1 — Project Afterburner):
 *   BEFORE: PUBLISH {channel} {payload}  — fire-and-forget Pub/Sub.
 *           Messages lost if backend is down during publish.
 *   AFTER:  XADD {stream} MAXLEN ~10000 * payload {payload}
 *           Messages persist in Redis until the backend ACKs them
 *           via XACK. Backend restart → unACKed messages redelivered.
 *   Delivery: at-least-once (duplicates handled by idempotent DB inserts).
 *
 * UPGRADE (Phase 4.2 — Project Afterburner):
 *   BEFORE: One XADD per container per scrape cycle (N round-trips/cycle).
 *   AFTER:  publish_batch() collects all ContainerMetrics for the cycle
 *           and calls ONE XADD with a JSON "containers" array.
 *           At 50 containers: 50 round-trips → 1 round-trip per cycle.
 *           The backend subscriber unpacks the batch transparently.
 *
 * Key features:
 *   - Automatic reconnection with exponential backoff (100ms → 5000ms)
 *   - Bounded ring buffer (200 payloads) for surviving Redis outages
 *   - Buffer drain on reconnect (replays missed batches FIFO)
 *   - Internal counters for health monitoring (published, dropped, buffered)
 *   - MAXLEN ~10000 per stream — caps Redis memory regardless of backend lag
 *
 * Stream naming convention:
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
     * @param password       Redis AUTH password; empty = skip AUTH
     * @param pipeline_id    Pipeline identifier for stream naming and payload tagging
     * @param agent_version  Version string to embed in payloads (e.g., "1.1.0")
     * @param host_hostname  Hostname of the machine running the agent (auto-resolved if empty)
     *
     * Sets stream_key_ = "pulse:telemetry:" + pipeline_id.
     * If host_hostname is empty, resolves via gethostname() syscall.
     */
    RedisPublisher(const std::string& host,
                   int port,
                   const std::string& password,
                   const std::string& pipeline_id,
                   const std::string& agent_version = "1.1.0",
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
     * Uses redisConnectWithTimeout (1.5s), then issues AUTH when a password
     * is configured. Resets backoff on success.
     *
     * @return true if connected successfully, false otherwise
     */
    bool connect();

    /**
     * [Phase 4.2] Batch-publish metrics for all containers in one scrape cycle.
     *
     * Serializes all ContainerMetrics into a single JSON payload with a
     * "containers" array, then issues ONE XADD to the pipeline stream.
     * This replaces the old pattern of calling publish() once per container.
     *
     * Payload format:
     * {
     *   "pipeline_id":            "prod-payments",
     *   "timestamp":              "2026-10-02T...",
     *   "agent_version":          "1.1.0",
     *   "host_hostname":          "worker-01",
     *   "containers": [
     *     { "container_id": "...", "container_name": "...", "metrics": {...} },
     *     ...
     *   ]
     * }
     *
     * On success: drains any backlog from prior outage.
     * On failure: buffers the serialized payload (ring buffer; oldest dropped
     *             when full at MAX_BUFFER_SIZE).
     *
     * @param batch  List of ContainerMetrics for all scraped containers
     * @return true if published immediately, false if buffered or dropped
     */
    bool publish_batch(const std::vector<ContainerMetrics>& batch);

    /**
     * [Legacy / single-container] Serialize and publish one container's metrics.
     *
     * Kept for backward compatibility with code that calls publish() per container.
     * Internally calls publish_batch() with a single-element vector.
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
    std::uint64_t get_published_count() const;

    /** Total dropped payloads (buffer overflow) since construction. */
    std::uint64_t get_dropped_count() const;

private:
    // ── Configuration ──
    std::string host_;
    int         port_;
    std::string password_;         ///< Never logged
    std::string pipeline_id_;
    std::string agent_version_;
    std::string host_hostname_;
    std::string stream_key_;       ///< "pulse:telemetry:{pipeline_id}"

    // ── Connection ──
    redisContext* context_;

    // ── Publish Buffer (ring buffer, bounded) ──
    // Stores serialized batch payloads from failed XADD attempts.
    // Drained FIFO when connection is restored.
    static constexpr size_t MAX_BUFFER_SIZE = 200;  // ~2× scrape cycles at 100 containers
    std::deque<std::string> publish_buffer_;

    // ── Statistics ──
    std::uint64_t published_count_;
    std::uint64_t dropped_count_;

    // ── Reconnection Backoff ──
    int backoff_ms_;
    std::chrono::steady_clock::time_point last_connect_attempt_;
    static constexpr int INITIAL_BACKOFF_MS = 100;
    static constexpr int MAX_BACKOFF_MS     = 5000;

    // ── MAXLEN for Redis Streams ──
    // Caps the stream at ~10,000 entries. The ~ (approximate trimming)
    // makes trimming amortised O(1) instead of O(trimmed entries).
    static constexpr int STREAM_MAXLEN = 10000;

    /**
     * Serialize a batch of ContainerMetrics into the v2 batch JSON format.
     *
     * @param batch  List of ContainerMetrics (may be empty → empty containers array)
     * @return JSON string in the Phase 4.2 batch format
     */
    std::string serialize_batch(const std::vector<ContainerMetrics>& batch);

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
     * Called after every successful XADD. Stops if Redis drops again.
     */
    void drain_buffer();

    /**
     * Issue a Redis XADD command for a single serialized payload.
     *
     * Command issued:
     *   XADD pulse:telemetry:{pipeline_id} MAXLEN ~ {STREAM_MAXLEN} * payload {json}
     *
     * The * auto-generates a stream entry ID (millisecond timestamp + sequence).
     * The binary-safe %b format specifier handles embedded JSON characters safely.
     *
     * @return true on success, false on any Redis or reply error
     */
    bool xadd_raw(const std::string& json_payload);
};
