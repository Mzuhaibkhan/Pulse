# Layer 1 — Telemetry & Ingestion: Implementation Plan

> **Scope:** C++ Telemetry Agent, Docker Compose infrastructure, Redis Pub/Sub integration
> **Target Directory:** `c:\Github\Pulse\Pulse\agents\`, `c:\Github\Pulse\Pulse\infrastructure\`

---

## Background & Objective

Layer 1 is the sensory system of Pulse. It deploys one ultra-lightweight C++ agent per monitored pipeline that:
1. Connects to the Docker daemon via Unix Domain Socket (`/var/run/docker.sock`)
2. Scrapes container resource metrics every **3 seconds**
3. Tags each payload with a `pipeline_id`
4. Publishes tagged JSON to Redis Pub/Sub on channel `pulse:telemetry:{pipeline_id}`

The entire agent must maintain a footprint of **~2 MB RSS / <0.5% CPU** to avoid the **observer effect** — where the monitor itself causes the spikes it measures.

---

## User Review Required

> [!IMPORTANT]
> **Development Environment:** This plan assumes a Linux Docker host (or WSL2 on Windows). The C++ agent targets Linux containers and uses `/var/run/docker.sock`. Please confirm if you'll be developing inside WSL2/Linux or if you need Windows-native Docker Desktop support.

> [!IMPORTANT]
> **Redis Instance:** The plan provisions Redis via Docker Compose. If you already have a Redis instance running or prefer a specific Redis version, please specify.

> [!WARNING]
> **C++ Toolchain:** The agent will be built inside a Docker multi-stage build (using `gcc:13` base image), so no local C++ toolchain is required. However, for IDE intellisense/linting on your Windows machine, you may want a local CMake + vcpkg setup. Let me know if you'd like that configured too.

---

## Open Questions

> [!IMPORTANT]
> **Q1:** The architecture specifies a 3-second polling interval. Should this be hardcoded or configurable via environment variable / CLI flag at startup?

> [!IMPORTANT]
> **Q2:** Should the agent discover containers automatically (scrape ALL running containers on the host), or should it accept a whitelist of container names/IDs via configuration?

> [!IMPORTANT]
> **Q3:** For the initial development, should we deploy multiple test containers (e.g., Nginx + Redis + a stress container) to generate realistic telemetry data, or will you provide your own test workloads?

> [!IMPORTANT]
> **Q4:** The architecture shows `pipeline_id` passed to the agent at startup (`--pipeline-id=staging-checkout`). Should this also support reading from an environment variable (for Docker Compose ease)?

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

```yaml
# High-level structure (simplified)
version: "3.8"
services:
  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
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
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    depends_on:
      redis: { condition: service_healthy }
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
class DockerClient {
public:
    explicit DockerClient(const std::string& socket_path = "/var/run/docker.sock");
    ~DockerClient();

    // Returns JSON array of running container IDs + names
    std::vector<ContainerInfo> list_containers();

    // Returns raw JSON stats for a specific container
    std::string get_container_stats(const std::string& container_id);

private:
    std::string socket_path_;
    CURL* curl_handle_;

    // Performs HTTP GET over Unix Domain Socket
    std::string http_get(const std::string& endpoint);

    // libcurl write callback
    static size_t write_callback(char* ptr, size_t size, size_t nmemb, std::string* data);
};

struct ContainerInfo {
    std::string id;
    std::string name;
    std::string image;
};
```

**Key design decisions:**
- Uses a **single persistent `CURL*` handle** with `CURLOPT_UNIX_SOCKET_PATH` — avoids reconnect overhead on every 3-second poll
- `stream=false` query parameter on `/containers/{id}/stats` — returns a single JSON snapshot instead of an infinite stream
- Thread-safe: each agent instance owns its own `curl_handle_`

---

#### [NEW] [docker_client.cpp](file:///c:/Github/Pulse/Pulse/agents/src/docker_client.cpp)

Implementation details:

1. **Constructor:** Initializes `curl_easy_init()`, sets `CURLOPT_UNIX_SOCKET_PATH` to `/var/run/docker.sock`
2. **`list_containers()`:**
   - `GET http://localhost/containers/json?filters={"status":["running"]}`
   - Parses JSON array, extracts `Id`, `Names[0]`, `Image`
   - Returns `std::vector<ContainerInfo>`
3. **`get_container_stats(container_id)`:**
   - `GET http://localhost/containers/{id}/stats?stream=false`
   - Returns the raw JSON string (parsing delegated to `MetricParser`)
4. **`http_get(endpoint)`:**
   - Configures `CURLOPT_URL`, `CURLOPT_WRITEFUNCTION`, `CURLOPT_WRITEDATA`
   - Performs `curl_easy_perform()`
   - Checks HTTP response code — throws on non-200
   - Returns response body string
5. **Error handling:**
   - Retries on `CURLE_COULDNT_CONNECT` (Docker daemon restart)
   - Logs and skips containers that return 404 (container removed mid-poll)
   - Timeout: `CURLOPT_TIMEOUT` = 5 seconds per request

---

### Phase 3: C++ Agent — Metric Parser Module

Extracts and normalizes the raw Docker stats JSON into a clean metric payload.

---

#### [NEW] [metric_parser.h](file:///c:/Github/Pulse/Pulse/agents/include/metric_parser.h)

```cpp
struct ContainerMetrics {
    std::string container_id;
    std::string container_name;
    std::string timestamp;          // ISO 8601
    double cpu_usage_pct;           // 0.0 - 100.0+
    double memory_usage_mb;
    double memory_limit_mb;
    uint64_t disk_read_bytes;
    uint64_t disk_write_bytes;
    uint64_t network_rx_bytes;
    uint64_t network_tx_bytes;
    int tcp_connections;
    int packet_drops;
};

class MetricParser {
public:
    // Parse raw Docker stats JSON into structured metrics
    ContainerMetrics parse(const std::string& raw_json,
                           const std::string& container_id,
                           const std::string& container_name);

private:
    // CPU % calculation requires delta between two reads
    // Docker stats API returns cumulative counters
    double calculate_cpu_percent(const nlohmann::json& stats);

    // Network aggregation across all interfaces
    std::pair<uint64_t, uint64_t> aggregate_network(const nlohmann::json& networks);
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

**Memory extraction:**
```
memory_usage_mb = memory_stats.usage / (1024 * 1024)
memory_limit_mb = memory_stats.limit / (1024 * 1024)
```

**Network aggregation:**
- The Docker API returns network stats **per interface** (e.g., `eth0`, `eth1`)
- The parser sums `rx_bytes` and `tx_bytes` across all interfaces
- Extracts `rx_dropped` + `tx_dropped` for `packet_drops`

**Disk I/O:**
- Reads `blkio_stats.io_service_bytes_recursive`
- Filters for `op == "read"` and `op == "write"`
- Sums the `value` fields

**Timestamp:**
- Generated client-side using `std::chrono::system_clock::now()`
- Formatted to ISO 8601 with millisecond precision: `2026-08-15T01:15:03.412Z`

---

### Phase 4: C++ Agent — Redis Publisher Module

Publishes the parsed, tagged metric payloads to Redis Pub/Sub.

---

#### [NEW] [redis_publisher.h](file:///c:/Github/Pulse/Pulse/agents/include/redis_publisher.h)

```cpp
class RedisPublisher {
public:
    RedisPublisher(const std::string& host, int port, const std::string& pipeline_id);
    ~RedisPublisher();

    // Connect (or reconnect) to Redis
    bool connect();

    // Publish a metric payload to channel pulse:telemetry:{pipeline_id}
    bool publish(const ContainerMetrics& metrics);

    // Check connection health
    bool is_connected() const;

private:
    std::string host_;
    int port_;
    std::string pipeline_id_;
    std::string channel_;           // "pulse:telemetry:{pipeline_id}"
    redisContext* context_;         // hiredis connection

    // Serialize ContainerMetrics to JSON string with pipeline_id tag
    std::string serialize(const ContainerMetrics& metrics);

    // Auto-reconnect on connection loss
    bool ensure_connected();
};
```

---

#### [NEW] [redis_publisher.cpp](file:///c:/Github/Pulse/Pulse/agents/src/redis_publisher.cpp)

**Implementation details:**

1. **Constructor:** Stores config, sets `channel_ = "pulse:telemetry:" + pipeline_id`
2. **`connect()`:**
   - Uses `redisConnectWithTimeout(host, port, {1, 500000})` (1.5 sec timeout)
   - Validates `context_->err == 0`
   - Logs connection status
3. **`serialize(metrics)`:**
   - Uses `nlohmann::json` to construct the exact payload schema from the architecture:
   ```json
   {
     "pipeline_id": "prod-payments",
     "container_id": "a1b2c3d4e5f6",
     "container_name": "payments-web-3",
     "timestamp": "2026-08-15T01:15:03.412Z",
     "metrics": {
       "cpu_usage_pct": 72.4,
       "memory_usage_mb": 512.8,
       "memory_limit_mb": 1024.0,
       "disk_read_bytes": 1048576,
       "disk_write_bytes": 524288,
       "network_rx_bytes": 2097152,
       "network_tx_bytes": 1048576,
       "tcp_connections": 142,
       "packet_drops": 0
     }
   }
   ```
4. **`publish(metrics)`:**
   - Calls `ensure_connected()` first
   - Executes `redisCommand(context_, "PUBLISH %s %s", channel_.c_str(), json.c_str())`
   - Returns `true` on success, `false` + logs on failure
5. **`ensure_connected()`:**
   - If `context_ == nullptr` or `context_->err != 0`, attempts `connect()`
   - Implements exponential backoff (100ms → 200ms → 400ms → max 5s) on repeated failures
   - Never blocks the polling loop indefinitely — metrics are dropped if Redis is down (logged as warning)

---

### Phase 5: C++ Agent — Main Entry Point & Polling Loop

The orchestrator that ties all modules together.

---

#### [NEW] [main.cpp](file:///c:/Github/Pulse/Pulse/agents/src/main.cpp)

**Program flow:**

```
┌──────────────────────────────────────────────────────────────────────┐
│  1. Parse CLI args / env vars                                        │
│     → PIPELINE_ID (required)                                         │
│     → REDIS_HOST (default: "localhost")                              │
│     → REDIS_PORT (default: 6379)                                     │
│     → POLL_INTERVAL_SEC (default: 3)                                 │
│     → DOCKER_SOCKET (default: "/var/run/docker.sock")                │
│                                                                      │
│  2. Initialize modules                                               │
│     → DockerClient(socket_path)                                      │
│     → MetricParser()                                                 │
│     → RedisPublisher(host, port, pipeline_id)                        │
│                                                                      │
│  3. Connect to Redis (retry with backoff on failure)                 │
│                                                                      │
│  4. Enter main polling loop:                                         │
│     ┌─────────────────────────────────────────────────────────────┐   │
│     │  while (running) {                                          │   │
│     │    containers = docker.list_containers()                    │   │
│     │    for (auto& c : containers) {                             │   │
│     │      raw_json = docker.get_container_stats(c.id)           │   │
│     │      metrics  = parser.parse(raw_json, c.id, c.name)       │   │
│     │      redis.publish(metrics)                                │   │
│     │      log_metric_summary(metrics)                           │   │
│     │    }                                                        │   │
│     │    sleep_for(chrono::seconds(poll_interval))               │   │
│     │  }                                                          │   │
│     └─────────────────────────────────────────────────────────────┘   │
│                                                                      │
│  5. Signal handler (SIGINT/SIGTERM) → graceful shutdown              │
│     → Flush pending publishes                                        │
│     → Free CURL handle                                               │
│     → Disconnect Redis                                               │
│     → Exit 0                                                         │
└──────────────────────────────────────────────────────────────────────┘
```

**Configuration handling:**
- CLI args take precedence over environment variables
- CLI parsing uses a lightweight approach (manual `argc`/`argv` parsing — no Boost dependency)
- Required: `--pipeline-id` or `PIPELINE_ID` env var (exits with error if missing)

**Logging:**
- Structured log output to `stderr` (stdout reserved for future pipe usage)
- Format: `[2026-08-15T01:15:03.412Z] [INFO] [pulse-agent] Scraped container payments-web-3: cpu=72.4%, mem=512.8/1024.0 MB`
- Log levels: `DEBUG`, `INFO`, `WARN`, `ERROR`
- Configurable via `LOG_LEVEL` env var

**Graceful shutdown:**
- Registers `SIGINT` and `SIGTERM` handlers
- Sets atomic `running = false` flag
- Main loop exits cleanly, destructors handle resource cleanup

---

#### [NEW] [CMakeLists.txt](file:///c:/Github/Pulse/Pulse/agents/CMakeLists.txt)

```cmake
cmake_minimum_required(VERSION 3.16)
project(pulse-agent VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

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
```

---

#### [NEW] [Dockerfile](file:///c:/Github/Pulse/Pulse/agents/Dockerfile)

Multi-stage build for minimal final image:

```dockerfile
# ── Stage 1: Build ──
FROM gcc:13-bookworm AS builder

RUN apt-get update && apt-get install -y \
    cmake pkg-config libcurl4-openssl-dev libhiredis-dev git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY CMakeLists.txt .
COPY include/ include/
COPY src/ src/

RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --parallel $(nproc)

# ── Stage 2: Runtime ──
FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y \
    libcurl4 libhiredis0.14 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /build/build/pulse-agent /usr/local/bin/pulse-agent

ENTRYPOINT ["pulse-agent"]
CMD ["--help"]
```

**Image size target:** ~50 MB (vs ~800 MB if using the full gcc image)

---

### Test Workloads (for development)

#### [NEW] [test-workloads/api/](file:///c:/Github/Pulse/Pulse/infrastructure/test-workloads/api/)

A simple Python Flask app that can be stress-tested:
- `app.py`: Endpoint `/compute` that does CPU-intensive work (fibonacci)
- `Dockerfile`: Based on `python:3.11-slim`
- Purpose: Generates realistic CPU/memory telemetry patterns

---

## File Summary

| File | Type | Layer |
|---|---|---|
| `infrastructure/docker-compose.yml` | [NEW] | Infrastructure |
| `infrastructure/docker-compose.dev.yml` | [NEW] | Infrastructure |
| `infrastructure/config/redis.conf` | [NEW] | Infrastructure |
| `infrastructure/test-workloads/api/app.py` | [NEW] | Test fixtures |
| `infrastructure/test-workloads/api/Dockerfile` | [NEW] | Test fixtures |
| `agents/include/docker_client.h` | [NEW] | Layer 1 — Agent |
| `agents/include/metric_parser.h` | [NEW] | Layer 1 — Agent |
| `agents/include/redis_publisher.h` | [NEW] | Layer 1 — Agent |
| `agents/src/main.cpp` | [NEW] | Layer 1 — Agent |
| `agents/src/docker_client.cpp` | [NEW] | Layer 1 — Agent |
| `agents/src/metric_parser.cpp` | [NEW] | Layer 1 — Agent |
| `agents/src/redis_publisher.cpp` | [NEW] | Layer 1 — Agent |
| `agents/CMakeLists.txt` | [NEW] | Layer 1 — Build |
| `agents/Dockerfile` | [NEW] | Layer 1 — Build |

**Total new files: 14**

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
```

### Manual Verification

1. **Agent starts cleanly** — logs show successful Docker socket connection and Redis connection
2. **Container discovery** — agent logs list all running containers (`test-web`, `test-api`)
3. **Metric accuracy** — compare `cpu_usage_pct` from agent output vs `docker stats` CLI output (should be within ±1%)
4. **Redis Pub/Sub** — subscribe to `pulse:telemetry:dev-local` channel and verify:
   - Messages arrive every ~3 seconds
   - JSON schema matches the architecture spec exactly
   - `pipeline_id` field is correctly populated
5. **Stress test** — run `docker run --rm progrium/stress --cpu 2 --timeout 30s` and verify the agent captures the CPU spike
6. **Graceful shutdown** — send `SIGTERM` to agent container, verify clean exit with no orphaned connections
7. **Redis reconnection** — restart the Redis container while agent is running, verify agent reconnects and resumes publishing
8. **Observer effect** — check agent container's resource usage via `docker stats pulse-agent` — should show ~2 MB memory, <0.5% CPU

