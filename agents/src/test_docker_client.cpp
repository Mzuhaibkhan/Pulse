#include "docker_client.h"
#include <iostream>

int main() {
    try {
        DockerClient client("/var/run/docker.sock");
        std::cout << "DockerClient initialized successfully\n";

        // List containers (exclude pulse infrastructure)
        auto containers = client.list_containers(
            {"pulse-agent", "pulse-redis"},  // exclude by name
            "com.pulse.role",                // exclude label key
            "infrastructure"                 // exclude label value
        );

        std::cout << "Found " << containers.size() << " monitored containers:\n";
        for (const auto& c : containers) {
            std::cout << "  - " << c.name << " (" << c.short_id << ") "
                      << "[" << c.image << "]\n";

            // Fetch stats for this container
            try {
                std::string stats = client.get_container_stats(c.id);
                std::cout << "    Stats JSON size: " << stats.size() << " bytes\n";
            } catch (const DockerApiError& e) {
                std::cout << "    Stats error: " << e.what() << "\n";
            }
        }

        std::cout << "Circuit state: "
                  << (client.get_circuit_state() == CircuitState::CLOSED ? "CLOSED" : "OTHER")
                  << "\n";

        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
}
