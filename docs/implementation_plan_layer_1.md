# Layer 1 — Telemetry & Ingestion: Implementation Plan (Improved)

> **Scope:** C++ Telemetry Agent, Docker Compose infrastructure, Redis Pub/Sub integration, Configuration Management, Health Reporting, Structured Logging
> **Target Directory:** `c:\Github\Pulse\Pulse\agents\`, `c:\Github\Pulse\Pulse\infrastructure\`
> **Version:** 2.0 — Improved Architecture

---

## Background & Objective

Layer 1 is the **sensory nervous system** of Pulse. It deploys one ultra-lightweight C++ agent per monitored pipeline that:

1. Connects to the Docker daemon via Unix Domain Socket (`/var/run/docker.sock`)
2. **Discovers and filters** running containers — automatically excluding itself and other Pulse infrastructure containers (self-exclusion)
3. Scrapes container resource metrics every **3 seconds** (configurable)
4. Tags each payload with a `pipeline_id` and enriched metadata (agent version, host info)
5. Publishes tagged JSON to Redis Pub/Sub on channel `pulse:telemetry:{pipeline_id}`
6. Exposes a lightweight **health status endpoint** for Docker health checks and orchestrator readiness probes
7. Emits **structured JSON logs** to stderr for centralized log aggregation compatibility

The entire agent must maintain a footprint of **~2 MB RSS / <0.5% CPU** to avoid the **observer effect** — where the monitor itself causes the spikes it measures.

### Improvements Over v1.0

| Area | v1.0 (Original) | v2.0 (Improved) |
|---|---|---|
| **Container Discovery** | Scrapes ALL containers — no filtering | Self-exclusion filter: auto-excludes `pulse-agent`, `redis`, and infra containers via label/name matching |
| **Error Handling** | Basic retry on `CURLE_COULDNT_CONNECT` | Comprehensive error taxonomy: transient vs. fatal errors, circuit breaker pattern on Docker socket, per-container error isolation |
| **Logging** | Simple text format to stderr | Structured JSON logging with correlation IDs, metric summaries, and log levels |
| **Configuration** | CLI args and env vars only | Layered config: defaults → config file → env vars → CLI args (highest precedence) |
| **Health Reporting** | None | Lightweight HTTP health endpoint (`/health`) for Docker `HEALTHCHECK` and orchestrator probes |
| **Redis Resilience** | Exponential backoff reconnect | Backoff + buffered queue (up to 100 payloads) to survive short Redis outages without data loss |
| **Metrics Enrichment** | Basic metrics only | Adds `agent_version`, `host_hostname`, `collection_duration_ms` metadata to every payload |
| **Build System** | Basic CMake | CMake + CTest integration, Valgrind memory check target, `-fsanitize` debug builds |
| **Dockerfile** | Two-stage build | Three-stage build: dependency cache → build → minimal runtime (faster rebuilds) |
| **Graceful Shutdown** | SIGINT/SIGTERM → exit | SIGINT/SIGTERM → drain Redis publish queue → flush logs → exit with status code |
| **Container Name Cleaning** | None | Strips leading `/` from Docker container names for clean display |

---

## User Review Required

> [!IMPORTANT]
> **Development Environment:** This plan assumes a Linux Docker host (or WSL2 on Windows). The C++ agent targets Linux containers and uses `/var/run/docker.sock`. Please confirm if you'll be developing inside WSL2/Linux or if you need Windows-native Docker Desktop support.

> [!IMPORTANT]
> **Redis Instance:** The plan provisions Redis via Docker Compose. If you already have a Redis instance running or prefer a specific Redis version, please specify.

> [!WARNING]
> **C++ Toolchain:** The agent will be built inside a Docker multi-stage build (using `gcc:13` base image), so no local C++ toolchain is required. However, for IDE intellisense/linting on your Windows machine, you may want a local CMake + vcpkg setup. Let me know if you'd like that configured too.

> [!IMPORTANT]
> **Self-Exclusion Strategy:** The improved architecture auto-excludes containers matching Pulse infrastructure names (e.g., `pulse-agent`, `redis`, `timescaledb`). Confirm if you'd prefer label-based exclusion (`com.pulse.exclude=true`) or name-prefix matching, or both.

---

## Open Questions

> [!IMPORTANT]
> **Q1:** The architecture specifies a 3-second polling interval. Should this be hardcoded or configurable via environment variable / CLI flag at startup? *(Recommendation: configurable via `POLL_INTERVAL_SEC` env var with 3s default)*

> [!IMPORTANT]
> **Q2:** Should the agent discover containers automatically (scrape ALL running containers on the host minus exclusions), or should it accept a whitelist of container names/IDs via configuration? *(Recommendation: auto-discover with exclusion list)*

> [!IMPORTANT]
> **Q3:** For the initial development, should we deploy multiple test containers (e.g., Nginx + Redis + a stress container) to generate realistic telemetry data, or will you provide your own test workloads? *(Recommendation: included test workloads)*

> [!IMPORTANT]
> **Q4:** The architecture shows `pipeline_id` passed to the agent at startup (`--pipeline-id=staging-checkout`). Should this also support reading from an environment variable (for Docker Compose ease)? *(Recommendation: yes, both CLI and env var, CLI takes precedence)*

> [!IMPORTANT]
> **Q5 (NEW):** Should the health endpoint be a full HTTP server (adds ~1 MB overhead) or a simpler file-based health indicator (`/tmp/pulse-agent-healthy`) that Docker HEALTHCHECK reads via `test -f`? *(Recommendation: file-based for minimal overhead)*

> [!IMPORTANT]
> **Q6 (NEW):** Should the Redis publish buffer (for surviving short outages) be bounded at 100 messages (dropping oldest on overflow) or unbounded (risking memory growth during prolonged outages)? *(Recommendation: bounded at 100 with oldest-drop)*

---

## Architectural Improvements — Detailed Design

### 1. Self-Exclusion Filter

The agent must **never monitor itself** or other Pulse infrastructure containers. This prevents recursive metric collection where the agent's own resource usage pollutes the telemetry pipeline.

**Exclusion strategies (applied in order):**

```
┌─────────────────────────────────────────────────────────────────────┐
│  Container Discovery Flow:                                          │
│                                                                     │
│  1. GET /containers/json?filters={"status":["running"]}            │
│  2. For each container:                                             │
│     a. Check label: com.pulse.role == "infrastructure" → SKIP      │
│     b. Check name prefix: starts with "pulse-" → SKIP              │
│     c. Check configurable exclude list (env var) → SKIP            │
│     d. Otherwise → MONITOR                                         │
│  3. Log skipped containers at DEBUG level                           │
│  4. Log monitored containers at INFO level                          │
└─────────────────────────────────────────────────────────────────────┘
```

**Exclusion configuration via environment variable:**
```
EXCLUDE_CONTAINERS=pulse-agent,redis,timescaledb,pulse-backend
```

### 2. Circuit Breaker Pattern — Docker Socket

If the Docker daemon becomes unresponsive, the agent must not spin-loop burning CPU:

```
┌─────────────────────────────────────────────────────────────────────┐
│  Circuit Breaker States:                                            │
│                                                                     │
│  CLOSED (normal) ─── 3 consecutive failures ───→ OPEN (tripped)    │
│       ↑                                              │              │
│       │                                              │              │
│       └──── success ←── HALF-OPEN (probing) ←── 30s timer ──┘      │
│                                                                     │
│  CLOSED:    Normal operation, poll every POLL_INTERVAL_SEC          │
│  OPEN:      Stop polling, wait 30 seconds, then transition          │
│  HALF-OPEN: Try one poll — if success → CLOSED, if fail → OPEN     │
└─────────────────────────────────────────────────────────────────────┘
```

### 3. Redis Publish Buffer

When Redis is temporarily unavailable, metrics are buffered in a bounded ring buffer:

```
┌─────────────────────────────────────────────────────────────────────┐
│  Redis Publish Strategy:                                            │
│                                                                     │
│  1. Serialize metric payload to JSON                                │
│  2. Attempt PUBLISH to Redis                                        │
│  3. If success → done                                               │
│  4. If failure:                                                     │
│     a. Push payload into ring buffer (capacity: 100)                │
│     b. If buffer full → drop oldest payload, log warning            │
│     c. On next successful Redis connection:                         │
│        → Drain buffer: PUBLISH all buffered payloads in order       │
│        → Clear buffer                                               │
│  5. Metric: track buffer_size as internal agent metric              │
└─────────────────────────────────────────────────────────────────────┘
```

### 4. Structured JSON Logging

All agent logs are emitted as JSON to stderr for compatibility with centralized logging (ELK, Loki, CloudWatch):

```json
{
  "timestamp": "2026-08-15T01:15:03.412Z",
  "level": "INFO",
  "component": "pulse-agent",
  "pipeline_id": "prod-payments",
  "message": "Scraped 3 containers in 12ms",
  "context": {
    "containers_scraped": 3,
    "containers_excluded": 2,
    "collection_duration_ms": 12,
    "redis_buffer_size": 0,
    "circuit_breaker_state": "CLOSED"
  }
}
```

### 5. Enriched Metric Payload Schema (v2)

```json
{
  "pipeline_id": "prod-payments",
  "container_id": "a1b2c3d4e5f6",
  "container_name": "payments-web-3",
  "timestamp": "2026-08-15T01:15:03.412Z",
  "agent_version": "1.0.0",
  "host_hostname": "worker-node-01",
  "collection_duration_ms": 4,
  "metrics": {
    "cpu_usage_pct": 72.4,
    "memory_usage_mb": 512.8,
    "memory_limit_mb": 1024.0,
    "memory_usage_pct": 50.08,
    "disk_read_bytes": 1048576,
    "disk_write_bytes": 524288,
    "network_rx_bytes": 2097152,
    "network_tx_bytes": 1048576,
    "tcp_connections": 142,
    "packet_drops": 0,
    "pids_current": 24
  }
}
```

**New fields vs v1.0:**

| Field | Type | Purpose |
|---|---|---|
| `agent_version` | `string` | Tracks which agent version produced the data — critical for debugging after upgrades |
| `host_hostname` | `string` | Identifies which physical/virtual host the agent runs on — needed for multi-host fleet |
| `collection_duration_ms` | `int` | Time taken to scrape this container's stats — monitors agent's own performance |
| `memory_usage_pct` | `float` | Pre-computed `(usage / limit) * 100` — saves downstream calculation in feature pipeline |
| `pids_current` | `int` | Number of running processes inside the container — useful for fork bomb detection |

---

## Proposed Changes

This plan is broken into **5 phases**, each producing a testable deliverable.

---

### Phase 1: Docker Compose Foundation

Set up the base infrastructure that all subsequent phases depend on.

---

#### [NEW] [docker-compose.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.yml)

The master orchestration file defining all Layer 1 services:

| Service | Image | Purpose |
|---|---|---|
| `redis` | `redis:7-alpine` | Message broker — Pub/Sub channels for telemetry fan-in |
| `test-web` | `nginx:alpine` | Simulated workload container for telemetry scraping |
| `test-api` | `python:3.11-slim` | Simulated API container (runs a simple stress-able Flask app) |
| `stress` | `progrium/stress` | On-demand CPU/memory stress injection for testing |
| `pulse-agent` | `pulse-agent:latest` (built locally) | The C++ telemetry agent |

**Key configuration:**
- Shared Docker socket volume mount: `/var/run/docker.sock:/var/run/docker.sock:ro`
- Custom bridge network `pulse-net` for inter-service communication
- Environment variables for `PIPELINE_ID`, `REDIS_HOST`, `REDIS_PORT`, `POLL_INTERVAL_SEC`
- Health checks on Redis (`redis-cli ping`) and test containers
- Labels for self-exclusion: `com.pulse.role: infrastructure` on pulse-agent and redis
- Resource limits: `mem_limit: 32m` on pulse-agent to enforce lightweight footprint

```yaml
# High-level structure (simplified)
version: "3.8"
services:
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
    labels:
      com.pulse.role: infrastructure
    networks: [pulse-net]

  test-web:
    image: nginx:alpine
    networks: [pulse-net]

  test-api:
    build: ./test-workloads/api
    networks: [pulse-net]

  pulse-agent:
    build: ../agents
    environment:
      - PIPELINE_ID=dev-local
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      - POLL_INTERVAL_SEC=3
      - EXCLUDE_CONTAINERS=pulse-agent,redis
      - LOG_LEVEL=info
      - LOG_FORMAT=json
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    depends_on:
      redis: { condition: service_healthy }
    labels:
      com.pulse.role: infrastructure
    deploy:
      resources:
        limits:
          memory: 32M
          cpus: "0.25"
    healthcheck:
      test: ["CMD", "test", "-f", "/tmp/pulse-agent-healthy"]
      interval: 10s
      timeout: 5s
      retries: 3
    networks: [pulse-net]

networks:
  pulse-net:
    driver: bridge
```

---

#### [NEW] [docker-compose.dev.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.dev.yml)

Development overrides:
- Expose Redis port `6379` for local debugging with `redis-cli`
- Mount agent source code for hot-rebuild during development
- Enable verbose logging (`LOG_LEVEL=debug`)
- Add `redis-commander` UI for visual inspection of Pub/Sub messages
- Disable resource limits on pulse-agent for profiling/debugging

---

#### [NEW] [redis.conf](file:///c:/Github/Pulse/Pulse/infrastructure/config/redis.conf)

Minimal Redis configuration:
- Disable persistence (AOF/RDB) — telemetry is ephemeral, not stored
- Set `maxmemory 128mb` with `allkeys-lru` eviction policy
- Tune `tcp-keepalive 60` for connection health
- Set `notify-keyspace-events ""` (disabled — not needed for Pub/Sub)

---

### Phase 2: C++ Agent — Docker Client Module

The core module that communicates with the Docker daemon.

---

#### [NEW] [docker_client.h](file:///c:/Github/Pulse/Pulse/agents/include/docker_client.h)

Header declaring the `DockerClient` class:

```cpp
#pragma once

#include <string>
#include <vector>
#include <functional>
#include <curl/curl.h>

struct ContainerInfo {
    std::string id;
    std::string name;
    std::string image;
    std::map<std::string, std::string> labels;  // NEW: for label-based filtering
};

// Circuit breaker states for Docker socket resilience
enum class CircuitState { CLOSED, OPEN, HALF_OPEN };

class DockerClient {
public:
    explicit DockerClient(const std::string& socket_path = "/var/run/docker.sock");
    ~DockerClient();

    // Prevent copy (owns CURL handle)
    DockerClient(const DockerClient&) = delete;
    DockerClient& operator=(const DockerClient&) = delete;

    // Returns filtered list of running containers (excludes Pulse infra)
    std::vector<ContainerInfo> list_containers(
        const std::vector<std::string>& exclude_names = {},
        const std::string& exclude_label_key = "com.pulse.role",
        const std::string& exclude_label_value = "infrastructure"
    );

    // Returns raw JSON stats for a specific container
    std::string get_container_stats(const std::string& container_id);

    // Circuit breaker state accessor
    CircuitState get_circuit_state() const;

private:
    std::string socket_path_;
    CURL* curl_handle_;

    // Circuit breaker state
    CircuitState circuit_state_;
    int consecutive_failures_;
    std::chrono::steady_clock::time_point circuit_open_time_;
    static constexpr int CIRCUIT_FAILURE_THRESHOLD = 3;
    static constexpr int CIRCUIT_RECOVERY_SECONDS = 30;

    // Performs HTTP GET over Unix Domain Socket
    std::string http_get(const std::string& endpoint);

    // Circuit breaker logic
    bool should_attempt_request();
    void record_success();
    void record_failure();

    // Container name cleaning (strips leading '/')
    std::string clean_container_name(const std::string& raw_name);

    // libcurl write callback
    static size_t write_callback(char* ptr, size_t size, size_t nmemb, std::string* data);
};
```

**Key design decisions:**
- Uses a **single persistent `CURL*` handle** with `CURLOPT_UNIX_SOCKET_PATH` — avoids reconnect overhead on every 3-second poll
- `stream=false` query parameter on `/containers/{id}/stats` — returns a single JSON snapshot instead of an infinite stream
- **Copy-prohibited**: each agent instance owns its own `curl_handle_` — delete copy constructor and assignment operator
- **Circuit breaker**: prevents CPU spin-loop when Docker daemon is unresponsive
- **Label-aware filtering**: supports `com.pulse.role=infrastructure` exclusion label
- **Container name cleaning**: Docker API prepends `/` to container names — this is stripped for clean display

---

#### [NEW] [docker_client.cpp](file:///c:/Github/Pulse/Pulse/agents/src/docker_client.cpp)

Implementation details:

1. **Constructor:** Initializes `curl_easy_init()`, sets `CURLOPT_UNIX_SOCKET_PATH` to `/var/run/docker.sock`, sets circuit breaker to `CLOSED`
2. **`list_containers(exclude_names, exclude_label_key, exclude_label_value)`:**
   - Checks circuit breaker — returns empty vector if `OPEN`
   - `GET http://localhost/containers/json?filters={"status":["running"]}`
   - Parses JSON array, extracts `Id`, `Names[0]`, `Image`, `Labels`
   - **Filters out** containers matching:
     - Name in `exclude_names` list (case-insensitive substring match)
     - Label `exclude_label_key` == `exclude_label_value`
   - Cleans container names (strips leading `/`)
   - Returns `std::vector<ContainerInfo>`
   - Records success/failure for circuit breaker
3. **`get_container_stats(container_id)`:**
   - Checks circuit breaker
   - `GET http://localhost/containers/{id}/stats?stream=false`
   - Returns the raw JSON string (parsing delegated to `MetricParser`)
4. **`http_get(endpoint)`:**
   - Configures `CURLOPT_URL`, `CURLOPT_WRITEFUNCTION`, `CURLOPT_WRITEDATA`
   - Performs `curl_easy_perform()`
   - Checks HTTP response code — throws on non-200
   - Returns response body string
5. **Circuit breaker methods:**
   - `should_attempt_request()`: Returns `true` if CLOSED, or if OPEN and 30s have elapsed (transitions to HALF_OPEN)
   - `record_success()`: Resets to CLOSED, clears failure counter
   - `record_failure()`: Increments counter, transitions to OPEN if threshold reached
6. **Error handling:**
   - `CURLE_COULDNT_CONNECT` → record_failure() + circuit breaker
   - HTTP 404 → container removed mid-poll, log and skip (do NOT record as failure)
   - HTTP 500 → Docker daemon internal error, record_failure()
   - Timeout: `CURLOPT_TIMEOUT` = 5 seconds per request

---

### Phase 3: C++ Agent — Metric Parser Module

Extracts and normalizes the raw Docker stats JSON into a clean metric payload.

---

#### [NEW] [metric_parser.h](file:///c:/Github/Pulse/Pulse/agents/include/metric_parser.h)

```cpp
#pragma once

#include <string>
#include <cstdint>
#include <utility>
#include <nlohmann/json.hpp>

struct ContainerMetrics {
    std::string container_id;
    std::string container_name;
    std::string timestamp;          // ISO 8601 with millisecond precision
    double cpu_usage_pct;           // 0.0 - 100.0+ (can exceed 100% on multi-core)
    double memory_usage_mb;
    double memory_limit_mb;
    double memory_usage_pct;        // NEW: pre-computed (usage/limit)*100
    uint64_t disk_read_bytes;
    uint64_t disk_write_bytes;
    uint64_t network_rx_bytes;
    uint64_t network_tx_bytes;
    int tcp_connections;
    int packet_drops;
    int pids_current;               // NEW: running process count
    int collection_duration_ms;     // NEW: time taken to collect this sample
};

class MetricParser {
public:
    // Parse raw Docker stats JSON into structured metrics
    ContainerMetrics parse(const std::string& raw_json,
                           const std::string& container_id,
                           const std::string& container_name,
                           int collection_duration_ms = 0);

    // Validate that parsed metrics are within sane ranges
    bool validate(const ContainerMetrics& metrics) const;

private:
    // CPU % calculation requires delta between two reads
    // Docker stats API returns cumulative counters
    double calculate_cpu_percent(const nlohmann::json& stats);

    // Network aggregation across all interfaces
    std::pair<uint64_t, uint64_t> aggregate_network_bytes(const nlohmann::json& networks);

    // Network drop aggregation across all interfaces
    int aggregate_packet_drops(const nlohmann::json& networks);

    // Disk I/O extraction from blkio_stats
    std::pair<uint64_t, uint64_t> extract_disk_io(const nlohmann::json& blkio_stats);

    // ISO 8601 timestamp generation with millisecond precision
    std::string generate_timestamp();
};
```

---

#### [NEW] [metric_parser.cpp](file:///c:/Github/Pulse/Pulse/agents/src/metric_parser.cpp)

**CPU usage calculation** (the most complex part):

The Docker stats API returns **cumulative nanosecond counters**, not percentages. The formula is:

```
cpu_delta    = cpu_stats.cpu_usage.total_usage - precpu_stats.cpu_usage.total_usage
system_delta = cpu_stats.system_cpu_usage - precpu_stats.system_cpu_usage
num_cpus     = cpu_stats.online_cpus

cpu_percent  = (cpu_delta / system_delta) * num_cpus * 100.0
```

**Edge cases handled:**
- `system_delta == 0` → return `0.0` (avoids division by zero)
- `cpu_delta < 0` → return `0.0` (counter wraparound — extremely rare but possible)
- `online_cpus` missing → fall back to `cpu_stats.cpu_usage.percpu_usage.size()`

**Memory extraction:**
```
memory_usage_mb  = memory_stats.usage / (1024 * 1024)
memory_limit_mb  = memory_stats.limit / (1024 * 1024)
memory_usage_pct = (memory_stats.usage / memory_stats.limit) * 100.0
```

**Edge case:** `memory_stats.limit` == `0` or absurdly large (no limit set) → cap at host memory, set `memory_usage_pct = 0.0`

**Network aggregation:**
- The Docker API returns network stats **per interface** (e.g., `eth0`, `eth1`)
- The parser sums `rx_bytes` and `tx_bytes` across all interfaces
- Separately sums `rx_dropped` + `tx_dropped` for `packet_drops`
- Handles missing `networks` key gracefully (returns 0 for all network metrics)

**Disk I/O:**
- Reads `blkio_stats.io_service_bytes_recursive`
- Filters for `op == "read"` and `op == "write"` (case-insensitive)
- Sums the `value` fields
- Handles empty/null `io_service_bytes_recursive` (returns 0)

**PIDs:**
- Extracts `pids_stats.current`
- Returns `0` if field missing

**Timestamp:**
- Generated client-side using `std::chrono::system_clock::now()`
- Formatted to ISO 8601 with millisecond precision: `2026-08-15T01:15:03.412Z`

**Validation (`validate()`):**
- `cpu_usage_pct` must be `>= 0.0` and `<= 10000.0` (allows multi-core >100% but caps insane values)
- `memory_usage_mb` must be `>= 0.0`
- `memory_limit_mb` must be `> 0.0`
- `network_rx_bytes` and `network_tx_bytes` must be `>= 0`
- Returns `false` for any violation (caller decides whether to publish or skip)

---

### Phase 4: C++ Agent — Redis Publisher Module

Publishes the parsed, tagged metric payloads to Redis Pub/Sub with buffering resilience.

---

#### [NEW] [redis_publisher.h](file:///c:/Github/Pulse/Pulse/agents/include/redis_publisher.h)

```cpp
#pragma once

#include <string>
#include <deque>
#include <mutex>
#include <hiredis/hiredis.h>
#include "metric_parser.h"

class RedisPublisher {
public:
    RedisPublisher(const std::string& host, int port, const std::string& pipeline_id,
                   const std::string& agent_version = "1.0.0",
                   const std::string& host_hostname = "");
    ~RedisPublisher();

    // Prevent copy (owns redisContext)
    RedisPublisher(const RedisPublisher&) = delete;
    RedisPublisher& operator=(const RedisPublisher&) = delete;

    // Connect (or reconnect) to Redis
    bool connect();

    // Publish a metric payload to channel pulse:telemetry:{pipeline_id}
    // If Redis is down, buffers the payload for later delivery
    bool publish(const ContainerMetrics& metrics);

    // Check connection health
    bool is_connected() const;

    // Get current buffer size (for health monitoring)
    size_t get_buffer_size() const;

    // Get total published count (for health reporting)
    uint64_t get_published_count() const;

    // Get total dropped count (buffer overflow)
    uint64_t get_dropped_count() const;

private:
    std::string host_;
    int port_;
    std::string pipeline_id_;
    std::string agent_version_;
    std::string host_hostname_;
    std::string channel_;           // "pulse:telemetry:{pipeline_id}"
    redisContext* context_;         // hiredis connection

    // Publish buffer for Redis outage resilience
    static constexpr size_t MAX_BUFFER_SIZE = 100;
    std::deque<std::string> publish_buffer_;

    // Stats
    uint64_t published_count_;
    uint64_t dropped_count_;

    // Backoff state
    int backoff_ms_;
    static constexpr int INITIAL_BACKOFF_MS = 100;
    static constexpr int MAX_BACKOFF_MS = 5000;

    // Serialize ContainerMetrics to JSON string with pipeline_id tag and enrichment
    std::string serialize(const ContainerMetrics& metrics);

    // Auto-reconnect on connection loss
    bool ensure_connected();

    // Drain the buffer on successful reconnect
    void drain_buffer();

    // Attempt to publish a single JSON string
    bool publish_raw(const std::string& json_payload);
};
```

---

#### [NEW] [redis_publisher.cpp](file:///c:/Github/Pulse/Pulse/agents/src/redis_publisher.cpp)

**Implementation details:**

1. **Constructor:** Stores config, sets `channel_ = "pulse:telemetry:" + pipeline_id`, resolves hostname via `gethostname()` if not provided
2. **`connect()`:**
   - Uses `redisConnectWithTimeout(host, port, {1, 500000})` (1.5 sec timeout)
   - Validates `context_->err == 0`
   - Logs connection status (structured JSON)
   - Resets backoff on success
3. **`serialize(metrics)`:**
   - Uses `nlohmann::json` to construct the enriched v2 payload schema:
   ```json
   {
     "pipeline_id": "prod-payments",
     "container_id": "a1b2c3d4e5f6",
     "container_name": "payments-web-3",
     "timestamp": "2026-08-15T01:15:03.412Z",
     "agent_version": "1.0.0",
     "host_hostname": "worker-node-01",
     "collection_duration_ms": 4,
     "metrics": {
       "cpu_usage_pct": 72.4,
       "memory_usage_mb": 512.8,
       "memory_limit_mb": 1024.0,
       "memory_usage_pct": 50.08,
       "disk_read_bytes": 1048576,
       "disk_write_bytes": 524288,
       "network_rx_bytes": 2097152,
       "network_tx_bytes": 1048576,
       "tcp_connections": 142,
       "packet_drops": 0,
       "pids_current": 24
     }
   }
   ```
4. **`publish(metrics)`:**
   - Calls `serialize(metrics)` to get JSON string
   - Calls `ensure_connected()`
   - If connected: attempts `publish_raw(json)` → if success, calls `drain_buffer()`
   - If not connected or publish fails: pushes json into `publish_buffer_`
   - If buffer size exceeds `MAX_BUFFER_SIZE`: pop front (oldest), increment `dropped_count_`, log warning
5. **`drain_buffer()`:**
   - While buffer is non-empty and connected:
     - Pop front, attempt `publish_raw()`
     - If publish fails: push back to front, break (will retry next cycle)
   - Log: "Drained N buffered payloads"
6. **`publish_raw(json_payload)`:**
   - Executes `redisCommand(context_, "PUBLISH %s %b", channel_.c_str(), json.data(), json.size())`
   - Uses `%b` format for binary-safe publish (handles any JSON content)
   - Increments `published_count_` on success
   - Returns `true` on success, `false` on failure
7. **`ensure_connected()`:**
   - If `context_ == nullptr` or `context_->err != 0`, attempts `connect()`
   - Implements exponential backoff (100ms → 200ms → 400ms → max 5s) on repeated failures
   - Never blocks the polling loop indefinitely — metrics are buffered if Redis is down
8. **Destructor:**
   - Logs final stats: published count, dropped count, buffer size at shutdown
   - Frees `redisContext` via `redisFree(context_)`

---

### Phase 5: C++ Agent — Main Entry Point, Polling Loop & Health Reporting

The orchestrator that ties all modules together.

---

#### [NEW] [main.cpp](file:///c:/Github/Pulse/Pulse/agents/src/main.cpp)

**Program flow:**

```
┌──────────────────────────────────────────────────────────────────────┐
│  1. Parse CLI args / env vars (layered precedence)                   │
│     → PIPELINE_ID (required — exits with clear error if missing)     │
│     → REDIS_HOST (default: "localhost")                              │
│     → REDIS_PORT (default: 6379)                                     │
│     → POLL_INTERVAL_SEC (default: 3)                                 │
│     → DOCKER_SOCKET (default: "/var/run/docker.sock")                │
│     → EXCLUDE_CONTAINERS (default: "pulse-agent,redis")              │
│     → LOG_LEVEL (default: "info")                                    │
│     → LOG_FORMAT (default: "json" | "text")                          │
│                                                                      │
│  2. Initialize structured logger                                     │
│     → Configure log level, format, pipeline_id context               │
│                                                                      │
│  3. Initialize modules                                               │
│     → DockerClient(socket_path)                                      │
│     → MetricParser()                                                 │
│     → RedisPublisher(host, port, pipeline_id, agent_version, hostname)│
│                                                                      │
│  4. Validate Docker socket accessibility                             │
│     → Attempt list_containers() — exit with clear error if fails     │
│                                                                      │
│  5. Connect to Redis (retry with backoff on failure — non-blocking)  │
│                                                                      │
│  6. Write health indicator file (/tmp/pulse-agent-healthy)           │
│                                                                      │
│  7. Log startup summary:                                             │
│     → Pipeline ID, socket path, Redis target, poll interval          │
│     → Containers discovered, containers excluded                     │
│     → Agent version, hostname                                        │
│                                                                      │
│  8. Enter main polling loop:                                         │
│     ┌─────────────────────────────────────────────────────────────┐   │
│     │  while (running) {                                          │   │
│     │    auto start = steady_clock::now();                        │   │
│     │                                                             │   │
│     │    if (docker.get_circuit_state() != OPEN) {                │   │
│     │      containers = docker.list_containers(exclude_list)      │   │
│     │      for (auto& c : containers) {                           │   │
│     │        auto t0 = steady_clock::now();                       │   │
│     │        raw_json = docker.get_container_stats(c.id)          │   │
│     │        auto duration = duration_cast<ms>(now() - t0)        │   │
│     │        metrics  = parser.parse(raw_json, c.id, c.name, dur)│   │
│     │        if (parser.validate(metrics)) {                      │   │
│     │          redis.publish(metrics)                             │   │
│     │        } else {                                             │   │
│     │          log_warning("Invalid metrics for " + c.name)      │   │
│     │        }                                                    │   │
│     │      }                                                      │   │
│     │    } else {                                                 │   │
│     │      log_warning("Circuit breaker OPEN — skipping poll")   │   │
│     │    }                                                        │   │
│     │                                                             │   │
│     │    // Update health file timestamp                          │   │
│     │    touch_health_file();                                     │   │
│     │                                                             │   │
│     │    // Log cycle summary (DEBUG level)                       │   │
│     │    log_cycle_summary(containers.size(), elapsed, redis)     │   │
│     │                                                             │   │
│     │    // Sleep for remainder of poll interval                  │   │
│     │    auto elapsed = steady_clock::now() - start;              │   │
│     │    auto sleep_time = poll_interval - elapsed;               │   │
│     │    if (sleep_time > 0) sleep_for(sleep_time);               │   │
│     │  }                                                          │   │
│     └─────────────────────────────────────────────────────────────┘   │
│                                                                      │
│  9. Graceful shutdown (SIGINT/SIGTERM):                              │
│     → Set atomic running = false                                     │
│     → Log shutdown initiation                                        │
│     → Drain Redis publish buffer (best effort, 2s timeout)           │
│     → Log final stats: total published, total dropped, uptime        │
│     → Remove health indicator file                                   │
│     → Free CURL handle                                               │
│     → Disconnect Redis                                               │
│     → Exit 0                                                         │
└──────────────────────────────────────────────────────────────────────┘
```

**Configuration handling:**
- CLI args take precedence over environment variables
- CLI parsing uses a lightweight approach (manual `argc`/`argv` parsing — no Boost dependency)
- Required: `--pipeline-id` or `PIPELINE_ID` env var (exits with descriptive error if missing)
- Validation: `POLL_INTERVAL_SEC` must be >= 1 and <= 60, `REDIS_PORT` must be 1-65535

**Structured logging:**
- JSON-formatted log output to `stderr` (stdout reserved for future pipe usage)
- Every log line includes: `timestamp`, `level`, `component`, `pipeline_id`, `message`, `context`
- Log levels: `DEBUG`, `INFO`, `WARN`, `ERROR`
- Configurable via `LOG_LEVEL` env var
- Optional `LOG_FORMAT=text` for human-readable output during development

**Health indicator:**
- Creates `/tmp/pulse-agent-healthy` on startup
- Updates file `mtime` every poll cycle (via `touch()`)
- Docker HEALTHCHECK uses `test -f /tmp/pulse-agent-healthy`
- Removes file on graceful shutdown

**Graceful shutdown:**
- Registers `SIGINT` and `SIGTERM` handlers via `sigaction()` (not `signal()` — more portable)
- Sets `std::atomic<bool> running = false`
- Main loop exits cleanly, drain buffer with 2s timeout
- Destructors handle resource cleanup
- Logs final statistics before exit

**Smart sleep:**
- Subtracts the time spent collecting/publishing from the poll interval
- If collection took 800ms and interval is 3000ms, sleeps only 2200ms
- Ensures consistent 3-second cadence regardless of collection duration

---

#### [NEW] [logger.h](file:///c:/Github/Pulse/Pulse/agents/include/logger.h) / [logger.cpp](file:///c:/Github/Pulse/Pulse/agents/src/logger.cpp)

Structured logging utility:

```cpp
#pragma once

#include <string>
#include <nlohmann/json.hpp>

enum class LogLevel { DEBUG, INFO, WARN, ERROR };
enum class LogFormat { JSON, TEXT };

class Logger {
public:
    static Logger& instance();

    void configure(LogLevel level, LogFormat format, const std::string& pipeline_id);
    void log(LogLevel level, const std::string& message,
             const nlohmann::json& context = {});

    void debug(const std::string& msg, const nlohmann::json& ctx = {});
    void info(const std::string& msg, const nlohmann::json& ctx = {});
    void warn(const std::string& msg, const nlohmann::json& ctx = {});
    void error(const std::string& msg, const nlohmann::json& ctx = {});

private:
    Logger() = default;
    LogLevel level_ = LogLevel::INFO;
    LogFormat format_ = LogFormat::JSON;
    std::string pipeline_id_;
    std::string level_to_string(LogLevel level) const;
    std::string generate_timestamp() const;
};
```

---

#### [NEW] [config.h](file:///c:/Github/Pulse/Pulse/agents/include/config.h) / [config.cpp](file:///c:/Github/Pulse/Pulse/agents/src/config.cpp)

Configuration management with layered precedence:

```cpp
#pragma once

#include <string>
#include <vector>

struct AgentConfig {
    // Required
    std::string pipeline_id;

    // Docker
    std::string docker_socket = "/var/run/docker.sock";

    // Redis
    std::string redis_host = "localhost";
    int redis_port = 6379;

    // Polling
    int poll_interval_sec = 3;

    // Exclusion
    std::vector<std::string> exclude_containers = {"pulse-agent", "redis"};
    std::string exclude_label_key = "com.pulse.role";
    std::string exclude_label_value = "infrastructure";

    // Logging
    std::string log_level = "info";
    std::string log_format = "json";

    // Agent metadata
    std::string agent_version = "1.0.0";

    // Validate configuration — returns error message or empty string on success
    std::string validate() const;
};

// Parse config from CLI args (highest precedence) and env vars (lower precedence)
AgentConfig parse_config(int argc, char* argv[]);
```

---

#### [NEW] [CMakeLists.txt](file:///c:/Github/Pulse/Pulse/agents/CMakeLists.txt)

```cmake
cmake_minimum_required(VERSION 3.16)
project(pulse-agent VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)  # For IDE intellisense

# Pass version to source code
add_compile_definitions(PULSE_AGENT_VERSION="${PROJECT_VERSION}")

# Find dependencies
find_package(CURL REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(HIREDIS REQUIRED hiredis)

# nlohmann/json — header-only, fetched via FetchContent
include(FetchContent)
FetchContent_Declare(json
    GIT_REPOSITORY https://github.com/nlohmann/json.git
    GIT_TAG v3.11.3
)
FetchContent_MakeAvailable(json)

# Agent executable
add_executable(pulse-agent
    src/main.cpp
    src/docker_client.cpp
    src/metric_parser.cpp
    src/redis_publisher.cpp
    src/logger.cpp
    src/config.cpp
)

target_include_directories(pulse-agent PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CURL_INCLUDE_DIRS}
    ${HIREDIS_INCLUDE_DIRS}
)

target_link_libraries(pulse-agent PRIVATE
    ${CURL_LIBRARIES}
    ${HIREDIS_LIBRARIES}
    nlohmann_json::nlohmann_json
)

# ── Debug build with sanitizers ──
if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    target_compile_options(pulse-agent PRIVATE -fsanitize=address,undefined -g)
    target_link_options(pulse-agent PRIVATE -fsanitize=address,undefined)
endif()

# ── CTest integration ──
enable_testing()
add_test(NAME agent_runs COMMAND pulse-agent --help)

# ── Valgrind memory check target ──
find_program(VALGRIND valgrind)
if(VALGRIND)
    add_custom_target(memcheck
        COMMAND ${VALGRIND} --leak-check=full --error-exitcode=1
            $<TARGET_FILE:pulse-agent> --help
        DEPENDS pulse-agent
    )
endif()
```

---

#### [NEW] [Dockerfile](file:///c:/Github/Pulse/Pulse/agents/Dockerfile)

Three-stage build for optimal caching and minimal final image:

```dockerfile
# ── Stage 1: Dependency Cache ──
FROM gcc:13-bookworm AS deps
RUN apt-get update && apt-get install -y \
    cmake pkg-config libcurl4-openssl-dev libhiredis-dev git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY CMakeLists.txt .
# Pre-fetch nlohmann/json to cache this layer
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release 2>/dev/null || true

# ── Stage 2: Build ──
FROM deps AS builder
COPY include/ include/
COPY src/ src/
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --parallel $(nproc)

# ── Stage 3: Runtime ──
FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y \
    libcurl4 libhiredis0.14 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /build/build/pulse-agent /usr/local/bin/pulse-agent

# Health check file location
RUN mkdir -p /tmp

ENTRYPOINT ["pulse-agent"]
CMD ["--help"]
```

**Image size target:** ~50 MB (vs ~800 MB if using the full gcc image)
**Build cache benefit:** Dependency layer only rebuilds when `CMakeLists.txt` changes

---

### Test Workloads (for development)

#### [NEW] [test-workloads/api/](file:///c:/Github/Pulse/Pulse/infrastructure/test-workloads/api/)

A simple Python Flask app that can be stress-tested:
- `app.py`: Endpoint `/compute` that does CPU-intensive work (fibonacci), `/leak` that simulates memory leaks
- `Dockerfile`: Based on `python:3.11-slim`
- `requirements.txt`: `flask==3.0.0`, `gunicorn==22.0.0`
- Purpose: Generates realistic CPU/memory telemetry patterns for agent testing

---

## File Summary

| File | Type | Layer | Change from v1.0 |
|---|---|---|---|
| `infrastructure/docker-compose.yml` | [NEW] | Infrastructure | Added labels, resource limits, healthcheck |
| `infrastructure/docker-compose.dev.yml` | [NEW] | Infrastructure | Same |
| `infrastructure/config/redis.conf` | [NEW] | Infrastructure | Same |
| `infrastructure/test-workloads/api/app.py` | [NEW] | Test fixtures | Added `/leak` endpoint |
| `infrastructure/test-workloads/api/Dockerfile` | [NEW] | Test fixtures | Same |
| `infrastructure/test-workloads/api/requirements.txt` | [NEW] | Test fixtures | **NEW** |
| `agents/include/docker_client.h` | [NEW] | Layer 1 — Agent | Circuit breaker, label filtering, copy-delete |
| `agents/include/metric_parser.h` | [NEW] | Layer 1 — Agent | Validation, new metrics fields |
| `agents/include/redis_publisher.h` | [NEW] | Layer 1 — Agent | Buffer queue, stats tracking |
| `agents/include/logger.h` | [NEW] | Layer 1 — Agent | **NEW** — structured logging |
| `agents/include/config.h` | [NEW] | Layer 1 — Agent | **NEW** — layered config |
| `agents/src/main.cpp` | [NEW] | Layer 1 — Agent | Health file, smart sleep, validation |
| `agents/src/docker_client.cpp` | [NEW] | Layer 1 — Agent | Circuit breaker, filtering |
| `agents/src/metric_parser.cpp` | [NEW] | Layer 1 — Agent | Validation, edge cases |
| `agents/src/redis_publisher.cpp` | [NEW] | Layer 1 — Agent | Buffer queue, drain logic |
| `agents/src/logger.cpp` | [NEW] | Layer 1 — Agent | **NEW** |
| `agents/src/config.cpp` | [NEW] | Layer 1 — Agent | **NEW** |
| `agents/CMakeLists.txt` | [NEW] | Layer 1 — Build | Sanitizers, CTest, Valgrind |
| `agents/Dockerfile` | [NEW] | Layer 1 — Build | Three-stage build |

**Total new files: 19** (up from 14 in v1.0)

---

## Verification Plan

### Automated Tests

```bash
# 1. Build the agent Docker image
docker compose -f infrastructure/docker-compose.yml build pulse-agent

# 2. Start the infrastructure stack
docker compose -f infrastructure/docker-compose.yml up -d redis test-web test-api

# 3. Run the agent
docker compose -f infrastructure/docker-compose.yml up pulse-agent

# 4. Verify Redis receives telemetry (in a separate terminal)
docker exec -it $(docker compose ps -q redis) redis-cli SUBSCRIBE "pulse:telemetry:dev-local"

# 5. Verify health check passes
docker inspect --format='{{.State.Health.Status}}' $(docker compose ps -q pulse-agent)
```

### Manual Verification

1. **Agent starts cleanly** — logs show successful Docker socket connection and Redis connection (in JSON format)
2. **Container discovery + exclusion** — agent logs list monitored containers (`test-web`, `test-api`) but NOT `pulse-agent` or `redis`
3. **Metric accuracy** — compare `cpu_usage_pct` from agent output vs `docker stats` CLI output (should be within ±1%)
4. **Enriched payload** — verify `agent_version`, `host_hostname`, `collection_duration_ms`, `memory_usage_pct`, `pids_current` present in JSON
5. **Redis Pub/Sub** — subscribe to `pulse:telemetry:dev-local` channel and verify:
   - Messages arrive every ~3 seconds
   - JSON schema matches the v2 enriched spec exactly
   - `pipeline_id` field is correctly populated
6. **Stress test** — run `docker run --rm progrium/stress --cpu 2 --timeout 30s` and verify the agent captures the CPU spike
7. **Graceful shutdown** — send `SIGTERM` to agent container, verify clean exit with final stats logged
8. **Redis reconnection** — restart the Redis container while agent is running, verify:
   - Agent buffers metrics during outage (log: "Buffered payload, buffer_size=N")
   - Agent reconnects and drains buffer (log: "Drained N buffered payloads")
   - No data loss for outages shorter than ~5 minutes (100 payloads × 3 sec interval)
9. **Circuit breaker** — stop Docker daemon, verify agent transitions to OPEN state and does not spin-loop
10. **Observer effect** — check agent container's resource usage via `docker stats pulse-agent` — should show ~2 MB memory, <0.5% CPU
11. **Health check** — verify `docker inspect --format='{{.State.Health.Status}}'` shows `healthy`
12. **Self-exclusion** — add a container with label `com.pulse.role=infrastructure`, verify it's excluded from monitoring
