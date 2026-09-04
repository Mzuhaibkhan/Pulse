#include "metric_parser.h"
#include <chrono>
#include <ctime>
#include <cstdio>       // snprintf
#include <algorithm>    // std::transform
#include <cctype>       // ::tolower
#include <stdexcept>    // std::runtime_error

using json = nlohmann::json;

// ═══════════════════════════════════════════════════════════════════
// parse
// ═══════════════════════════════════════════════════════════════════

ContainerMetrics MetricParser::parse(
    const std::string& raw_json,
    const std::string& container_id,
    const std::string& container_name,
    int collection_duration_ms)
{
    ContainerMetrics metrics{};

    // Parse JSON — may throw json::parse_error propagated as std::runtime_error
    json stats;
    try {
        stats = json::parse(raw_json);
    } catch (const json::parse_error& e) {
        throw std::runtime_error(
            std::string("MetricParser: failed to parse Docker stats JSON: ") + e.what());
    }

    // ── Identity ──
    metrics.container_id = container_id;
    metrics.container_name = container_name;
    metrics.collection_duration_ms = collection_duration_ms;

    // ── Timestamp (generated client-side, always UTC) ──
    metrics.timestamp = generate_timestamp();

    // ── CPU ──
    metrics.cpu_usage_pct = calculate_cpu_percent(stats);

    // ── Memory ──
    // Docker API returns bytes — convert to MB
    // "memory_stats": { "usage": 536870912, "limit": 1073741824, ... }
    if (stats.contains("memory_stats")) {
        const auto& mem = stats["memory_stats"];

        uint64_t usage_bytes = mem.value("usage", static_cast<uint64_t>(0));
        uint64_t limit_bytes = mem.value("limit", static_cast<uint64_t>(0));

        metrics.memory_usage_mb = static_cast<double>(usage_bytes) / (1024.0 * 1024.0);
        metrics.memory_limit_mb = static_cast<double>(limit_bytes) / (1024.0 * 1024.0);

        // Check for "no limit" scenarios:
        // - limit == 0: no limit set
        // - limit > 1 TB (1,000,000 MB): effectively unlimited (some kernels report max uint64)
        if (limit_bytes == 0 || metrics.memory_limit_mb > 1000000.0) {
            metrics.memory_usage_pct = 0.0;  // Cannot compute percentage without a real limit
        } else {
            metrics.memory_usage_pct = (metrics.memory_usage_mb / metrics.memory_limit_mb) * 100.0;
        }
    } else {
        metrics.memory_usage_mb = 0.0;
        metrics.memory_limit_mb = 0.0;
        metrics.memory_usage_pct = 0.0;
    }

    // ── Disk I/O ──
    if (stats.contains("blkio_stats")) {
        auto [read_bytes, write_bytes] = extract_disk_io(stats["blkio_stats"]);
        metrics.disk_read_bytes = read_bytes;
        metrics.disk_write_bytes = write_bytes;
    } else {
        metrics.disk_read_bytes = 0;
        metrics.disk_write_bytes = 0;
    }

    // ── Network ──
    if (stats.contains("networks") && !stats["networks"].is_null()) {
        auto [rx, tx] = aggregate_network_bytes(stats["networks"]);
        metrics.network_rx_bytes = rx;
        metrics.network_tx_bytes = tx;
        metrics.packet_drops = aggregate_packet_drops(stats["networks"]);
    } else {
        metrics.network_rx_bytes = 0;
        metrics.network_tx_bytes = 0;
        metrics.packet_drops = 0;
    }

    // ── TCP connections — not directly available from Docker stats API ──
    // Would require reading /proc/net/tcp inside the container.
    // Set to 0 for now — feature pipeline handles this.
    metrics.tcp_connections = 0;

    // ── PIDs ──
    if (stats.contains("pids_stats")) {
        metrics.pids_current = stats["pids_stats"].value("current", 0);
    } else {
        metrics.pids_current = 0;
    }

    return metrics;
}

// ═══════════════════════════════════════════════════════════════════
// validate
// ═══════════════════════════════════════════════════════════════════

bool MetricParser::validate(const ContainerMetrics& metrics) const {
    // CPU: allow 0-10000% (100 cores × 100%)
    if (metrics.cpu_usage_pct < 0.0 || metrics.cpu_usage_pct > 10000.0) {
        return false;
    }

    // Memory: non-negative, within 1 TB
    if (metrics.memory_usage_mb < 0.0 || metrics.memory_usage_mb > 1000000.0) {
        return false;
    }
    if (metrics.memory_limit_mb < 0.0) {
        return false;
    }
    if (metrics.memory_usage_pct < 0.0 || metrics.memory_usage_pct > 100.0) {
        return false;
    }

    // PIDs: sane range
    if (metrics.pids_current < 0 || metrics.pids_current > 1000000) {
        return false;
    }

    // Packet drops: non-negative
    if (metrics.packet_drops < 0) {
        return false;
    }

    return true;
}

// ═══════════════════════════════════════════════════════════════════
// calculate_cpu_percent
// ═══════════════════════════════════════════════════════════════════

double MetricParser::calculate_cpu_percent(const nlohmann::json& stats) {
    // Extract current and previous CPU usage counters.
    // Docker provides both in a single stats response (with stream=false).

    uint64_t cpu_total = 0;
    uint64_t precpu_total = 0;
    uint64_t system_cpu = 0;
    uint64_t presystem_cpu = 0;
    int online_cpus = 1;

    // ── Current reading ──
    if (stats.contains("cpu_stats")) {
        const auto& cs = stats["cpu_stats"];

        if (cs.contains("cpu_usage") && cs["cpu_usage"].contains("total_usage")) {
            cpu_total = cs["cpu_usage"]["total_usage"].get<uint64_t>();
        }

        system_cpu = cs.value("system_cpu_usage", static_cast<uint64_t>(0));

        // Online CPUs — prefer explicit field, fall back to percpu_usage array length
        if (cs.contains("online_cpus") && cs["online_cpus"].is_number()) {
            online_cpus = cs["online_cpus"].get<int>();
        } else if (cs.contains("cpu_usage") &&
                   cs["cpu_usage"].contains("percpu_usage") &&
                   cs["cpu_usage"]["percpu_usage"].is_array()) {
            online_cpus = static_cast<int>(cs["cpu_usage"]["percpu_usage"].size());
        }
        // Final fallback: online_cpus stays at 1
    }

    // ── Previous reading ──
    if (stats.contains("precpu_stats")) {
        const auto& pcs = stats["precpu_stats"];

        if (pcs.contains("cpu_usage") && pcs["cpu_usage"].contains("total_usage")) {
            precpu_total = pcs["cpu_usage"]["total_usage"].get<uint64_t>();
        }

        presystem_cpu = pcs.value("system_cpu_usage", static_cast<uint64_t>(0));
    }

    // ── Compute deltas ──
    double cpu_delta    = static_cast<double>(cpu_total)    - static_cast<double>(precpu_total);
    double system_delta = static_cast<double>(system_cpu)   - static_cast<double>(presystem_cpu);

    // ── Edge cases ──
    if (system_delta <= 0.0) return 0.0;   // No time has passed (or overflow)
    if (cpu_delta    <  0.0) return 0.0;   // Counter overflow (extremely rare)
    if (online_cpus  <= 0)   online_cpus = 1; // Safety fallback

    // ── Formula ──
    double cpu_percent = (cpu_delta / system_delta) * static_cast<double>(online_cpus) * 100.0;

    return cpu_percent;
}

// ═══════════════════════════════════════════════════════════════════
// aggregate_network_bytes
// ═══════════════════════════════════════════════════════════════════

std::pair<uint64_t, uint64_t> MetricParser::aggregate_network_bytes(
    const nlohmann::json& networks)
{
    uint64_t total_rx = 0;
    uint64_t total_tx = 0;

    if (!networks.is_object()) return {0, 0};

    // Iterate over all network interfaces (eth0, eth1, ...)
    for (auto& [iface_name, iface_stats] : networks.items()) {
        if (!iface_stats.is_object()) continue;

        total_rx += iface_stats.value("rx_bytes", static_cast<uint64_t>(0));
        total_tx += iface_stats.value("tx_bytes", static_cast<uint64_t>(0));
    }

    return {total_rx, total_tx};
}

// ═══════════════════════════════════════════════════════════════════
// aggregate_packet_drops
// ═══════════════════════════════════════════════════════════════════

int MetricParser::aggregate_packet_drops(const nlohmann::json& networks) {
    int total_drops = 0;

    if (!networks.is_object()) return 0;

    for (auto& [iface_name, iface_stats] : networks.items()) {
        if (!iface_stats.is_object()) continue;

        total_drops += iface_stats.value("rx_dropped", 0);
        total_drops += iface_stats.value("tx_dropped", 0);
    }

    return total_drops;
}

// ═══════════════════════════════════════════════════════════════════
// extract_disk_io
// ═══════════════════════════════════════════════════════════════════

std::pair<uint64_t, uint64_t> MetricParser::extract_disk_io(
    const nlohmann::json& blkio_stats)
{
    uint64_t total_read  = 0;
    uint64_t total_write = 0;

    // Navigate to io_service_bytes_recursive
    if (!blkio_stats.contains("io_service_bytes_recursive")) return {0, 0};

    const auto& io_array = blkio_stats["io_service_bytes_recursive"];

    // Can be null in some Docker configurations (e.g., cgroup v2 without blkio)
    if (io_array.is_null() || !io_array.is_array()) return {0, 0};

    for (const auto& entry : io_array) {
        if (!entry.is_object()) continue;
        if (!entry.contains("op") || !entry.contains("value")) continue;

        std::string op = entry["op"].get<std::string>();

        // Case-insensitive comparison — Docker versions may use "Read"/"Write" or "read"/"write"
        std::transform(op.begin(), op.end(), op.begin(), ::tolower);

        uint64_t value = entry["value"].get<uint64_t>();

        if (op == "read") {
            total_read += value;
        } else if (op == "write") {
            total_write += value;
        }
        // Ignore "sync", "async", "discard", "total"
    }

    return {total_read, total_write};
}

// ═══════════════════════════════════════════════════════════════════
// generate_timestamp
// ═══════════════════════════════════════════════════════════════════

std::string MetricParser::generate_timestamp() {
    using namespace std::chrono;

    auto now = system_clock::now();
    auto time_t_now = system_clock::to_time_t(now);

    // Extract milliseconds component (0-999)
    auto ms = duration_cast<milliseconds>(now.time_since_epoch()) % 1000;

    // Format: 2026-08-15T01:15:03
    char date_buf[32];
    std::strftime(date_buf, sizeof(date_buf), "%Y-%m-%dT%H:%M:%S",
                  std::gmtime(&time_t_now));  // UTC — never localtime

    // Append milliseconds and UTC indicator: .412Z
    char result[40];
    std::snprintf(result, sizeof(result), "%s.%03dZ",
                  date_buf, static_cast<int>(ms.count()));

    return std::string(result);
}
