#pragma once

#include <string>
#include <vector>
#include <sstream>
#include <cstdlib>    // getenv
#include <algorithm>  // std::transform

// ═══════════════════════════════════════════════════════════════════
// AgentConfig — All configuration parameters for the telemetry agent
// ═══════════════════════════════════════════════════════════════════

struct AgentConfig {
    // ── Required ──
    std::string pipeline_id;                        ///< e.g., "prod-payments"

    // ── Docker ──
    std::string docker_socket = "/var/run/docker.sock";
    std::string docker_host;                        ///< tcp://host:port or unix:///path;
                                                    ///< overrides docker_socket when set
                                                    ///< (Phase 4: socket proxy)

    // ── Redis ──
    std::string redis_host = "localhost";
    int redis_port = 6379;
    std::string redis_password;                     ///< AUTH password; empty = no AUTH
    std::string redis_password_file;                ///< e.g. /run/secrets/redis_password
                                                    ///< (overrides redis_password)
    std::string secret_load_error;                  ///< Set by parse_config if the
                                                    ///< password file is unreadable

    // ── Polling ──
    int poll_interval_sec = 3;                      ///< 1-60 seconds

    // ── Container Exclusion ──
    std::vector<std::string> exclude_containers = {"pulse-agent", "redis"};
    std::string exclude_label_key   = "com.pulse.role";
    std::string exclude_label_value = "infrastructure";

    // ── Logging ──
    std::string log_level  = "info";                ///< debug | info | warn | error
    std::string log_format = "json";                ///< json | text

    // ── Agent Metadata ──
    std::string agent_version = PULSE_AGENT_VERSION; ///< Injected by CMake

    /**
     * Validate all configuration values.
     * @return Empty string if valid, descriptive error message if invalid.
     */
    std::string validate() const;

    /**
     * Return a human-readable configuration summary string.
     */
    std::string to_string() const;

    /**
     * Docker endpoint handed to DockerClient: docker_host when set,
     * otherwise the docker_socket path.
     */
    const std::string& docker_endpoint() const {
        return docker_host.empty() ? docker_socket : docker_host;
    }
};

// ═══════════════════════════════════════════════════════════════════
// parse_config — Reads CLI args and environment variables
// ═══════════════════════════════════════════════════════════════════

/**
 * Parse configuration from CLI arguments and environment variables.
 *
 * Precedence (highest to lowest):
 *   1. CLI arguments (--pipeline-id=xxx, --redis-host=yyy, etc.)
 *   2. Environment variables (PIPELINE_ID, REDIS_HOST, etc.)
 *   3. Compiled defaults in AgentConfig
 *
 * Supported CLI arguments:
 *   --pipeline-id=<value>    or  -p <value>
 *   --redis-host=<value>
 *   --redis-port=<value>
 *   --redis-password-file=<path>
 *   --poll-interval=<value>  or  -i <value>
 *   --docker-socket=<value>
 *   --docker-host=<value>    (tcp://host:port or unix:///path; wins over --docker-socket)
 *   --exclude=<csv>
 *   --log-level=<value>
 *   --log-format=<value>
 *   --help                   or  -h      (prints usage and exits)
 *   --version                or  -v      (prints version and exits)
 *
 * Environment variables:
 *   PIPELINE_ID, REDIS_HOST, REDIS_PORT, REDIS_PASSWORD, REDIS_PASSWORD_FILE,
 *   POLL_INTERVAL_SEC, DOCKER_SOCKET, DOCKER_HOST, EXCLUDE_CONTAINERS, LOG_LEVEL,
 *   LOG_FORMAT
 *
 * The Redis password is deliberately NOT accepted as a CLI argument — argv is
 * visible to every process on the host via /proc. Prefer REDIS_PASSWORD_FILE.
 */
AgentConfig parse_config(int argc, char* argv[]);

/**
 * Print usage / help text to stdout.
 */
void print_usage(const char* program_name);

/**
 * Split a comma-separated string into a trimmed vector of strings.
 * Example: "pulse-agent, redis, timescaledb" → ["pulse-agent","redis","timescaledb"]
 */
std::vector<std::string> split_csv(const std::string& csv);
