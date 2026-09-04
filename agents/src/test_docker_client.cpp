#include "docker_client.h"
#include "metric_parser.h"
#include <iostream>
#include <iomanip>

int main() {
    try {
        DockerClient client("/var/run/docker.sock");
        MetricParser parser;
        std::cout << "DockerClient + MetricParser initialized successfully\n\n";

        // List containers (exclude pulse infrastructure)
        auto containers = client.list_containers(
            {"pulse-agent", "pulse-redis"},  // exclude by name
            "com.pulse.role",                // exclude label key
            "infrastructure"                 // exclude label value
        );

        std::cout << "Found " << containers.size() << " monitored containers:\n";

        for (const auto& c : containers) {
            std::cout << "\n  ┌─ " << c.name << " (" << c.short_id << ") [" << c.image << "]\n";

            // Phase 2: Fetch raw stats JSON
            std::string raw_stats;
            try {
                raw_stats = client.get_container_stats(c.id);
                std::cout << "  │  Stats JSON size : " << raw_stats.size() << " bytes\n";
            } catch (const DockerApiError& e) {
                std::cout << "  │  Stats error     : " << e.what() << "\n";
                continue;
            }

            // Phase 3: Parse stats into ContainerMetrics
            try {
                auto metrics = parser.parse(raw_stats, c.id, c.name, /*collection_ms=*/0);
                bool valid   = parser.validate(metrics);

                std::cout << std::fixed << std::setprecision(2);
                std::cout << "  │  Timestamp       : " << metrics.timestamp << "\n";
                std::cout << "  │  CPU usage       : " << metrics.cpu_usage_pct      << " %\n";
                std::cout << "  │  Memory usage    : " << metrics.memory_usage_mb    << " MB"
                          << " (" << metrics.memory_usage_pct << " %)\n";
                std::cout << "  │  Memory limit    : " << metrics.memory_limit_mb    << " MB\n";
                std::cout << "  │  Disk read       : " << metrics.disk_read_bytes    << " B\n";
                std::cout << "  │  Disk write      : " << metrics.disk_write_bytes   << " B\n";
                std::cout << "  │  Net RX          : " << metrics.network_rx_bytes   << " B\n";
                std::cout << "  │  Net TX          : " << metrics.network_tx_bytes   << " B\n";
                std::cout << "  │  Packet drops    : " << metrics.packet_drops       << "\n";
                std::cout << "  │  PIDs            : " << metrics.pids_current       << "\n";
                std::cout << "  └─ Validation      : " << (valid ? "PASS ✓" : "FAIL ✗") << "\n";
            } catch (const std::exception& e) {
                std::cout << "  └─ Parse error     : " << e.what() << "\n";
            }
        }

        std::cout << "\nCircuit state: "
                  << (client.get_circuit_state() == CircuitState::CLOSED ? "CLOSED" : "OTHER")
                  << "\n";

        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Fatal error: " << e.what() << "\n";
        return 1;
    }
}
