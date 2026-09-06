// ═══════════════════════════════════════════════════════════════════
// Pulse Telemetry Agent — Main Entry Point
// ═══════════════════════════════════════════════════════════════════
//
// Orchestrates all agent modules into a single 3-second polling loop:
//   1. Parse configuration (CLI + env vars)
//   2. Initialize logger, Docker client, metric parser, Redis publisher
//   3. Validate Docker socket connectivity (fail fast if unavailable)
//   4. Connect to Redis (non-fatal — agent buffers if Redis is down)
//   5. Enter polling loop: discover → scrape → parse → validate → publish
//   6. Handle graceful shutdown on SIGINT/SIGTERM
//
// ═══════════════════════════════════════════════════════════════════

#include <iostream>
#include <fstream>
#include <chrono>
#include <thread>
#include <atomic>
#include <csignal>
#include <cstring>
#include <algorithm>
#include <cmath>

#include "config.h"
#include "logger.h"
#include "docker_client.h"
#include "metric_parser.h"
#include "redis_publisher.h"

// ── Global shutdown flag ──
// Signal handler only writes this — polling loop only reads it.
static std::atomic<bool> g_running{true};

// ── Health file path ──
static const char* HEALTH_FILE = "/tmp/pulse-agent-healthy";

// ═══════════════════════════════════════════════════════════════════
// Signal Handler (async-signal-safe — only sets an atomic bool)
// ═══════════════════════════════════════════════════════════════════

static void signal_handler(int signum) {
    g_running.store(false, std::memory_order_relaxed);
    (void)signum;  // Both SIGINT and SIGTERM handled identically
}

static void setup_signal_handlers() {
    struct sigaction sa;
    std::memset(&sa, 0, sizeof(sa));
    sa.sa_handler = signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;  // No SA_RESTART — allows sleep_for to be interrupted
    sigaction(SIGINT,  &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
}

// ═══════════════════════════════════════════════════════════════════
// Health File Helpers
// ═══════════════════════════════════════════════════════════════════

static void touch_health_file() {
    std::ofstream f(HEALTH_FILE);
    f << "healthy\n";
}

static void remove_health_file() {
    std::remove(HEALTH_FILE);
}

// ═══════════════════════════════════════════════════════════════════
// Config → Enum Converters
// ═══════════════════════════════════════════════════════════════════

static LogLevel parse_log_level(const std::string& level) {
    std::string l = level;
    std::transform(l.begin(), l.end(), l.begin(), ::tolower);
    if (l == "debug") return LogLevel::DEBUG;
    if (l == "warn")  return LogLevel::WARN;
    if (l == "error") return LogLevel::ERROR;
    return LogLevel::INFO;
}

static LogFormat parse_log_format(const std::string& format) {
    std::string f = format;
    std::transform(f.begin(), f.end(), f.begin(), ::tolower);
    if (f == "text") return LogFormat::TEXT;
    return LogFormat::JSON;
}

static std::string circuit_state_string(CircuitState state) {
    switch (state) {
        case CircuitState::CLOSED:    return "CLOSED";
        case CircuitState::OPEN:      return "OPEN";
        case CircuitState::HALF_OPEN: return "HALF_OPEN";
        default:                      return "UNKNOWN";
    }
}

// ═══════════════════════════════════════════════════════════════════
// MAIN
// ═══════════════════════════════════════════════════════════════════

int main(int argc, char* argv[]) {

    // ── Step 1: Parse Configuration ──
    AgentConfig config = parse_config(argc, argv);

    std::string err = config.validate();
    if (!err.empty()) {
        std::cerr << "Configuration error: " << err << "\n";
        std::cerr << "Run with --help for usage information.\n";
        return 1;
    }

    // ── Step 2: Initialize Logger ──
    Logger& log = Logger::instance();
    log.configure(
        parse_log_level(config.log_level),
        parse_log_format(config.log_format),
        config.pipeline_id
    );

    log.info("Pulse Telemetry Agent starting", {
        {"version",            config.agent_version},
        {"pipeline_id",        config.pipeline_id},
        {"redis",              config.redis_host + ":" + std::to_string(config.redis_port)},
        {"poll_interval_sec",  config.poll_interval_sec},
        {"docker_socket",      config.docker_socket},
        {"exclude_count",      (int)config.exclude_containers.size()},
        {"log_level",          config.log_level},
        {"log_format",         config.log_format}
    });

    // ── Step 3: Setup Signal Handlers ──
    setup_signal_handlers();

    // ── Step 4: Initialize Modules ──
    DockerClient    docker_client(config.docker_socket);
    MetricParser    parser;
    RedisPublisher  redis(
        config.redis_host,
        config.redis_port,
        config.pipeline_id,
        config.agent_version
        // host_hostname auto-resolved in RedisPublisher constructor
    );

    // ── Step 5: Validate Docker Socket (fail fast) ──
    log.info("Validating Docker socket connectivity...");

    auto test_containers = docker_client.list_containers(
        config.exclude_containers,
        config.exclude_label_key,
        config.exclude_label_value
    );

    if (docker_client.get_circuit_state() != CircuitState::CLOSED) {
        log.error("Cannot connect to Docker daemon", {
            {"socket_path", config.docker_socket},
            {"hint",        "Ensure Docker is running and socket is mounted"}
        });
        return 1;
    }

    nlohmann::json container_names = nlohmann::json::array();
    for (const auto& c : test_containers) { container_names.push_back(c.name); }

    log.info("Docker socket validated", {
        {"monitored_containers", (int)test_containers.size()},
        {"containers",           container_names}
    });

    // ── Step 6: Connect to Redis (non-fatal on failure) ──
    log.info("Connecting to Redis...");
    if (redis.connect()) {
        log.info("Redis connected successfully");
    } else {
        log.warn("Redis connection failed — will retry with backoff", {
            {"host", config.redis_host},
            {"port", config.redis_port}
        });
        // Don't exit — agent buffers metrics until Redis recovers
    }

    // ── Step 7: Write Health File ──
    touch_health_file();
    log.info("Health indicator created", {{"path", HEALTH_FILE}});

    // ── Step 8: Track lifetime statistics ──
    auto     startup_time            = std::chrono::steady_clock::now();
    uint64_t total_cycles            = 0;
    uint64_t total_containers_scraped = 0;

    // ════════════════════════════════════════════════════════════════
    // MAIN POLLING LOOP
    // ════════════════════════════════════════════════════════════════

    auto poll_interval = std::chrono::seconds(config.poll_interval_sec);

    log.info("Entering main polling loop", {
        {"interval_sec", config.poll_interval_sec}
    });

    while (g_running.load(std::memory_order_relaxed)) {
        auto cycle_start        = std::chrono::steady_clock::now();
        int  containers_scraped = 0;
        int  containers_skipped = 0;
        int  publish_successes  = 0;
        int  publish_failures   = 0;

        CircuitState circuit = docker_client.get_circuit_state();

        if (circuit != CircuitState::OPEN) {
            // ── Discover monitored containers ──
            auto containers = docker_client.list_containers(
                config.exclude_containers,
                config.exclude_label_key,
                config.exclude_label_value
            );

            // ── Scrape each container ──
            for (const auto& container : containers) {
                if (!g_running.load(std::memory_order_relaxed)) break;

                try {
                    auto t0 = std::chrono::steady_clock::now();

                    std::string raw_stats = docker_client.get_container_stats(container.id);

                    auto t1 = std::chrono::steady_clock::now();
                    int  duration_ms = static_cast<int>(
                        std::chrono::duration_cast<std::chrono::milliseconds>(t1 - t0).count()
                    );

                    ContainerMetrics metrics = parser.parse(
                        raw_stats, container.id, container.name, duration_ms
                    );

                    if (!parser.validate(metrics)) {
                        log.warn("Invalid metrics — skipping container", {
                            {"container",  container.name},
                            {"cpu_pct",    metrics.cpu_usage_pct},
                            {"memory_mb",  metrics.memory_usage_mb}
                        });
                        ++containers_skipped;
                        continue;
                    }

                    bool published = redis.publish(metrics);
                    if (published) ++publish_successes;
                    else           ++publish_failures;

                    ++containers_scraped;

                    log.debug("Scraped container", {
                        {"container",   container.name},
                        {"cpu_pct",     std::round(metrics.cpu_usage_pct    * 100) / 100},
                        {"memory_mb",   std::round(metrics.memory_usage_mb  *  10) /  10},
                        {"memory_pct",  std::round(metrics.memory_usage_pct *  10) /  10},
                        {"collect_ms",  duration_ms},
                        {"published",   published}
                    });

                } catch (const DockerApiError& e) {
                    if (e.http_status_code == 404) {
                        // Container removed mid-poll — normal during deployments
                        log.debug("Container removed during poll", {
                            {"container", container.name},
                            {"id",        container.short_id}
                        });
                    } else {
                        log.error("Failed to scrape container", {
                            {"container",   container.name},
                            {"error",       e.what()},
                            {"http_status", e.http_status_code}
                        });
                    }
                    ++containers_skipped;

                } catch (const std::exception& e) {
                    log.error("Unexpected error scraping container", {
                        {"container", container.name},
                        {"error",     e.what()}
                    });
                    ++containers_skipped;
                }
            }

        } else {
            // Circuit breaker OPEN — Docker daemon unresponsive, skip cycle
            log.warn("Circuit breaker OPEN — skipping poll cycle", {
                {"circuit_state", circuit_state_string(circuit)}
            });
        }

        // ── Refresh health file ──
        touch_health_file();

        // ── Cycle summary (debug level) ──
        auto cycle_end       = std::chrono::steady_clock::now();
        int  cycle_ms        = static_cast<int>(
            std::chrono::duration_cast<std::chrono::milliseconds>(cycle_end - cycle_start).count()
        );

        ++total_cycles;
        total_containers_scraped += containers_scraped;

        log.debug("Poll cycle complete", {
            {"cycle",           (int)total_cycles},
            {"scraped",         containers_scraped},
            {"skipped",         containers_skipped},
            {"published",       publish_successes},
            {"buffered",        publish_failures},
            {"cycle_ms",        cycle_ms},
            {"redis_buffer",    (int)redis.get_buffer_size()},
            {"redis_connected", redis.is_connected()},
            {"circuit",         circuit_state_string(docker_client.get_circuit_state())}
        });

        // ── Smart sleep: subtract collection time to maintain cadence ──
        auto elapsed    = cycle_end - cycle_start;
        auto sleep_time = poll_interval - elapsed;

        if (sleep_time > std::chrono::milliseconds(0)) {
            std::this_thread::sleep_for(sleep_time);
        } else {
            log.warn("Poll cycle exceeded interval", {
                {"cycle_ms",     cycle_ms},
                {"interval_ms",  config.poll_interval_sec * 1000}
            });
        }
    }

    // ════════════════════════════════════════════════════════════════
    // GRACEFUL SHUTDOWN
    // ════════════════════════════════════════════════════════════════

    log.info("Shutdown signal received — initiating graceful shutdown");

    auto shutdown_time = std::chrono::steady_clock::now();
    auto uptime_sec    = std::chrono::duration_cast<std::chrono::seconds>(
        shutdown_time - startup_time
    ).count();

    log.info("Final statistics", {
        {"uptime_seconds",          (int)uptime_sec},
        {"total_cycles",            (int)total_cycles},
        {"total_scraped",           (int)total_containers_scraped},
        {"total_published",         (int)redis.get_published_count()},
        {"total_dropped",           (int)redis.get_dropped_count()},
        {"remaining_buffer",        (int)redis.get_buffer_size()}
    });

    remove_health_file();
    log.info("Health indicator removed");

    // Destructors handle cleanup:
    //   DockerClient  → curl_easy_cleanup()
    //   RedisPublisher → redisFree() + stats log

    log.info("Pulse Telemetry Agent stopped cleanly");
    return 0;
}
