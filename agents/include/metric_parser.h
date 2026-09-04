#pragma once

#include <string>
#include <cstdint>
#include <utility>
#include <nlohmann/json.hpp>

// ═══════════════════════════════════════════════════════════════════
// ContainerMetrics — The normalized output of metric parsing
// ═══════════════════════════════════════════════════════════════════

/**
 * Represents a single point-in-time metric snapshot for one container.
 *
 * All values are normalized to human-readable units:
 * - CPU: percentage (0.0 - N*100.0 where N = core count)
 * - Memory: megabytes
 * - Disk/Network: raw bytes (downstream feature pipeline handles rate calculation)
 * - Counts: integers
 */
struct ContainerMetrics {
    // ── Identity ──
    std::string container_id;       // Full 64-char container ID
    std::string container_name;     // Cleaned name (no leading '/')

    // ── Timestamp ──
    std::string timestamp;          // ISO 8601 with millisecond precision
                                    // Example: "2026-08-15T01:15:03.412Z"

    // ── CPU ──
    double cpu_usage_pct;           // 0.0 to N*100.0 (multi-core can exceed 100%)
                                    // Computed from cumulative nanosecond deltas

    // ── Memory ──
    double memory_usage_mb;         // Current resident memory in megabytes
    double memory_limit_mb;         // Container memory limit in megabytes
    double memory_usage_pct;        // (usage / limit) * 100.0
                                    // 0.0 if no limit is set

    // ── Disk I/O ──
    uint64_t disk_read_bytes;       // Total bytes read from block devices
    uint64_t disk_write_bytes;      // Total bytes written to block devices

    // ── Network ──
    uint64_t network_rx_bytes;      // Total bytes received (summed across all interfaces)
    uint64_t network_tx_bytes;      // Total bytes transmitted (summed across all interfaces)

    // ── Connection Quality ──
    int tcp_connections;            // Currently open TCP connections (not available in all configs)
    int packet_drops;               // rx_dropped + tx_dropped (summed across all interfaces)

    // ── Process ──
    int pids_current;               // Number of processes running inside the container

    // ── Agent Metadata ──
    int collection_duration_ms;     // How long it took the agent to scrape this container
                                    // Used for self-monitoring (observer effect tracking)
};

// ═══════════════════════════════════════════════════════════════════
// MetricParser — Transforms raw Docker stats JSON into ContainerMetrics
// ═══════════════════════════════════════════════════════════════════

/**
 * Stateless parser that transforms Docker Engine API /containers/{id}/stats
 * JSON responses into normalized ContainerMetrics structs.
 *
 * Key challenges this parser handles:
 * 1. CPU stats are cumulative nanosecond counters — we compute the delta
 * 2. Network stats are per-interface — we aggregate across all interfaces
 * 3. Disk I/O stats use a recursive array structure with operation names
 * 4. Some fields (pids_stats, blkio_stats) may be empty or missing
 * 5. Memory limit may be 0 or very large (no limit set)
 *
 * Thread safety: Stateless — safe to call from any thread.
 */
class MetricParser {
public:
    /**
     * Parse raw Docker stats JSON into a normalized ContainerMetrics struct.
     *
     * @param raw_json               Raw JSON string from Docker stats API
     * @param container_id           Container ID to embed in the result
     * @param container_name         Container name to embed in the result
     * @param collection_duration_ms Time taken to collect this sample (milliseconds)
     * @return ContainerMetrics with all fields populated
     *
     * Error handling:
     *   - JSON parse failure → throw std::runtime_error with descriptive message
     *   - Missing fields → use safe defaults (0, 0.0) via json::value() with defaults
     *   - Never crash on malformed input — always return a valid struct
     */
    ContainerMetrics parse(const std::string& raw_json,
                           const std::string& container_id,
                           const std::string& container_name,
                           int collection_duration_ms = 0);

    /**
     * Validate that parsed metrics are within physically sane ranges.
     *
     * Validation rules:
     *   - cpu_usage_pct:    >= 0.0 AND <= 10000.0 (100 cores * 100%)
     *   - memory_usage_mb:  >= 0.0 AND <= 1000000.0 (1 TB)
     *   - memory_limit_mb:  >= 0.0
     *   - memory_usage_pct: >= 0.0 AND <= 100.0
     *   - pids_current:     >= 0 AND <= 1000000
     *   - packet_drops:     >= 0
     *
     * Returns false for any violation. Caller decides whether to publish or skip.
     */
    bool validate(const ContainerMetrics& metrics) const;

private:
    /**
     * Calculate CPU usage percentage from Docker stats JSON.
     *
     * Docker stats API returns CUMULATIVE nanosecond counters.
     * Formula: cpu_percent = (cpu_delta / system_delta) * online_cpus * 100.0
     *
     * Edge cases:
     *   - system_delta == 0 → return 0.0 (no time has passed)
     *   - cpu_delta < 0 → return 0.0 (counter overflow, extremely rare)
     *   - online_cpus missing → fallback to percpu_usage array length
     *   - percpu_usage also missing → default to 1 core
     */
    double calculate_cpu_percent(const nlohmann::json& stats);

    /**
     * Aggregate network bytes across all interfaces (eth0, eth1, ...).
     * Sums rx_bytes and tx_bytes across ALL interface objects in "networks".
     * Returns (0, 0) if "networks" is missing or not an object.
     */
    std::pair<uint64_t, uint64_t> aggregate_network_bytes(const nlohmann::json& networks);

    /**
     * Aggregate packet drops across all network interfaces.
     * Sums rx_dropped + tx_dropped across all interface objects.
     * Returns 0 if "networks" is missing or not an object.
     */
    int aggregate_packet_drops(const nlohmann::json& networks);

    /**
     * Extract disk I/O bytes from blkio_stats.io_service_bytes_recursive.
     * Filters for op == "read" and op == "write" (case-insensitive).
     * Returns (0, 0) if blkio_stats or the recursive array is missing/null.
     */
    std::pair<uint64_t, uint64_t> extract_disk_io(const nlohmann::json& blkio_stats);

    /**
     * Generate ISO 8601 timestamp with millisecond precision.
     * Format: "2026-08-15T01:15:03.412Z"
     * Always uses UTC (gmtime) for cross-timezone consistency.
     */
    std::string generate_timestamp();
};
