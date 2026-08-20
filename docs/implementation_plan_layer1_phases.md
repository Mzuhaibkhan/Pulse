# Layer 1 — Telemetry & Ingestion: 5-Phase Implementation Blueprint

> **Scope:** Complete step-by-step implementation guide for the C++ Telemetry Agent, Docker Compose infrastructure, Redis Pub/Sub integration, Configuration Management, Health Reporting, and Structured Logging
> **Target Directory:** `c:\Github\Pulse\Pulse\agents\`, `c:\Github\Pulse\Pulse\infrastructure\`
> **Architecture Reference:** [ARCHITECTURE.md](file:///c:/Github/Pulse/Pulse/docs/ARCHITECTURE.md)
> **Improved Plan Reference:** [implementation_plan_layer_1.md](file:///c:/Github/Pulse/Pulse/docs/implementation_plan_layer_1.md)
> **Total Estimated Files:** 19 new files
> **Total Estimated Lines of Code:** ~2,500

---

## How to Read This Document

This document breaks the entire Layer 1 implementation into **5 sequential phases**. Each phase is self-contained, produces a **testable deliverable**, and must be verified before proceeding to the next. Within each phase, every file is specified with:

- **Complete header/source signatures** with every method, parameter, and return type
- **Line-by-line implementation logic** — pseudocode-level detail for every non-trivial function
- **Edge cases and error handling** — every `if/else`, every `try/catch`, every boundary condition
- **Memory management** — who allocates, who owns, who frees
- **Testing commands** — exact shell commands to verify the phase works

```mermaid
graph LR
    P1["Phase 1\nDocker Compose\nFoundation"]
    P2["Phase 2\nDocker Client\nModule"]
    P3["Phase 3\nMetric Parser\nModule"]
    P4["Phase 4\nRedis Publisher\nModule"]
    P5["Phase 5\nMain Entry Point\n& Orchestration"]

    P1 --> P2 --> P3 --> P4 --> P5

    style P1 fill:#16213e,stroke:#a6e3a1,color:#cdd6f4
    style P2 fill:#16213e,stroke:#89b4fa,color:#cdd6f4
    style P3 fill:#16213e,stroke:#f9e2af,color:#cdd6f4
    style P4 fill:#16213e,stroke:#cba6f7,color:#cdd6f4
    style P5 fill:#16213e,stroke:#e94560,color:#cdd6f4
```

---

# Phase 1: Docker Compose Foundation

**Objective:** Provision the complete infrastructure stack that all C++ agent code will run against. After this phase, you will have a running Redis broker, test workload containers generating real Docker stats, and a verified network topology.

**Deliverables:**
- `infrastructure/docker-compose.yml` — Master orchestration
- `infrastructure/docker-compose.dev.yml` — Development overrides
- `infrastructure/config/redis.conf` — Redis configuration
- `infrastructure/test-workloads/api/app.py` — Stress-testable Flask app
- `infrastructure/test-workloads/api/Dockerfile` — Container for the Flask app
- `infrastructure/test-workloads/api/requirements.txt` — Python dependencies

**Estimated time:** 2-3 hours

---

## 1.1 — Master Docker Compose File

**File:** [docker-compose.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.yml)

### 1.1.1 — File Structure Overview

```yaml
version: "3.8"

# ── Service Definitions ──
services:
  redis:        # Message broker for telemetry fan-in
  test-web:     # Nginx workload container
  test-api:     # Flask stress-testable API
  pulse-agent:  # C++ telemetry agent (built from ../agents)

# ── Network Definition ──
networks:
  pulse-net:
    driver: bridge

# ── Volume Definitions ──
volumes:
  redis-data:   # Optional: Redis persistence (disabled in config but volume exists)
```

### 1.1.2 — Service: `redis`

**Purpose:** Message broker that receives published telemetry from the C++ agent and makes it available to Layer 2 subscribers.

```yaml
redis:
    image: redis:7-alpine
    container_name: pulse-redis
    ports:
      - "6379:6379"                         # Expose for local debugging
    volumes:
      - ./config/redis.conf:/usr/local/etc/redis/redis.conf:ro  # Custom config
      - redis-data:/data                    # Volume mount (persistence disabled in config)
    command: ["redis-server", "/usr/local/etc/redis/redis.conf"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]    # Returns PONG if healthy
      interval: 5s                          # Check every 5 seconds
      timeout: 3s                           # Fail if no response in 3s
      retries: 5                            # Mark unhealthy after 5 consecutive failures
      start_period: 5s                      # Grace period on startup
    labels:
      com.pulse.role: infrastructure        # Self-exclusion label
      com.pulse.component: message-broker
    restart: unless-stopped                 # Auto-restart on crash
    networks:
      - pulse-net
```

**Design decisions:**
- **`redis:7-alpine`**: Alpine variant is ~30 MB vs ~130 MB for full Debian. We don't need build tools in the Redis container.
- **`container_name: pulse-redis`**: Explicit naming for predictable `EXCLUDE_CONTAINERS` matching.
- **`healthcheck`**: Docker reports `healthy`/`unhealthy` status. The `pulse-agent` service uses `depends_on: { condition: service_healthy }` to wait for Redis before starting.
- **`com.pulse.role: infrastructure`**: Label used by the C++ agent's container discovery filter to exclude this container from monitoring.
- **Port `6379:6379`**: Exposed for development. In production, this would be internal-only.

### 1.1.3 — Service: `test-web`

**Purpose:** An Nginx container that generates realistic CPU/memory/network telemetry patterns when receiving HTTP requests.

```yaml
test-web:
    image: nginx:alpine
    container_name: pulse-test-web
    ports:
      - "8080:80"                           # Accessible for manual load testing
    labels:
      com.pulse.role: workload              # NOT excluded — agent will monitor this
      com.pulse.component: web-server
    restart: unless-stopped
    networks:
      - pulse-net
```

**Why Nginx:** It's a lightweight, well-understood web server that:
- Generates measurable network I/O (RX bytes on requests, TX bytes on responses)
- Has predictable memory usage (~5-10 MB baseline)
- Can be stress-tested with `ab` (ApacheBench) or `wrk` to generate CPU spikes

### 1.1.4 — Service: `test-api`

**Purpose:** A custom Flask application with endpoints specifically designed to generate controllable CPU spikes, memory leaks, and disk I/O — allowing us to verify the agent captures these patterns correctly.

```yaml
test-api:
    build:
      context: ./test-workloads/api
      dockerfile: Dockerfile
    container_name: pulse-test-api
    ports:
      - "5000:5000"                         # Flask default port
    environment:
      - FLASK_ENV=development
      - PYTHONUNBUFFERED=1                  # Force immediate log output
    labels:
      com.pulse.role: workload
      com.pulse.component: api-server
    restart: unless-stopped
    networks:
      - pulse-net
```

### 1.1.5 — Service: `pulse-agent`

**Purpose:** The C++ telemetry agent itself, built from the `../agents` directory.

```yaml
pulse-agent:
    build:
      context: ../agents
      dockerfile: Dockerfile
    container_name: pulse-agent
    environment:
      - PIPELINE_ID=dev-local               # Required: identifies this pipeline
      - REDIS_HOST=redis                     # Docker DNS resolves to redis container
      - REDIS_PORT=6379
      - POLL_INTERVAL_SEC=3                  # Scrape every 3 seconds
      - DOCKER_SOCKET=/var/run/docker.sock
      - EXCLUDE_CONTAINERS=pulse-agent,pulse-redis  # Don't monitor yourself or Redis
      - LOG_LEVEL=info
      - LOG_FORMAT=json
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro  # Read-only Docker socket
    depends_on:
      redis:
        condition: service_healthy           # Wait for Redis PONG
    labels:
      com.pulse.role: infrastructure         # Self-exclusion label
      com.pulse.component: telemetry-agent
    deploy:
      resources:
        limits:
          memory: 32M                        # Hard cap — agent MUST stay under this
          cpus: "0.25"                       # Quarter of one CPU core max
    healthcheck:
      test: ["CMD", "test", "-f", "/tmp/pulse-agent-healthy"]
      interval: 10s
      timeout: 5s
      retries: 3
      start_period: 10s                      # Agent needs a few seconds to initialize
    restart: unless-stopped
    networks:
      - pulse-net
```

**Critical design decisions:**

1. **Docker socket mount (`:ro`)**: Read-only mount — the agent only reads container stats, it never creates/stops/starts containers. This is a security best practice. The Control Engine (Layer 2) will have write access.

2. **`depends_on: { condition: service_healthy }`**: The agent won't start until Redis is confirmed healthy. This prevents startup-time Redis connection errors and unnecessary retry logic on first boot.

3. **Resource limits (`32M` memory, `0.25` CPU)**: Enforces the observer effect constraint at the Docker level. If the agent exceeds 32 MB, Docker kills it with OOM — this is intentional. It forces us to keep the agent lean.

4. **`EXCLUDE_CONTAINERS` list**: The agent filters out itself (`pulse-agent`) and Redis (`pulse-redis`) from monitoring. This prevents the recursive metrics problem where the agent's own Docker API calls generate the network traffic it then measures.

5. **File-based healthcheck**: Instead of running an HTTP health server (which would add memory overhead and complexity), the agent writes a file `/tmp/pulse-agent-healthy` on startup and touches it every poll cycle. Docker checks for the file's existence. This approach costs zero memory and zero CPU.

### 1.1.6 — Networks & Volumes

```yaml
networks:
  pulse-net:
    driver: bridge
    ipam:
      config:
        - subnet: 172.28.0.0/16            # Explicit subnet for predictable addressing

volumes:
  redis-data:
    driver: local
```

**Why explicit subnet:** Prevents IP conflicts with other Docker networks on the development machine. The `172.28.x.x` range is commonly unused.

---

## 1.2 — Development Overrides

**File:** [docker-compose.dev.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.dev.yml)

```yaml
version: "3.8"
services:
  redis:
    ports:
      - "6379:6379"                         # Already exposed in base, but explicit here

  # Redis web UI for visual debugging
  redis-commander:
    image: rediscommander/redis-commander:latest
    container_name: pulse-redis-commander
    environment:
      - REDIS_HOSTS=local:redis:6379
    ports:
      - "8081:8081"                         # Access at http://localhost:8081
    depends_on:
      - redis
    labels:
      com.pulse.role: infrastructure
    networks:
      - pulse-net

  pulse-agent:
    environment:
      - LOG_LEVEL=debug                     # Verbose logging for development
      - LOG_FORMAT=text                     # Human-readable logs instead of JSON
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - ../agents/src:/build/src:ro         # Mount source for reference (not hot-reload — C++ needs recompile)
    deploy:
      resources:
        limits:
          memory: 128M                      # Relaxed limits for debug builds with sanitizers
          cpus: "1.0"

networks:
  pulse-net:
    external: true                          # Use the network created by the base compose file
```

**Usage:**
```bash
# Start with development overrides
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# View Redis Commander UI
open http://localhost:8081
```

---

## 1.3 — Redis Configuration

**File:** [redis.conf](file:///c:/Github/Pulse/Pulse/infrastructure/config/redis.conf)

```conf
# ═══════════════════════════════════════════════════════════════════════
# Pulse Redis Configuration
# Purpose: Ephemeral message broker for telemetry Pub/Sub
# ═══════════════════════════════════════════════════════════════════════

# ── Persistence: DISABLED ──
# Telemetry data is ephemeral — we don't need Redis to survive restarts.
# Disabling persistence eliminates disk I/O overhead and reduces latency.
save ""                                     # Disable RDB snapshots
appendonly no                               # Disable AOF log

# ── Memory Management ──
maxmemory 128mb                             # Cap at 128 MB
maxmemory-policy allkeys-lru                # Evict least-recently-used keys when full

# ── Network ──
bind 0.0.0.0                                # Accept connections from Docker network
protected-mode no                           # No password required (internal network only)
tcp-keepalive 60                            # Detect dead connections every 60 seconds
timeout 0                                   # Don't timeout idle Pub/Sub connections

# ── Pub/Sub Specific ──
# No special config needed — Redis Pub/Sub works out of the box
# client-output-buffer-limit for pubsub subscribers:
# 32mb hard limit, 8mb soft limit for 60 seconds
client-output-buffer-limit pubsub 32mb 8mb 60

# ── Keyspace Notifications: DISABLED ──
# Not needed for Pub/Sub pattern
notify-keyspace-events ""

# ── Logging ──
loglevel notice                             # notice = production-appropriate
logfile ""                                  # Log to stdout (captured by Docker)
```

**Line-by-line rationale:**

| Setting | Value | Why |
|---|---|---|
| `save ""` | Disable RDB | Telemetry is fire-and-forget; no persistence needed |
| `appendonly no` | Disable AOF | Same as above — eliminates disk writes |
| `maxmemory 128mb` | Memory cap | Prevents Redis from consuming unbounded memory |
| `allkeys-lru` | Eviction policy | If memory is full, evict oldest data (shouldn't happen with Pub/Sub) |
| `bind 0.0.0.0` | All interfaces | Required for Docker container networking |
| `protected-mode no` | No auth | Internal-only network; auth added when exposing externally |
| `tcp-keepalive 60` | 60 seconds | Detects zombie connections from crashed agents |
| `timeout 0` | No idle timeout | Pub/Sub subscribers must stay connected indefinitely |
| `client-output-buffer-limit pubsub` | 32mb/8mb/60s | Prevents a slow subscriber from causing Redis OOM |

---

## 1.4 — Test Workload: Stress-Testable Flask API

### 1.4.1 — Flask Application

**File:** [app.py](file:///c:/Github/Pulse/Pulse/infrastructure/test-workloads/api/app.py)

```python
"""
Pulse Test Workload — Stress-Testable Flask API

Endpoints:
  GET  /health           → Health check (always returns 200)
  GET  /compute?n=35     → CPU-intensive fibonacci computation
  POST /leak?mb=10       → Allocate memory that is never freed (simulates leak)
  POST /leak/reset       → Free all leaked memory
  GET  /io?size_kb=1024  → Write and read a temporary file (disk I/O)
  GET  /status           → Returns current resource usage info
"""
import os
import time
import tempfile
from flask import Flask, request, jsonify

app = Flask(__name__)

# Global list to hold "leaked" memory blocks
_leaked_memory = []


@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "healthy", "service": "test-api"}), 200


@app.route("/compute")
def compute():
    """
    CPU-intensive endpoint.
    Query param: n (int) — fibonacci number to compute. Default: 35.
    Fibonacci(35) takes ~2-4 seconds on typical hardware.
    Fibonacci(40) takes ~30-60 seconds.
    """
    n = request.args.get("n", 35, type=int)
    n = min(n, 45)  # Safety cap to prevent minute-long computations

    start = time.time()
    result = _fibonacci(n)
    elapsed = time.time() - start

    return jsonify({
        "function": "fibonacci",
        "input": n,
        "result": result,
        "elapsed_seconds": round(elapsed, 3)
    }), 200


@app.route("/leak", methods=["POST"])
def leak():
    """
    Memory leak simulator.
    Query param: mb (int) — megabytes to allocate. Default: 10.
    Allocates a bytearray that is held in a global list (never freed).
    """
    mb = request.args.get("mb", 10, type=int)
    mb = min(mb, 100)  # Safety cap at 100 MB per call

    # Allocate `mb` megabytes of memory and hold it forever
    block = bytearray(mb * 1024 * 1024)
    # Fill with non-zero data to ensure actual allocation (not just virtual)
    for i in range(0, len(block), 4096):
        block[i] = 0xFF
    _leaked_memory.append(block)

    total_leaked_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024)

    return jsonify({
        "action": "leaked",
        "allocated_mb": mb,
        "total_leaked_mb": round(total_leaked_mb, 1),
        "leak_count": len(_leaked_memory)
    }), 200


@app.route("/leak/reset", methods=["POST"])
def leak_reset():
    """Free all leaked memory."""
    count = len(_leaked_memory)
    total_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024)
    _leaked_memory.clear()

    return jsonify({
        "action": "reset",
        "freed_blocks": count,
        "freed_mb": round(total_mb, 1)
    }), 200


@app.route("/io")
def io_test():
    """
    Disk I/O generator.
    Query param: size_kb (int) — size of temp file to write/read. Default: 1024 (1 MB).
    """
    size_kb = request.args.get("size_kb", 1024, type=int)
    size_kb = min(size_kb, 10240)  # Cap at 10 MB

    data = os.urandom(size_kb * 1024)

    start = time.time()
    # Write
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
        temp_path = f.name
    # Read
    with open(temp_path, "rb") as f:
        _ = f.read()
    # Cleanup
    os.unlink(temp_path)
    elapsed = time.time() - start

    return jsonify({
        "action": "disk_io",
        "size_kb": size_kb,
        "elapsed_seconds": round(elapsed, 4)
    }), 200


@app.route("/status")
def status():
    """Returns current state of the test workload."""
    total_leaked_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024) if _leaked_memory else 0

    return jsonify({
        "service": "test-api",
        "pid": os.getpid(),
        "leaked_memory_mb": round(total_leaked_mb, 1),
        "leak_block_count": len(_leaked_memory)
    }), 200


def _fibonacci(n):
    """Deliberately inefficient recursive fibonacci for CPU stress testing."""
    if n <= 1:
        return n
    return _fibonacci(n - 1) + _fibonacci(n - 2)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
```

### 1.4.2 — Requirements

**File:** [requirements.txt](file:///c:/Github/Pulse/Pulse/infrastructure/test-workloads/api/requirements.txt)

```
flask==3.0.0
gunicorn==22.0.0
```

### 1.4.3 — Dockerfile

**File:** [Dockerfile](file:///c:/Github/Pulse/Pulse/infrastructure/test-workloads/api/Dockerfile)

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 5000

# Use gunicorn for production-like behavior (single worker for predictable resource usage)
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "2", "app:app"]
```

---

## Phase 1 — Verification Checklist

After implementing all Phase 1 files, run these commands in order:

```bash
# Step 1: Navigate to infrastructure directory
cd c:\Github\Pulse\Pulse\infrastructure

# Step 2: Build all containers
docker compose build

# Step 3: Start Redis and test workloads (NOT the agent yet — it doesn't exist)
docker compose up -d redis test-web test-api

# Step 4: Verify Redis is healthy
docker compose ps redis
# Expected output: pulse-redis ... (healthy)

# Step 5: Verify Redis responds to commands
docker exec pulse-redis redis-cli ping
# Expected output: PONG

# Step 6: Verify test-web is serving
curl -s http://localhost:8080 | head -5
# Expected output: <!DOCTYPE html> ... (Nginx default page)

# Step 7: Verify test-api is serving
curl -s http://localhost:5000/health
# Expected output: {"service":"test-api","status":"healthy"}

# Step 8: Test CPU stress endpoint
curl -s http://localhost:5000/compute?n=30
# Expected output: {"elapsed_seconds":0.xxx,"function":"fibonacci","input":30,"result":832040}

# Step 9: Test memory leak endpoint
curl -s -X POST http://localhost:5000/leak?mb=5
# Expected output: {"action":"leaked","allocated_mb":5,...}

# Step 10: Verify Docker stats are available for test containers
docker stats --no-stream pulse-test-web pulse-test-api
# Expected output: CPU%, MEM USAGE/LIMIT, NET I/O columns with data

# Step 11: Verify Pub/Sub channel works (manual test)
# Terminal A:
docker exec -it pulse-redis redis-cli SUBSCRIBE "pulse:telemetry:test"
# Terminal B:
docker exec pulse-redis redis-cli PUBLISH "pulse:telemetry:test" '{"test": true}'
# Terminal A should show: {"test": true}

# Step 12: Verify network connectivity between containers
docker exec pulse-test-api ping -c 1 redis
# Expected: 1 packet transmitted, 1 received
```

> [!TIP]
> If any step fails, check `docker compose logs <service-name>` for error details.

---

# Phase 2: C++ Agent — Docker Client Module

**Objective:** Build the module that communicates with the Docker daemon via Unix Domain Socket. After this phase, you will have a tested C++ class that can list running containers and fetch their stats — the raw data foundation for all telemetry.

**Deliverables:**
- `agents/include/docker_client.h` — Class declaration with circuit breaker and filtering
- `agents/src/docker_client.cpp` — Full implementation
- Partial `agents/CMakeLists.txt` — Enough to compile and link the Docker client

**Dependencies:** Phase 1 (running Docker containers to test against)

**Estimated time:** 4-6 hours

---

## 2.1 — Header File

**File:** [docker_client.h](file:///c:/Github/Pulse/Pulse/agents/include/docker_client.h)

### 2.1.1 — Complete Header

```cpp
#pragma once

#include <string>
#include <vector>
#include <map>
#include <chrono>
#include <stdexcept>
#include <curl/curl.h>

// ═══════════════════════════════════════════════════════════════════
// Data Structures
// ═══════════════════════════════════════════════════════════════════

/**
 * Represents a single running Docker container discovered by the agent.
 */
struct ContainerInfo {
    std::string id;                              // Full 64-char container ID
    std::string short_id;                        // First 12 chars (for display)
    std::string name;                            // Cleaned name (no leading '/')
    std::string image;                           // Image name (e.g., "nginx:alpine")
    std::map<std::string, std::string> labels;   // All container labels
};

/**
 * Circuit breaker states for Docker socket resilience.
 *
 * CLOSED:    Normal operation — all requests proceed
 * OPEN:      Docker daemon unresponsive — all requests blocked for recovery period
 * HALF_OPEN: Recovery probe — one request allowed through to test if daemon is back
 */
enum class CircuitState {
    CLOSED,     // Normal operation
    OPEN,       // Tripped — blocking requests
    HALF_OPEN   // Testing recovery
};

/**
 * Custom exception for Docker API errors.
 */
class DockerApiError : public std::runtime_error {
public:
    int http_status_code;
    explicit DockerApiError(const std::string& message, int status_code = 0)
        : std::runtime_error(message), http_status_code(status_code) {}
};

// ═══════════════════════════════════════════════════════════════════
// DockerClient Class
// ═══════════════════════════════════════════════════════════════════

/**
 * Communicates with the Docker daemon via Unix Domain Socket.
 *
 * Uses libcurl configured with CURLOPT_UNIX_SOCKET_PATH to perform
 * HTTP requests over the Docker socket. Maintains a single persistent
 * CURL handle to avoid reconnection overhead on every poll cycle.
 *
 * Implements a circuit breaker pattern to prevent CPU spin-looping
 * when the Docker daemon is unresponsive.
 *
 * Thread safety: NOT thread-safe. Each agent instance should own
 * exactly one DockerClient. The agent runs a single-threaded polling loop.
 */
class DockerClient {
public:
    /**
     * Construct a DockerClient connected to the specified Docker socket.
     *
     * @param socket_path  Path to Docker Unix socket (default: /var/run/docker.sock)
     * @throws DockerApiError  If libcurl initialization fails
     *
     * Implementation:
     *   1. Call curl_easy_init() — if returns nullptr, throw DockerApiError
     *   2. Set CURLOPT_UNIX_SOCKET_PATH to socket_path
     *   3. Set CURLOPT_TIMEOUT to 5 (seconds)
     *   4. Set CURLOPT_CONNECTTIMEOUT to 3 (seconds)
     *   5. Set CURLOPT_NOSIGNAL to 1 (required for multi-threaded libcurl safety)
     *   6. Initialize circuit breaker to CLOSED state
     *   7. Initialize consecutive_failures_ to 0
     */
    explicit DockerClient(const std::string& socket_path = "/var/run/docker.sock");

    /**
     * Destructor — cleans up CURL handle.
     *
     * Implementation:
     *   1. If curl_handle_ != nullptr, call curl_easy_cleanup(curl_handle_)
     *   2. Set curl_handle_ = nullptr (defensive)
     */
    ~DockerClient();

    // ── Copy/Move semantics ──
    // Deleted: DockerClient owns a CURL handle that cannot be safely copied
    DockerClient(const DockerClient&) = delete;
    DockerClient& operator=(const DockerClient&) = delete;
    // Move is allowed (transfers ownership)
    DockerClient(DockerClient&& other) noexcept;
    DockerClient& operator=(DockerClient&& other) noexcept;

    /**
     * List all running containers, filtered by exclusion rules.
     *
     * @param exclude_names       Container names to exclude (substring match, case-insensitive)
     * @param exclude_label_key   Label key to check for exclusion
     * @param exclude_label_value Label value that triggers exclusion
     * @return Vector of ContainerInfo for all monitored (non-excluded) containers
     *
     * Implementation:
     *   1. Check circuit breaker via should_attempt_request()
     *      → If returns false, return empty vector (circuit is OPEN)
     *   2. Call http_get("/containers/json?filters={\"status\":[\"running\"]}")
     *   3. Parse response as JSON array using nlohmann::json::parse()
     *   4. For each element in the array:
     *      a. Extract "Id" → id (full 64-char)
     *      b. Extract "Id".substr(0, 12) → short_id
     *      c. Extract "Names"[0] → raw_name, then clean_container_name(raw_name) → name
     *      d. Extract "Image" → image
     *      e. Extract "Labels" → labels (map<string, string>)
     *      f. FILTER CHECK — exclude if:
     *         - Any string in exclude_names is a case-insensitive substring of name → SKIP
     *         - labels[exclude_label_key] == exclude_label_value → SKIP
     *      g. If not excluded, push_back ContainerInfo into result vector
     *   5. Call record_success() (circuit breaker)
     *   6. Return result vector
     *
     * Error handling:
     *   - JSON parse failure → record_failure(), return empty vector, log ERROR
     *   - CURL failure → record_failure(), return empty vector, log ERROR
     *   - HTTP non-200 → record_failure(), return empty vector, log ERROR
     */
    std::vector<ContainerInfo> list_containers(
        const std::vector<std::string>& exclude_names = {},
        const std::string& exclude_label_key = "com.pulse.role",
        const std::string& exclude_label_value = "infrastructure"
    );

    /**
     * Fetch raw JSON stats for a specific container.
     *
     * @param container_id  Full or short container ID
     * @return Raw JSON string from Docker stats API
     * @throws DockerApiError  If the request fails and circuit is not OPEN
     *
     * Implementation:
     *   1. Check circuit breaker via should_attempt_request()
     *      → If returns false, throw DockerApiError("Circuit breaker OPEN")
     *   2. Construct endpoint: "/containers/" + container_id + "/stats?stream=false"
     *   3. Call http_get(endpoint)
     *   4. Call record_success()
     *   5. Return raw JSON string
     *
     * Error handling:
     *   - HTTP 404 → Container was removed during this poll cycle
     *     → Do NOT record_failure() (not a Docker daemon problem)
     *     → Throw DockerApiError with status 404 — caller catches and skips
     *   - HTTP 500 → Docker daemon internal error
     *     → record_failure()
     *     → Throw DockerApiError with status 500
     *   - CURL error → record_failure(), throw DockerApiError
     */
    std::string get_container_stats(const std::string& container_id);

    /**
     * Get current circuit breaker state.
     * Used by main.cpp to log circuit state in cycle summaries.
     */
    CircuitState get_circuit_state() const;

    /**
     * Get the count of containers from the last successful list_containers() call.
     * Returns 0 if list_containers() has never succeeded.
     */
    size_t get_last_container_count() const;

private:
    std::string socket_path_;
    CURL* curl_handle_;
    size_t last_container_count_;

    // ── Circuit Breaker State ──
    CircuitState circuit_state_;
    int consecutive_failures_;
    std::chrono::steady_clock::time_point circuit_open_time_;

    // Circuit breaker configuration constants
    static constexpr int CIRCUIT_FAILURE_THRESHOLD = 3;     // Failures before OPEN
    static constexpr int CIRCUIT_RECOVERY_SECONDS = 30;     // Time in OPEN before HALF_OPEN

    /**
     * Perform an HTTP GET request over the Unix Domain Socket.
     *
     * @param endpoint  The HTTP path (e.g., "/containers/json")
     * @return Response body as a string
     * @throws DockerApiError  On CURL errors or non-200 HTTP responses
     *
     * Implementation:
     *   1. Create empty response string: std::string response_body
     *   2. Set CURLOPT_URL to "http://localhost" + endpoint
     *      (The "localhost" is ignored — connection goes through Unix socket,
     *       but libcurl requires a valid URL format)
     *   3. Set CURLOPT_WRITEFUNCTION to write_callback
     *   4. Set CURLOPT_WRITEDATA to &response_body
     *   5. Set CURLOPT_HTTPGET to 1L (ensure GET method)
     *   6. Call curl_easy_perform(curl_handle_)
     *   7. If result != CURLE_OK:
     *      → Throw DockerApiError(curl_easy_strerror(result))
     *   8. Get HTTP response code via curl_easy_getinfo(CURLINFO_RESPONSE_CODE)
     *   9. If response_code != 200:
     *      → Throw DockerApiError("HTTP " + to_string(response_code), response_code)
     *  10. Return response_body
     */
    std::string http_get(const std::string& endpoint);

    /**
     * Check if the circuit breaker allows a request to proceed.
     *
     * Implementation:
     *   switch (circuit_state_):
     *     case CLOSED:    return true  (always allow)
     *     case OPEN:
     *       elapsed = now() - circuit_open_time_
     *       if elapsed >= CIRCUIT_RECOVERY_SECONDS:
     *         circuit_state_ = HALF_OPEN
     *         return true  (allow one probe request)
     *       else:
     *         return false  (still in recovery period)
     *     case HALF_OPEN:  return true  (the probe request)
     */
    bool should_attempt_request();

    /**
     * Record a successful Docker API call.
     * Resets circuit breaker to CLOSED and clears failure counter.
     *
     * Implementation:
     *   circuit_state_ = CLOSED
     *   consecutive_failures_ = 0
     */
    void record_success();

    /**
     * Record a failed Docker API call.
     * Increments failure counter and trips circuit if threshold reached.
     *
     * Implementation:
     *   consecutive_failures_++
     *   if consecutive_failures_ >= CIRCUIT_FAILURE_THRESHOLD:
     *     circuit_state_ = OPEN
     *     circuit_open_time_ = steady_clock::now()
     *     // Log: "Circuit breaker TRIPPED — Docker daemon unresponsive"
     */
    void record_failure();

    /**
     * Clean a Docker container name by stripping the leading '/'.
     *
     * Docker API returns container names as "/container_name".
     * This function strips the leading slash for clean display.
     *
     * Implementation:
     *   if (!raw_name.empty() && raw_name[0] == '/'):
     *     return raw_name.substr(1)
     *   return raw_name
     */
    std::string clean_container_name(const std::string& raw_name);

    /**
     * Case-insensitive substring check.
     *
     * @return true if `needle` is a case-insensitive substring of `haystack`
     *
     * Implementation:
     *   Convert both strings to lowercase using std::transform + ::tolower
     *   Return haystack_lower.find(needle_lower) != std::string::npos
     */
    bool contains_case_insensitive(const std::string& haystack, const std::string& needle);

    /**
     * libcurl write callback — appends received data to a string.
     *
     * This is a static function because libcurl requires a C-style function pointer.
     * The `data` parameter is set via CURLOPT_WRITEDATA to point to our response string.
     *
     * Implementation:
     *   data->append(ptr, size * nmemb)
     *   return size * nmemb  (tells libcurl we consumed all bytes)
     */
    static size_t write_callback(char* ptr, size_t size, size_t nmemb, std::string* data);
};
```

---

## 2.2 — Implementation File

**File:** [docker_client.cpp](file:///c:/Github/Pulse/Pulse/agents/src/docker_client.cpp)

### 2.2.1 — Complete Implementation (Pseudocode-Level Detail)

```
// ═══════════════════════════════════════════════════════════════════
// INCLUDES
// ═══════════════════════════════════════════════════════════════════
#include "docker_client.h"
#include <nlohmann/json.hpp>
#include <algorithm>        // std::transform
#include <cctype>           // ::tolower
#include <stdexcept>

using json = nlohmann::json;

// ═══════════════════════════════════════════════════════════════════
// CONSTRUCTOR
// ═══════════════════════════════════════════════════════════════════

DockerClient::DockerClient(const std::string& socket_path)
    : socket_path_(socket_path)
    , curl_handle_(nullptr)
    , last_container_count_(0)
    , circuit_state_(CircuitState::CLOSED)
    , consecutive_failures_(0)
    , circuit_open_time_()
{
    // Step 1: Initialize libcurl globally (safe to call multiple times)
    curl_global_init(CURL_GLOBAL_DEFAULT);

    // Step 2: Create a CURL easy handle
    curl_handle_ = curl_easy_init();
    if (!curl_handle_) {
        throw DockerApiError("Failed to initialize libcurl handle");
    }

    // Step 3: Configure for Unix Domain Socket communication
    curl_easy_setopt(curl_handle_, CURLOPT_UNIX_SOCKET_PATH, socket_path_.c_str());

    // Step 4: Set timeouts
    curl_easy_setopt(curl_handle_, CURLOPT_TIMEOUT, 5L);        // 5 second total timeout
    curl_easy_setopt(curl_handle_, CURLOPT_CONNECTTIMEOUT, 3L); // 3 second connect timeout

    // Step 5: Required for thread safety (even though we're single-threaded)
    curl_easy_setopt(curl_handle_, CURLOPT_NOSIGNAL, 1L);

    // Step 6: Disable SSL verification (Unix socket doesn't use SSL)
    curl_easy_setopt(curl_handle_, CURLOPT_SSL_VERIFYPEER, 0L);
}

// ═══════════════════════════════════════════════════════════════════
// DESTRUCTOR
// ═══════════════════════════════════════════════════════════════════

DockerClient::~DockerClient() {
    if (curl_handle_) {
        curl_easy_cleanup(curl_handle_);
        curl_handle_ = nullptr;
    }
    // Note: Do NOT call curl_global_cleanup() here — it's process-wide
    // and should only be called once at program exit.
}

// ═══════════════════════════════════════════════════════════════════
// MOVE SEMANTICS
// ═══════════════════════════════════════════════════════════════════

DockerClient::DockerClient(DockerClient&& other) noexcept
    : socket_path_(std::move(other.socket_path_))
    , curl_handle_(other.curl_handle_)
    , last_container_count_(other.last_container_count_)
    , circuit_state_(other.circuit_state_)
    , consecutive_failures_(other.consecutive_failures_)
    , circuit_open_time_(other.circuit_open_time_)
{
    other.curl_handle_ = nullptr;  // Prevent double-free
}

DockerClient& DockerClient::operator=(DockerClient&& other) noexcept {
    if (this != &other) {
        // Clean up existing handle
        if (curl_handle_) {
            curl_easy_cleanup(curl_handle_);
        }
        // Transfer ownership
        socket_path_ = std::move(other.socket_path_);
        curl_handle_ = other.curl_handle_;
        last_container_count_ = other.last_container_count_;
        circuit_state_ = other.circuit_state_;
        consecutive_failures_ = other.consecutive_failures_;
        circuit_open_time_ = other.circuit_open_time_;
        other.curl_handle_ = nullptr;
    }
    return *this;
}

// ═══════════════════════════════════════════════════════════════════
// list_containers
// ═══════════════════════════════════════════════════════════════════

std::vector<ContainerInfo> DockerClient::list_containers(
    const std::vector<std::string>& exclude_names,
    const std::string& exclude_label_key,
    const std::string& exclude_label_value)
{
    std::vector<ContainerInfo> result;

    // Circuit breaker check
    if (!should_attempt_request()) {
        // Circuit is OPEN — skip this poll entirely
        return result;
    }

    try {
        // Step 1: Fetch list of running containers from Docker API
        std::string response = http_get(
            "/containers/json?filters=%7B%22status%22%3A%5B%22running%22%5D%7D"
            // URL-encoded: {"status":["running"]}
        );

        // Step 2: Parse JSON response
        json containers_json = json::parse(response);

        // Step 3: Iterate and filter
        for (const auto& container : containers_json) {
            ContainerInfo info;

            // Extract fields
            info.id = container.value("Id", "");
            info.short_id = info.id.substr(0, 12);

            // Names is a JSON array, take first element
            if (container.contains("Names") && !container["Names"].empty()) {
                info.name = clean_container_name(
                    container["Names"][0].get<std::string>()
                );
            }

            info.image = container.value("Image", "");

            // Extract labels
            if (container.contains("Labels") && container["Labels"].is_object()) {
                for (auto& [key, value] : container["Labels"].items()) {
                    info.labels[key] = value.get<std::string>();
                }
            }

            // ── EXCLUSION FILTER ──

            // Check 1: Name-based exclusion
            bool excluded = false;
            for (const auto& exclude_name : exclude_names) {
                if (contains_case_insensitive(info.name, exclude_name)) {
                    excluded = true;
                    break;
                }
            }

            // Check 2: Label-based exclusion
            if (!excluded && !exclude_label_key.empty()) {
                auto it = info.labels.find(exclude_label_key);
                if (it != info.labels.end() && it->second == exclude_label_value) {
                    excluded = true;
                }
            }

            if (!excluded) {
                result.push_back(std::move(info));
            }
        }

        // Record success for circuit breaker
        record_success();
        last_container_count_ = result.size();

    } catch (const json::parse_error& e) {
        record_failure();
        // Log: "Failed to parse Docker container list: " + e.what()
    } catch (const DockerApiError& e) {
        record_failure();
        // Log: "Docker API error listing containers: " + e.what()
    } catch (const std::exception& e) {
        record_failure();
        // Log: "Unexpected error listing containers: " + e.what()
    }

    return result;
}

// ═══════════════════════════════════════════════════════════════════
// get_container_stats
// ═══════════════════════════════════════════════════════════════════

std::string DockerClient::get_container_stats(const std::string& container_id) {
    // Circuit breaker check
    if (!should_attempt_request()) {
        throw DockerApiError("Circuit breaker OPEN — Docker daemon unavailable", 0);
    }

    try {
        std::string endpoint = "/containers/" + container_id + "/stats?stream=false";
        std::string response = http_get(endpoint);
        record_success();
        return response;

    } catch (const DockerApiError& e) {
        // HTTP 404 = container removed mid-poll — NOT a daemon failure
        if (e.http_status_code == 404) {
            // Don't trip circuit breaker for vanished containers
            throw;  // Re-throw for caller to handle (skip this container)
        }
        // All other errors indicate Docker daemon problems
        record_failure();
        throw;
    }
}

// ═══════════════════════════════════════════════════════════════════
// http_get
// ═══════════════════════════════════════════════════════════════════

std::string DockerClient::http_get(const std::string& endpoint) {
    std::string response_body;

    // The hostname is ignored for Unix socket connections,
    // but libcurl requires a valid URL format
    std::string url = "http://localhost" + endpoint;

    curl_easy_setopt(curl_handle_, CURLOPT_URL, url.c_str());
    curl_easy_setopt(curl_handle_, CURLOPT_WRITEFUNCTION, write_callback);
    curl_easy_setopt(curl_handle_, CURLOPT_WRITEDATA, &response_body);
    curl_easy_setopt(curl_handle_, CURLOPT_HTTPGET, 1L);

    CURLcode res = curl_easy_perform(curl_handle_);

    if (res != CURLE_OK) {
        throw DockerApiError(
            std::string("CURL error: ") + curl_easy_strerror(res), 0
        );
    }

    long http_code = 0;
    curl_easy_getinfo(curl_handle_, CURLINFO_RESPONSE_CODE, &http_code);

    if (http_code != 200) {
        throw DockerApiError(
            "Docker API returned HTTP " + std::to_string(http_code),
            static_cast<int>(http_code)
        );
    }

    return response_body;
}

// ═══════════════════════════════════════════════════════════════════
// Circuit Breaker Methods
// ═══════════════════════════════════════════════════════════════════

bool DockerClient::should_attempt_request() {
    switch (circuit_state_) {
        case CircuitState::CLOSED:
            return true;

        case CircuitState::OPEN: {
            auto elapsed = std::chrono::steady_clock::now() - circuit_open_time_;
            auto elapsed_sec = std::chrono::duration_cast<std::chrono::seconds>(elapsed).count();
            if (elapsed_sec >= CIRCUIT_RECOVERY_SECONDS) {
                circuit_state_ = CircuitState::HALF_OPEN;
                return true;  // Allow one probe request
            }
            return false;  // Still in recovery period
        }

        case CircuitState::HALF_OPEN:
            return true;  // Allow the probe request

        default:
            return true;
    }
}

void DockerClient::record_success() {
    circuit_state_ = CircuitState::CLOSED;
    consecutive_failures_ = 0;
}

void DockerClient::record_failure() {
    consecutive_failures_++;
    if (consecutive_failures_ >= CIRCUIT_FAILURE_THRESHOLD) {
        circuit_state_ = CircuitState::OPEN;
        circuit_open_time_ = std::chrono::steady_clock::now();
        // Logger::instance().warn("Circuit breaker TRIPPED", {
        //     {"consecutive_failures", consecutive_failures_},
        //     {"recovery_seconds", CIRCUIT_RECOVERY_SECONDS}
        // });
    }
}

// ═══════════════════════════════════════════════════════════════════
// Utility Methods
// ═══════════════════════════════════════════════════════════════════

CircuitState DockerClient::get_circuit_state() const {
    return circuit_state_;
}

size_t DockerClient::get_last_container_count() const {
    return last_container_count_;
}

std::string DockerClient::clean_container_name(const std::string& raw_name) {
    if (!raw_name.empty() && raw_name[0] == '/') {
        return raw_name.substr(1);
    }
    return raw_name;
}

bool DockerClient::contains_case_insensitive(
    const std::string& haystack, const std::string& needle)
{
    if (needle.empty()) return false;
    if (needle.size() > haystack.size()) return false;

    std::string haystack_lower = haystack;
    std::string needle_lower = needle;

    std::transform(haystack_lower.begin(), haystack_lower.end(),
                   haystack_lower.begin(), ::tolower);
    std::transform(needle_lower.begin(), needle_lower.end(),
                   needle_lower.begin(), ::tolower);

    return haystack_lower.find(needle_lower) != std::string::npos;
}

size_t DockerClient::write_callback(
    char* ptr, size_t size, size_t nmemb, std::string* data)
{
    size_t total = size * nmemb;
    data->append(ptr, total);
    return total;
}
```

---

## Phase 2 — Verification Checklist

```bash
# Step 1: Create a minimal test main.cpp to verify DockerClient works
# (This is a temporary test — will be replaced by the real main.cpp in Phase 5)

cat > agents/src/test_docker_client.cpp << 'EOF'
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
EOF

# Step 2: Build and run inside Docker
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock:ro \
    -v $(pwd)/agents:/build \
    -w /build gcc:13-bookworm \
    bash -c "apt-get update && apt-get install -y cmake pkg-config libcurl4-openssl-dev libhiredis-dev git && \
             cmake -B build && cmake --build build && \
             ./build/pulse-agent"

# Expected output:
# DockerClient initialized successfully
# Found 2 monitored containers:
#   - pulse-test-web (a1b2c3d4e5f6) [nginx:alpine]
#     Stats JSON size: 4523 bytes
#   - pulse-test-api (f6e5d4c3b2a1) [test-workloads/api]
#     Stats JSON size: 4891 bytes
# Circuit state: CLOSED
```

---

# Phase 3: C++ Agent — Metric Parser Module

**Objective:** Build the module that takes raw Docker stats JSON and extracts clean, normalized metrics. After this phase, you will have a tested parser that handles all the Docker stats API quirks (cumulative CPU counters, per-interface network stats, optional fields).

**Deliverables:**
- `agents/include/metric_parser.h` — Struct and class declarations
- `agents/src/metric_parser.cpp` — Full implementation with all edge case handling

**Dependencies:** Phase 2 (provides raw JSON input for parsing)

**Estimated time:** 3-5 hours

---

## 3.1 — Header File

**File:** [metric_parser.h](file:///c:/Github/Pulse/Pulse/agents/include/metric_parser.h)

### 3.1.1 — Complete Header

```cpp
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
     * Implementation:
     *   1. Parse raw_json using nlohmann::json::parse()
     *   2. Create ContainerMetrics struct
     *   3. Set container_id, container_name, collection_duration_ms
     *   4. Set timestamp via generate_timestamp()
     *   5. Set cpu_usage_pct via calculate_cpu_percent(stats_json)
     *   6. Extract memory:
     *      a. memory_usage_mb = stats["memory_stats"]["usage"] / (1024.0 * 1024.0)
     *      b. memory_limit_mb = stats["memory_stats"]["limit"] / (1024.0 * 1024.0)
     *      c. If memory_limit_mb == 0 or > 1_000_000 (no limit): set memory_usage_pct = 0.0
     *         Else: memory_usage_pct = (memory_usage_mb / memory_limit_mb) * 100.0
     *   7. Extract disk I/O via extract_disk_io(stats["blkio_stats"])
     *   8. Extract network via aggregate_network_bytes(stats["networks"])
     *   9. Extract packet drops via aggregate_packet_drops(stats["networks"])
     *  10. Extract pids_current from stats["pids_stats"]["current"] (default 0)
     *  11. Set tcp_connections = 0 (Docker stats API doesn't provide this directly;
     *          it will be computed from /proc/net/tcp if needed in future)
     *  12. Return ContainerMetrics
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
     * @param metrics  The ContainerMetrics to validate
     * @return true if all values are within sane ranges
     *
     * Validation rules:
     *   - cpu_usage_pct:    >= 0.0 AND <= 10000.0 (100 cores * 100%)
     *   - memory_usage_mb:  >= 0.0 AND <= 1000000.0 (1 TB)
     *   - memory_limit_mb:  >= 0.0
     *   - memory_usage_pct: >= 0.0 AND <= 100.0
     *   - All byte counters: >= 0 (unsigned, so always true, but check for overflow)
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
     * Docker stats API returns CUMULATIVE nanosecond counters:
     *   cpu_stats.cpu_usage.total_usage        — total CPU time in nanoseconds
     *   precpu_stats.cpu_usage.total_usage      — previous reading
     *   cpu_stats.system_cpu_usage              — total system CPU time
     *   precpu_stats.system_cpu_usage           — previous system reading
     *   cpu_stats.online_cpus                   — number of available CPU cores
     *
     * Formula:
     *   cpu_delta    = total_usage - prev_total_usage
     *   system_delta = system_cpu  - prev_system_cpu
     *   cpu_percent  = (cpu_delta / system_delta) * online_cpus * 100.0
     *
     * Edge cases:
     *   - system_delta == 0 → return 0.0 (no time has passed)
     *   - cpu_delta < 0 → return 0.0 (counter overflow, extremely rare)
     *   - online_cpus missing → fallback to percpu_usage array length
     *   - percpu_usage also missing → default to 1 core
     *
     * @param stats  The full Docker stats JSON object
     * @return CPU usage percentage (0.0 to N*100.0)
     */
    double calculate_cpu_percent(const nlohmann::json& stats);

    /**
     * Aggregate network bytes across all interfaces.
     *
     * Docker stats API structure:
     *   "networks": {
     *     "eth0": { "rx_bytes": 123, "tx_bytes": 456, ... },
     *     "eth1": { "rx_bytes": 789, "tx_bytes": 012, ... }
     *   }
     *
     * This function sums rx_bytes and tx_bytes across ALL interfaces.
     *
     * @param networks  The "networks" JSON object from Docker stats
     * @return Pair of (total_rx_bytes, total_tx_bytes)
     *
     * Edge cases:
     *   - "networks" key missing → return (0, 0)
     *   - "networks" is null → return (0, 0)
     *   - Individual interface missing rx_bytes/tx_bytes → treat as 0
     */
    std::pair<uint64_t, uint64_t> aggregate_network_bytes(const nlohmann::json& networks);

    /**
     * Aggregate packet drops across all network interfaces.
     *
     * Sums "rx_dropped" + "tx_dropped" across all interfaces.
     *
     * @param networks  The "networks" JSON object from Docker stats
     * @return Total packet drops (rx_dropped + tx_dropped for all interfaces)
     *
     * Edge cases:
     *   - "networks" key missing → return 0
     *   - Individual interface missing drop fields → treat as 0
     */
    int aggregate_packet_drops(const nlohmann::json& networks);

    /**
     * Extract disk I/O bytes from blkio_stats.
     *
     * Docker stats API structure:
     *   "blkio_stats": {
     *     "io_service_bytes_recursive": [
     *       { "major": 8, "minor": 0, "op": "read", "value": 1234 },
     *       { "major": 8, "minor": 0, "op": "write", "value": 5678 },
     *       { "major": 8, "minor": 0, "op": "sync", "value": 9012 },
     *       { "major": 8, "minor": 0, "op": "async", "value": 3456 },
     *       { "major": 8, "minor": 0, "op": "total", "value": 7890 }
     *     ]
     *   }
     *
     * We extract only "read" and "write" operations, summing across all devices.
     * The "op" field comparison is CASE-INSENSITIVE (some Docker versions use
     * "Read"/"Write" instead of "read"/"write").
     *
     * @param blkio_stats  The "blkio_stats" JSON object from Docker stats
     * @return Pair of (total_read_bytes, total_write_bytes)
     *
     * Edge cases:
     *   - "blkio_stats" missing → return (0, 0)
     *   - "io_service_bytes_recursive" is null or empty → return (0, 0)
     *   - "io_service_bytes_recursive" is not an array → return (0, 0)
     *   - Entry missing "op" or "value" fields → skip that entry
     */
    std::pair<uint64_t, uint64_t> extract_disk_io(const nlohmann::json& blkio_stats);

    /**
     * Generate ISO 8601 timestamp with millisecond precision.
     *
     * Format: "2026-08-15T01:15:03.412Z"
     *
     * Implementation:
     *   1. Get current time: auto now = system_clock::now()
     *   2. Convert to time_t for strftime: time_t tt = system_clock::to_time_t(now)
     *   3. Format date/time: strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%S", gmtime(&tt))
     *   4. Extract milliseconds: auto ms = duration_cast<milliseconds>(
     *          now.time_since_epoch()) % 1000
     *   5. Append ".412Z" format: snprintf(result, ..., "%s.%03dZ", buf, ms.count())
     *   6. Return std::string(result)
     *
     * Always uses UTC (gmtime, not localtime) — critical for cross-timezone consistency.
     */
    std::string generate_timestamp();
};
```

---

## 3.2 — Implementation File

**File:** [metric_parser.cpp](file:///c:/Github/Pulse/Pulse/agents/src/metric_parser.cpp)

### 3.2.1 — Complete Implementation Detail

```
// ═══════════════════════════════════════════════════════════════════
// INCLUDES
// ═══════════════════════════════════════════════════════════════════
#include "metric_parser.h"
#include <chrono>
#include <ctime>
#include <cstdio>       // snprintf
#include <algorithm>    // std::transform
#include <cctype>       // ::tolower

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

    // Parse JSON — may throw json::parse_error
    json stats = json::parse(raw_json);

    // Identity
    metrics.container_id = container_id;
    metrics.container_name = container_name;
    metrics.collection_duration_ms = collection_duration_ms;

    // Timestamp (generated client-side, always UTC)
    metrics.timestamp = generate_timestamp();

    // CPU
    metrics.cpu_usage_pct = calculate_cpu_percent(stats);

    // Memory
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

    // Disk I/O
    if (stats.contains("blkio_stats")) {
        auto [read_bytes, write_bytes] = extract_disk_io(stats["blkio_stats"]);
        metrics.disk_read_bytes = read_bytes;
        metrics.disk_write_bytes = write_bytes;
    } else {
        metrics.disk_read_bytes = 0;
        metrics.disk_write_bytes = 0;
    }

    // Network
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

    // TCP connections — not directly available from Docker stats API
    // Would require reading /proc/net/tcp inside the container
    // Set to 0 for now — feature pipeline handles this
    metrics.tcp_connections = 0;

    // PIDs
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
    // Extract current and previous CPU usage counters
    // Docker provides both in a single stats response (with stream=false)

    uint64_t cpu_total = 0;
    uint64_t precpu_total = 0;
    uint64_t system_cpu = 0;
    uint64_t presystem_cpu = 0;
    int online_cpus = 1;

    // Current reading
    if (stats.contains("cpu_stats")) {
        const auto& cs = stats["cpu_stats"];

        if (cs.contains("cpu_usage") && cs["cpu_usage"].contains("total_usage")) {
            cpu_total = cs["cpu_usage"]["total_usage"].get<uint64_t>();
        }

        system_cpu = cs.value("system_cpu_usage", static_cast<uint64_t>(0));

        // Online CPUs
        if (cs.contains("online_cpus") && cs["online_cpus"].is_number()) {
            online_cpus = cs["online_cpus"].get<int>();
        } else if (cs.contains("cpu_usage") && cs["cpu_usage"].contains("percpu_usage")
                   && cs["cpu_usage"]["percpu_usage"].is_array()) {
            online_cpus = static_cast<int>(cs["cpu_usage"]["percpu_usage"].size());
        }
        // Final fallback: online_cpus stays at 1
    }

    // Previous reading
    if (stats.contains("precpu_stats")) {
        const auto& pcs = stats["precpu_stats"];

        if (pcs.contains("cpu_usage") && pcs["cpu_usage"].contains("total_usage")) {
            precpu_total = pcs["cpu_usage"]["total_usage"].get<uint64_t>();
        }

        presystem_cpu = pcs.value("system_cpu_usage", static_cast<uint64_t>(0));
    }

    // Compute deltas
    double cpu_delta = static_cast<double>(cpu_total) - static_cast<double>(precpu_total);
    double system_delta = static_cast<double>(system_cpu) - static_cast<double>(presystem_cpu);

    // Edge cases
    if (system_delta <= 0.0) return 0.0;  // No time has passed (or overflow)
    if (cpu_delta < 0.0) return 0.0;       // Counter overflow (extremely rare)
    if (online_cpus <= 0) online_cpus = 1; // Safety fallback

    // Formula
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
    uint64_t total_read = 0;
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

        // Case-insensitive comparison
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

    // Extract milliseconds
    auto ms = duration_cast<milliseconds>(now.time_since_epoch()) % 1000;

    // Format: 2026-08-15T01:15:03
    char date_buf[32];
    std::strftime(date_buf, sizeof(date_buf), "%Y-%m-%dT%H:%M:%S", std::gmtime(&time_t_now));

    // Append milliseconds and UTC indicator: .412Z
    char result[40];
    std::snprintf(result, sizeof(result), "%s.%03dZ", date_buf, static_cast<int>(ms.count()));

    return std::string(result);
}
```

---

## Phase 3 — Verification Checklist

```bash
# Add a test that parses a real Docker stats JSON response
# Capture a real stats response:
docker exec pulse-test-web cat /dev/null  # Just ensure container is running
curl --unix-socket /var/run/docker.sock \
    "http://localhost/containers/pulse-test-web/stats?stream=false" \
    > /tmp/test_stats.json

# Verify the JSON is valid and contains expected fields
python3 -c "
import json
with open('/tmp/test_stats.json') as f:
    data = json.load(f)
    print('CPU total_usage:', data['cpu_stats']['cpu_usage']['total_usage'])
    print('Memory usage:', data['memory_stats']['usage'])
    print('Networks:', list(data.get('networks', {}).keys()))
    print('PIDs:', data.get('pids_stats', {}).get('current', 'N/A'))
"

# Build and run a test that exercises MetricParser with the captured JSON
# (Extend the test_docker_client.cpp from Phase 2 to also parse metrics)
```

---

# Phase 4: C++ Agent — Redis Publisher Module

**Objective:** Build the module that serializes metrics into JSON and publishes them to Redis Pub/Sub, with a bounded ring buffer for surviving short Redis outages. After this phase, you will be able to see live telemetry flowing through Redis.

**Deliverables:**
- `agents/include/redis_publisher.h` — Class declaration with buffering
- `agents/src/redis_publisher.cpp` — Full implementation

**Dependencies:** Phase 3 (provides `ContainerMetrics` structs to serialize)

**Estimated time:** 3-4 hours

---

## 4.1 — Header File

**File:** [redis_publisher.h](file:///c:/Github/Pulse/Pulse/agents/include/redis_publisher.h)

### 4.1.1 — Complete Header

```cpp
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
 * - Automatic reconnection with exponential backoff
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
     * Implementation:
     *   1. Store all parameters
     *   2. Set channel_ = "pulse:telemetry:" + pipeline_id
     *   3. Set context_ = nullptr (not connected yet)
     *   4. Initialize counters to 0
     *   5. Set backoff_ms_ = INITIAL_BACKOFF_MS (100)
     *   6. If host_hostname is empty, resolve via gethostname() syscall
     */
    RedisPublisher(const std::string& host,
                   int port,
                   const std::string& pipeline_id,
                   const std::string& agent_version = "1.0.0",
                   const std::string& host_hostname = "");

    /**
     * Destructor — disconnects from Redis and logs final stats.
     *
     * Implementation:
     *   1. Log INFO: "Redis publisher shutting down", with published_count, dropped_count, buffer_size
     *   2. If context_ != nullptr, call redisFree(context_)
     *   3. Set context_ = nullptr
     */
    ~RedisPublisher();

    // ── Copy/Move semantics ──
    RedisPublisher(const RedisPublisher&) = delete;
    RedisPublisher& operator=(const RedisPublisher&) = delete;

    /**
     * Establish initial connection to Redis.
     *
     * @return true if connected successfully, false otherwise
     *
     * Implementation:
     *   1. If already connected (context_ != nullptr && context_->err == 0), return true
     *   2. If context_ exists but has error, call redisFree(context_), set to nullptr
     *   3. Create timeval: {1, 500000} (1.5 seconds total timeout)
     *   4. Call redisConnectWithTimeout(host_.c_str(), port_, timeout)
     *   5. If context_ == nullptr: log ERROR, return false
     *   6. If context_->err != 0: log ERROR with context_->errstr, return false
     *   7. Log INFO: "Connected to Redis at host:port"
     *   8. Reset backoff: backoff_ms_ = INITIAL_BACKOFF_MS
     *   9. Return true
     */
    bool connect();

    /**
     * Publish a metric payload to Redis Pub/Sub.
     *
     * This is the main API. It serializes the metrics, attempts to publish,
     * and buffers on failure. On successful reconnection, it drains the buffer.
     *
     * @param metrics  The ContainerMetrics to serialize and publish
     * @return true if published immediately, false if buffered or dropped
     *
     * Implementation:
     *   1. Serialize metrics to JSON string via serialize(metrics)
     *   2. Call ensure_connected()
     *   3. If connected:
     *      a. Try publish_raw(json_payload)
     *      b. If success:
     *         → Call drain_buffer() (replay any buffered payloads)
     *         → Return true
     *      c. If failure:
     *         → Fall through to buffer logic
     *   4. If not connected or publish failed:
     *      a. Push json_payload to back of publish_buffer_
     *      b. If publish_buffer_.size() > MAX_BUFFER_SIZE:
     *         → Pop front (oldest payload)
     *         → Increment dropped_count_
     *         → Log WARN: "Buffer full — dropped oldest payload"
     *      c. Return false
     */
    bool publish(const ContainerMetrics& metrics);

    /**
     * Check if currently connected to Redis.
     * @return true if context_ is non-null and has no error
     */
    bool is_connected() const;

    /**
     * Get current number of buffered (unsent) payloads.
     * Used by main.cpp for health monitoring in cycle summaries.
     */
    size_t get_buffer_size() const;

    /**
     * Get total number of successfully published payloads since startup.
     */
    uint64_t get_published_count() const;

    /**
     * Get total number of dropped payloads (buffer overflow) since startup.
     */
    uint64_t get_dropped_count() const;

private:
    // ── Configuration ──
    std::string host_;
    int port_;
    std::string pipeline_id_;
    std::string agent_version_;
    std::string host_hostname_;
    std::string channel_;           // "pulse:telemetry:{pipeline_id}"

    // ── Connection ──
    redisContext* context_;

    // ── Publish Buffer ──
    static constexpr size_t MAX_BUFFER_SIZE = 100;
    std::deque<std::string> publish_buffer_;

    // ── Statistics ──
    uint64_t published_count_;
    uint64_t dropped_count_;

    // ── Reconnection Backoff ──
    int backoff_ms_;
    std::chrono::steady_clock::time_point last_connect_attempt_;
    static constexpr int INITIAL_BACKOFF_MS = 100;
    static constexpr int MAX_BACKOFF_MS = 5000;

    /**
     * Serialize ContainerMetrics to a JSON string with enrichment.
     *
     * Produces the v2 enriched payload format:
     * {
     *   "pipeline_id": "...",
     *   "container_id": "...",
     *   "container_name": "...",
     *   "timestamp": "...",
     *   "agent_version": "...",
     *   "host_hostname": "...",
     *   "collection_duration_ms": N,
     *   "metrics": {
     *     "cpu_usage_pct": ...,
     *     "memory_usage_mb": ...,
     *     "memory_limit_mb": ...,
     *     "memory_usage_pct": ...,
     *     "disk_read_bytes": ...,
     *     "disk_write_bytes": ...,
     *     "network_rx_bytes": ...,
     *     "network_tx_bytes": ...,
     *     "tcp_connections": ...,
     *     "packet_drops": ...,
     *     "pids_current": ...
     *   }
     * }
     *
     * Uses nlohmann::json for construction, then dumps to compact string (no indentation).
     */
    std::string serialize(const ContainerMetrics& metrics);

    /**
     * Ensure Redis connection is active, reconnecting if needed.
     *
     * Implements exponential backoff to avoid hammering a down Redis:
     *   - First retry: 100ms delay
     *   - Second retry: 200ms
     *   - Third: 400ms
     *   - ... up to max 5000ms (5 seconds)
     *
     * IMPORTANT: This function is NON-BLOCKING. It checks if enough time
     * has elapsed since the last attempt. If not, it returns false immediately
     * without sleeping. This ensures the polling loop is never blocked by
     * Redis reconnection attempts.
     *
     * Implementation:
     *   1. If already connected: return true
     *   2. Check if enough time has elapsed since last_connect_attempt_:
     *      elapsed = now() - last_connect_attempt_
     *      if elapsed < backoff_ms_: return false (too soon to retry)
     *   3. Update last_connect_attempt_ = now()
     *   4. Call connect()
     *   5. If success: return true
     *   6. If failure:
     *      backoff_ms_ = min(backoff_ms_ * 2, MAX_BACKOFF_MS)
     *      Log WARN: "Redis reconnect failed, next attempt in {backoff_ms_}ms"
     *      return false
     */
    bool ensure_connected();

    /**
     * Drain the buffer by publishing all buffered payloads in order.
     *
     * Called after a successful publish when the buffer is non-empty.
     * This replays missed telemetry data that was collected during a Redis outage.
     *
     * Implementation:
     *   int drained = 0
     *   while (!publish_buffer_.empty()):
     *     json_payload = publish_buffer_.front()
     *     if publish_raw(json_payload):
     *       publish_buffer_.pop_front()
     *       drained++
     *     else:
     *       // Redis went down again mid-drain
     *       break
     *   if drained > 0:
     *     Log INFO: "Drained {drained} buffered payloads"
     */
    void drain_buffer();

    /**
     * Attempt to publish a single JSON string to the Redis channel.
     *
     * @param json_payload  The serialized JSON string
     * @return true on success, false on failure
     *
     * Implementation:
     *   1. If not connected: return false
     *   2. reply = (redisReply*)redisCommand(context_,
     *        "PUBLISH %s %b", channel_.c_str(), json_payload.data(), json_payload.size())
     *      Using %b (binary-safe) instead of %s to handle any JSON content
     *   3. If reply == nullptr:
     *      → Redis connection lost during command
     *      → Set context_->err (hiredis does this automatically)
     *      → Return false
     *   4. If reply->type == REDIS_REPLY_ERROR:
     *      → Log ERROR: reply->str
     *      → freeReplyObject(reply)
     *      → Return false
     *   5. freeReplyObject(reply)
     *   6. Increment published_count_
     *   7. Return true
     */
    bool publish_raw(const std::string& json_payload);
};
```

---

## 4.2 — Implementation File

**File:** [redis_publisher.cpp](file:///c:/Github/Pulse/Pulse/agents/src/redis_publisher.cpp)

The complete implementation follows the specifications in the header documentation above. Key implementation notes:

### 4.2.1 — Hostname Resolution

```cpp
// In the constructor, if host_hostname is empty:
#ifdef _WIN32
    char hostname[256];
    DWORD size = sizeof(hostname);
    GetComputerNameA(hostname, &size);
    host_hostname_ = std::string(hostname);
#else
    char hostname[256];
    if (gethostname(hostname, sizeof(hostname)) == 0) {
        host_hostname_ = std::string(hostname);
    } else {
        host_hostname_ = "unknown";
    }
#endif
```

### 4.2.2 — JSON Serialization

```cpp
std::string RedisPublisher::serialize(const ContainerMetrics& metrics) {
    nlohmann::json payload;

    // Top-level fields
    payload["pipeline_id"] = pipeline_id_;
    payload["container_id"] = metrics.container_id;
    payload["container_name"] = metrics.container_name;
    payload["timestamp"] = metrics.timestamp;
    payload["agent_version"] = agent_version_;
    payload["host_hostname"] = host_hostname_;
    payload["collection_duration_ms"] = metrics.collection_duration_ms;

    // Nested metrics object
    nlohmann::json metrics_obj;
    metrics_obj["cpu_usage_pct"] = metrics.cpu_usage_pct;
    metrics_obj["memory_usage_mb"] = metrics.memory_usage_mb;
    metrics_obj["memory_limit_mb"] = metrics.memory_limit_mb;
    metrics_obj["memory_usage_pct"] = metrics.memory_usage_pct;
    metrics_obj["disk_read_bytes"] = metrics.disk_read_bytes;
    metrics_obj["disk_write_bytes"] = metrics.disk_write_bytes;
    metrics_obj["network_rx_bytes"] = metrics.network_rx_bytes;
    metrics_obj["network_tx_bytes"] = metrics.network_tx_bytes;
    metrics_obj["tcp_connections"] = metrics.tcp_connections;
    metrics_obj["packet_drops"] = metrics.packet_drops;
    metrics_obj["pids_current"] = metrics.pids_current;

    payload["metrics"] = metrics_obj;

    // Compact serialization (no indentation) for minimal payload size
    return payload.dump();
}
```

### 4.2.3 — Non-Blocking Backoff

The `ensure_connected()` implementation is **critical** for maintaining the 3-second polling cadence. It MUST be non-blocking:

```cpp
bool RedisPublisher::ensure_connected() {
    if (is_connected()) return true;

    auto now = std::chrono::steady_clock::now();
    auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
        now - last_connect_attempt_
    ).count();

    // Not enough time has passed since last attempt — skip
    if (elapsed < backoff_ms_) {
        return false;
    }

    // Attempt reconnection
    last_connect_attempt_ = now;
    bool success = connect();

    if (!success) {
        // Increase backoff for next attempt
        backoff_ms_ = std::min(backoff_ms_ * 2, MAX_BACKOFF_MS);
    }

    return success;
}
```

---

## Phase 4 — Verification Checklist

```bash
# Step 1: Ensure Redis is running (from Phase 1)
docker exec pulse-redis redis-cli ping
# Expected: PONG

# Step 2: Open a Redis subscriber in one terminal
docker exec -it pulse-redis redis-cli SUBSCRIBE "pulse:telemetry:dev-local"

# Step 3: Build and run the agent (with all modules now compiled)
cd c:\Github\Pulse\Pulse\infrastructure
docker compose build pulse-agent
docker compose up pulse-agent

# Step 4: In the subscriber terminal, you should see JSON payloads every ~3 seconds:
# 1) "subscribe"
# 2) "pulse:telemetry:dev-local"
# 3) (integer) 1
# 1) "message"
# 2) "pulse:telemetry:dev-local"
# 3) "{\"pipeline_id\":\"dev-local\",\"container_id\":\"...\",\"metrics\":{...}}"

# Step 5: Verify payload schema
docker exec pulse-redis redis-cli SUBSCRIBE "pulse:telemetry:dev-local" | \
    head -6 | tail -1 | python3 -m json.tool
# Should print pretty-printed JSON with all expected fields

# Step 6: Test Redis resilience
# Stop Redis:
docker compose stop redis
# Wait 10 seconds — agent should log buffering messages
# Start Redis:
docker compose start redis
# Agent should log "Drained N buffered payloads"

# Step 7: Verify buffer overflow behavior
# Stop Redis for >5 minutes (100 payloads × 3 sec = 300 sec)
# Agent should log "Buffer full — dropped oldest payload" after buffer fills
```

---

# Phase 5: C++ Agent — Main Entry Point, Logger, Config & Orchestration

**Objective:** Build the final orchestration layer that ties all modules together: configuration parsing, structured logging, the main polling loop, health reporting, and graceful shutdown. After this phase, the complete C++ Telemetry Agent is fully functional end-to-end.

**Deliverables:**
- `agents/include/logger.h` — Structured logging utility declaration
- `agents/src/logger.cpp` — Logger implementation
- `agents/include/config.h` — Configuration management declaration
- `agents/src/config.cpp` — Config parsing implementation
- `agents/src/main.cpp` — Main entry point with polling loop
- `agents/CMakeLists.txt` — Complete build system
- `agents/Dockerfile` — Three-stage Docker build

**Dependencies:** Phases 2, 3, 4 (all modules must be complete)

**Estimated time:** 5-7 hours

---

## 5.1 — Structured Logger

### 5.1.1 — Header

**File:** [logger.h](file:///c:/Github/Pulse/Pulse/agents/include/logger.h)

```cpp
#pragma once

#include <string>
#include <iostream>
#include <chrono>
#include <ctime>
#include <cstdio>
#include <nlohmann/json.hpp>

// ═══════════════════════════════════════════════════════════════════
// Log Levels & Format
// ═══════════════════════════════════════════════════════════════════

enum class LogLevel {
    DEBUG = 0,      // Verbose development-time output
    INFO  = 1,      // Normal operational messages
    WARN  = 2,      // Recoverable issues (buffering, retries)
    ERROR = 3       // Critical failures (cannot connect, parse errors)
};

enum class LogFormat {
    JSON,           // Structured JSON — for production / log aggregation
    TEXT            // Human-readable — for development
};

// ═══════════════════════════════════════════════════════════════════
// Logger — Singleton structured logging utility
// ═══════════════════════════════════════════════════════════════════

/**
 * Thread-safe* singleton logger that outputs structured log lines to stderr.
 *
 * JSON format example:
 *   {"timestamp":"2026-08-15T01:15:03.412Z","level":"INFO",
 *    "component":"pulse-agent","pipeline_id":"prod-payments",
 *    "message":"Scraped 3 containers","context":{"count":3}}
 *
 * TEXT format example:
 *   [2026-08-15T01:15:03.412Z] [INFO] [pulse-agent] Scraped 3 containers count=3
 *
 * *Thread-safe for concurrent writes to stderr only. Configuration must
 *  be set before the polling loop starts.
 *
 * Usage:
 *   Logger::instance().configure(LogLevel::INFO, LogFormat::JSON, "prod-payments");
 *   Logger::instance().info("Started", {{"version", "1.0.0"}});
 *   Logger::instance().warn("Buffer growing", {{"size", 42}});
 */
class Logger {
public:
    /**
     * Get the singleton instance.
     * Uses Meyer's singleton — thread-safe in C++11 and later.
     */
    static Logger& instance();

    /**
     * Configure the logger. Must be called before any log output.
     *
     * @param level       Minimum log level to output
     * @param format      Output format (JSON or TEXT)
     * @param pipeline_id Pipeline ID to include in every log line
     */
    void configure(LogLevel level, LogFormat format, const std::string& pipeline_id);

    /**
     * Log a message with optional structured context.
     *
     * @param level   Log level for this message
     * @param message Human-readable message string
     * @param context Optional JSON object with structured key-value pairs
     *
     * Implementation:
     *   1. If level < level_: return (message filtered out)
     *   2. Generate timestamp via generate_timestamp()
     *   3. If format_ == JSON:
     *      → Construct JSON object: {timestamp, level, component, pipeline_id, message, context}
     *      → Dump to string (compact, no indentation)
     *      → Write to stderr with newline
     *   4. If format_ == TEXT:
     *      → Format: "[{timestamp}] [{level}] [pulse-agent] {message} {key=value ...}"
     *      → Write to stderr with newline
     */
    void log(LogLevel level, const std::string& message,
             const nlohmann::json& context = {});

    // ── Convenience methods ──
    void debug(const std::string& msg, const nlohmann::json& ctx = {});
    void info(const std::string& msg, const nlohmann::json& ctx = {});
    void warn(const std::string& msg, const nlohmann::json& ctx = {});
    void error(const std::string& msg, const nlohmann::json& ctx = {});

private:
    Logger() = default;
    ~Logger() = default;
    Logger(const Logger&) = delete;
    Logger& operator=(const Logger&) = delete;

    LogLevel level_ = LogLevel::INFO;
    LogFormat format_ = LogFormat::JSON;
    std::string pipeline_id_ = "unconfigured";

    std::string level_to_string(LogLevel level) const;
    std::string generate_timestamp() const;
};
```

### 5.1.2 — Implementation

**File:** [logger.cpp](file:///c:/Github/Pulse/Pulse/agents/src/logger.cpp)

```cpp
#include "logger.h"
#include <sstream>
#include <iomanip>

Logger& Logger::instance() {
    static Logger logger;
    return logger;
}

void Logger::configure(LogLevel level, LogFormat format, const std::string& pipeline_id) {
    level_ = level;
    format_ = format;
    pipeline_id_ = pipeline_id;
}

void Logger::log(LogLevel level, const std::string& message,
                 const nlohmann::json& context) {
    // Filter by configured level
    if (static_cast<int>(level) < static_cast<int>(level_)) return;

    std::string ts = generate_timestamp();
    std::string lvl = level_to_string(level);

    if (format_ == LogFormat::JSON) {
        nlohmann::json log_entry;
        log_entry["timestamp"] = ts;
        log_entry["level"] = lvl;
        log_entry["component"] = "pulse-agent";
        log_entry["pipeline_id"] = pipeline_id_;
        log_entry["message"] = message;

        if (!context.empty()) {
            log_entry["context"] = context;
        }

        std::cerr << log_entry.dump() << "\n";

    } else {
        // TEXT format: [timestamp] [LEVEL] [pulse-agent] message key=value ...
        std::ostringstream oss;
        oss << "[" << ts << "] [" << lvl << "] [pulse-agent] " << message;

        if (!context.empty() && context.is_object()) {
            for (auto& [key, value] : context.items()) {
                oss << " " << key << "=" << value.dump();
            }
        }

        std::cerr << oss.str() << "\n";
    }
}

// ── Convenience methods ──
void Logger::debug(const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::DEBUG, msg, ctx); }
void Logger::info(const std::string& msg, const nlohmann::json& ctx)  { log(LogLevel::INFO, msg, ctx); }
void Logger::warn(const std::string& msg, const nlohmann::json& ctx)  { log(LogLevel::WARN, msg, ctx); }
void Logger::error(const std::string& msg, const nlohmann::json& ctx) { log(LogLevel::ERROR, msg, ctx); }

std::string Logger::level_to_string(LogLevel level) const {
    switch (level) {
        case LogLevel::DEBUG: return "DEBUG";
        case LogLevel::INFO:  return "INFO";
        case LogLevel::WARN:  return "WARN";
        case LogLevel::ERROR: return "ERROR";
        default:              return "UNKNOWN";
    }
}

std::string Logger::generate_timestamp() const {
    using namespace std::chrono;
    auto now = system_clock::now();
    auto time_t_now = system_clock::to_time_t(now);
    auto ms = duration_cast<milliseconds>(now.time_since_epoch()) % 1000;

    char date_buf[32];
    std::strftime(date_buf, sizeof(date_buf), "%Y-%m-%dT%H:%M:%S", std::gmtime(&time_t_now));

    char result[40];
    std::snprintf(result, sizeof(result), "%s.%03dZ", date_buf, static_cast<int>(ms.count()));
    return std::string(result);
}
```

---

## 5.2 — Configuration Management

### 5.2.1 — Header

**File:** [config.h](file:///c:/Github/Pulse/Pulse/agents/include/config.h)

```cpp
#pragma once

#include <string>
#include <vector>
#include <sstream>
#include <cstdlib>      // getenv
#include <algorithm>    // std::transform

// ═══════════════════════════════════════════════════════════════════
// AgentConfig — All configuration parameters for the telemetry agent
// ═══════════════════════════════════════════════════════════════════

struct AgentConfig {
    // ── Required ──
    std::string pipeline_id;                    // e.g., "prod-payments"

    // ── Docker ──
    std::string docker_socket = "/var/run/docker.sock";

    // ── Redis ──
    std::string redis_host = "localhost";
    int redis_port = 6379;

    // ── Polling ──
    int poll_interval_sec = 3;                  // 1-60 seconds

    // ── Container Exclusion ──
    std::vector<std::string> exclude_containers = {"pulse-agent", "redis"};
    std::string exclude_label_key = "com.pulse.role";
    std::string exclude_label_value = "infrastructure";

    // ── Logging ──
    std::string log_level = "info";             // debug, info, warn, error
    std::string log_format = "json";            // json, text

    // ── Agent Metadata ──
    std::string agent_version = PULSE_AGENT_VERSION;  // Set by CMake

    /**
     * Validate all configuration values.
     *
     * @return Empty string if valid, error message if invalid
     *
     * Validation rules:
     *   - pipeline_id: must be non-empty
     *   - docker_socket: must be non-empty
     *   - redis_host: must be non-empty
     *   - redis_port: must be 1-65535
     *   - poll_interval_sec: must be 1-60
     *   - log_level: must be one of: debug, info, warn, error
     *   - log_format: must be one of: json, text
     */
    std::string validate() const;

    /**
     * Print configuration summary to a string (for startup logging).
     */
    std::string to_string() const;
};

/**
 * Parse configuration from CLI arguments and environment variables.
 *
 * Precedence (highest to lowest):
 *   1. CLI arguments (--pipeline-id=xxx, --redis-host=yyy, etc.)
 *   2. Environment variables (PIPELINE_ID, REDIS_HOST, etc.)
 *   3. Compiled defaults
 *
 * Supported CLI arguments:
 *   --pipeline-id=<value>       or -p <value>
 *   --redis-host=<value>
 *   --redis-port=<value>
 *   --poll-interval=<value>     or -i <value>
 *   --docker-socket=<value>
 *   --exclude=<comma-separated>
 *   --log-level=<value>
 *   --log-format=<value>
 *   --help                      or -h
 *   --version                   or -v
 *
 * Environment variables:
 *   PIPELINE_ID
 *   REDIS_HOST
 *   REDIS_PORT
 *   POLL_INTERVAL_SEC
 *   DOCKER_SOCKET
 *   EXCLUDE_CONTAINERS          (comma-separated: "pulse-agent,redis")
 *   LOG_LEVEL
 *   LOG_FORMAT
 *
 * Implementation:
 *   1. Start with defaults
 *   2. Override with environment variables (if set)
 *   3. Override with CLI arguments (if set)
 *   4. Special: --help prints usage and calls exit(0)
 *   5. Special: --version prints version and calls exit(0)
 *   6. Return populated AgentConfig
 */
AgentConfig parse_config(int argc, char* argv[]);

/**
 * Print usage/help information to stdout.
 */
void print_usage(const char* program_name);

/**
 * Parse a comma-separated string into a vector of strings.
 * Trims whitespace from each element.
 *
 * Example: "pulse-agent, redis, timescaledb" → ["pulse-agent", "redis", "timescaledb"]
 */
std::vector<std::string> split_csv(const std::string& csv);
```

### 5.2.2 — Implementation

**File:** [config.cpp](file:///c:/Github/Pulse/Pulse/agents/src/config.cpp)

The implementation follows the specification above. Key implementation details:

**Environment variable reading:**
```cpp
// Helper to safely read env vars (returns empty string if not set)
static std::string get_env(const std::string& name) {
    const char* value = std::getenv(name.c_str());
    return value ? std::string(value) : "";
}

// Helper to read int env vars with default
static int get_env_int(const std::string& name, int default_value) {
    std::string val = get_env(name);
    if (val.empty()) return default_value;
    try {
        return std::stoi(val);
    } catch (...) {
        return default_value;
    }
}
```

**CLI argument parsing:**
```cpp
// Simple key=value parser for --key=value format
// Also supports --key value (space-separated) and -k value (short flags)

for (int i = 1; i < argc; i++) {
    std::string arg(argv[i]);

    if (arg == "--help" || arg == "-h") {
        print_usage(argv[0]);
        exit(0);
    }
    if (arg == "--version" || arg == "-v") {
        std::cout << "pulse-agent version " << PULSE_AGENT_VERSION << "\n";
        exit(0);
    }

    // --key=value format
    size_t eq_pos = arg.find('=');
    if (eq_pos != std::string::npos) {
        std::string key = arg.substr(0, eq_pos);
        std::string value = arg.substr(eq_pos + 1);

        if (key == "--pipeline-id") config.pipeline_id = value;
        else if (key == "--redis-host") config.redis_host = value;
        else if (key == "--redis-port") config.redis_port = std::stoi(value);
        else if (key == "--poll-interval") config.poll_interval_sec = std::stoi(value);
        else if (key == "--docker-socket") config.docker_socket = value;
        else if (key == "--exclude") config.exclude_containers = split_csv(value);
        else if (key == "--log-level") config.log_level = value;
        else if (key == "--log-format") config.log_format = value;
    }

    // -p value format (short flags with next argument as value)
    if ((arg == "-p" || arg == "--pipeline-id") && i + 1 < argc) {
        config.pipeline_id = argv[++i];
    }
    if ((arg == "-i" || arg == "--poll-interval") && i + 1 < argc) {
        config.poll_interval_sec = std::stoi(argv[++i]);
    }
}
```

**Validation:**
```cpp
std::string AgentConfig::validate() const {
    if (pipeline_id.empty())
        return "PIPELINE_ID is required. Set via --pipeline-id=<id> or PIPELINE_ID env var.";
    if (docker_socket.empty())
        return "DOCKER_SOCKET cannot be empty.";
    if (redis_host.empty())
        return "REDIS_HOST cannot be empty.";
    if (redis_port < 1 || redis_port > 65535)
        return "REDIS_PORT must be between 1 and 65535. Got: " + std::to_string(redis_port);
    if (poll_interval_sec < 1 || poll_interval_sec > 60)
        return "POLL_INTERVAL_SEC must be between 1 and 60. Got: " + std::to_string(poll_interval_sec);

    // Validate log_level
    std::string ll = log_level;
    std::transform(ll.begin(), ll.end(), ll.begin(), ::tolower);
    if (ll != "debug" && ll != "info" && ll != "warn" && ll != "error")
        return "LOG_LEVEL must be one of: debug, info, warn, error. Got: " + log_level;

    // Validate log_format
    std::string lf = log_format;
    std::transform(lf.begin(), lf.end(), lf.begin(), ::tolower);
    if (lf != "json" && lf != "text")
        return "LOG_FORMAT must be one of: json, text. Got: " + log_format;

    return "";  // Valid
}
```

---

## 5.3 — Main Entry Point

**File:** [main.cpp](file:///c:/Github/Pulse/Pulse/agents/src/main.cpp)

### 5.3.1 — Complete Implementation

```cpp
// ═══════════════════════════════════════════════════════════════════
// Pulse Telemetry Agent — Main Entry Point
// ═══════════════════════════════════════════════════════════════════
//
// This file orchestrates all agent modules into a single polling loop:
//   1. Parse configuration (CLI + env vars)
//   2. Initialize logger, Docker client, metric parser, Redis publisher
//   3. Validate Docker socket connectivity
//   4. Enter polling loop: discover → scrape → parse → validate → publish
//   5. Handle graceful shutdown on SIGINT/SIGTERM
//
// ═══════════════════════════════════════════════════════════════════

#include <iostream>
#include <fstream>          // Health file
#include <chrono>
#include <thread>           // sleep_for
#include <atomic>
#include <csignal>          // sigaction
#include <cstring>          // memset (for sigaction)

#include "config.h"
#include "logger.h"
#include "docker_client.h"
#include "metric_parser.h"
#include "redis_publisher.h"

// ═══════════════════════════════════════════════════════════════════
// Global State
// ═══════════════════════════════════════════════════════════════════

// Atomic flag for graceful shutdown
// Set to false by signal handler — polling loop checks this every iteration
static std::atomic<bool> g_running{true};

// Health file path
static const char* HEALTH_FILE = "/tmp/pulse-agent-healthy";

// ═══════════════════════════════════════════════════════════════════
// Signal Handler
// ═══════════════════════════════════════════════════════════════════

/**
 * Handle SIGINT (Ctrl+C) and SIGTERM (Docker stop).
 * Sets g_running to false, causing the main loop to exit cleanly.
 *
 * IMPORTANT: Signal handlers must be async-signal-safe.
 * We only set an atomic bool — no logging, no malloc, no I/O.
 */
static void signal_handler(int signum) {
    g_running.store(false, std::memory_order_relaxed);
    // The signal number is ignored — we treat SIGINT and SIGTERM the same
    (void)signum;
}

/**
 * Register signal handlers using sigaction (preferred over signal()).
 *
 * Implementation:
 *   struct sigaction sa;
 *   memset(&sa, 0, sizeof(sa));
 *   sa.sa_handler = signal_handler;
 *   sigemptyset(&sa.sa_mask);
 *   sa.sa_flags = 0;  // No SA_RESTART — we want sleep_for() to be interrupted
 *   sigaction(SIGINT, &sa, nullptr);
 *   sigaction(SIGTERM, &sa, nullptr);
 */
static void setup_signal_handlers() {
    struct sigaction sa;
    std::memset(&sa, 0, sizeof(sa));
    sa.sa_handler = signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
}

// ═══════════════════════════════════════════════════════════════════
// Health File Management
// ═══════════════════════════════════════════════════════════════════

/**
 * Create or update the health indicator file.
 * Docker HEALTHCHECK tests for this file's existence.
 */
static void touch_health_file() {
    std::ofstream f(HEALTH_FILE);
    f << "healthy\n";
    f.close();
}

/**
 * Remove the health indicator file on shutdown.
 * Causes Docker HEALTHCHECK to fail, signaling the container is stopping.
 */
static void remove_health_file() {
    std::remove(HEALTH_FILE);
}

// ═══════════════════════════════════════════════════════════════════
// Helper: Convert config log level string to LogLevel enum
// ═══════════════════════════════════════════════════════════════════

static LogLevel parse_log_level(const std::string& level) {
    std::string l = level;
    std::transform(l.begin(), l.end(), l.begin(), ::tolower);
    if (l == "debug") return LogLevel::DEBUG;
    if (l == "warn")  return LogLevel::WARN;
    if (l == "error") return LogLevel::ERROR;
    return LogLevel::INFO;  // Default
}

static LogFormat parse_log_format(const std::string& format) {
    std::string f = format;
    std::transform(f.begin(), f.end(), f.begin(), ::tolower);
    if (f == "text") return LogFormat::TEXT;
    return LogFormat::JSON;  // Default
}

// ═══════════════════════════════════════════════════════════════════
// Helper: Circuit state to string
// ═══════════════════════════════════════════════════════════════════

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

    // Validate configuration
    std::string validation_error = config.validate();
    if (!validation_error.empty()) {
        std::cerr << "Configuration error: " << validation_error << "\n";
        std::cerr << "Run with --help for usage information.\n";
        return 1;
    }

    // ── Step 2: Initialize Logger ──
    Logger& logger = Logger::instance();
    logger.configure(
        parse_log_level(config.log_level),
        parse_log_format(config.log_format),
        config.pipeline_id
    );

    logger.info("Pulse Telemetry Agent starting", {
        {"version", config.agent_version},
        {"pipeline_id", config.pipeline_id},
        {"redis_target", config.redis_host + ":" + std::to_string(config.redis_port)},
        {"poll_interval_sec", config.poll_interval_sec},
        {"docker_socket", config.docker_socket},
        {"exclude_containers", config.exclude_containers.size()},
        {"log_level", config.log_level},
        {"log_format", config.log_format}
    });

    // ── Step 3: Setup Signal Handlers ──
    setup_signal_handlers();

    // ── Step 4: Initialize Modules ──
    DockerClient docker_client(config.docker_socket);
    MetricParser parser;
    RedisPublisher redis(
        config.redis_host,
        config.redis_port,
        config.pipeline_id,
        config.agent_version
        // host_hostname auto-resolved
    );

    // ── Step 5: Validate Docker Socket ──
    logger.info("Validating Docker socket connectivity...");
    auto test_containers = docker_client.list_containers(
        config.exclude_containers,
        config.exclude_label_key,
        config.exclude_label_value
    );

    if (docker_client.get_circuit_state() != CircuitState::CLOSED) {
        logger.error("Cannot connect to Docker daemon", {
            {"socket_path", config.docker_socket},
            {"hint", "Ensure Docker is running and the socket is mounted"}
        });
        return 1;
    }

    logger.info("Docker socket validated", {
        {"monitored_containers", test_containers.size()},
        {"containers", [&]() {
            nlohmann::json names = nlohmann::json::array();
            for (const auto& c : test_containers) {
                names.push_back(c.name);
            }
            return names;
        }()}
    });

    // ── Step 6: Connect to Redis ──
    logger.info("Connecting to Redis...");
    bool redis_connected = redis.connect();
    if (redis_connected) {
        logger.info("Redis connected successfully");
    } else {
        logger.warn("Redis connection failed — will retry with backoff", {
            {"host", config.redis_host},
            {"port", config.redis_port}
        });
        // Don't exit — agent can buffer metrics and reconnect later
    }

    // ── Step 7: Write Health File ──
    touch_health_file();
    logger.info("Health indicator created", {{"path", HEALTH_FILE}});

    // ── Step 8: Track uptime ──
    auto startup_time = std::chrono::steady_clock::now();
    uint64_t total_cycles = 0;
    uint64_t total_containers_scraped = 0;

    // ════════════════════════════════════════════════════════════════
    // MAIN POLLING LOOP
    // ════════════════════════════════════════════════════════════════

    logger.info("Entering main polling loop", {
        {"interval_sec", config.poll_interval_sec}
    });

    auto poll_interval = std::chrono::seconds(config.poll_interval_sec);

    while (g_running.load(std::memory_order_relaxed)) {
        auto cycle_start = std::chrono::steady_clock::now();
        int containers_scraped = 0;
        int containers_skipped = 0;
        int publish_successes = 0;
        int publish_failures = 0;

        // Check circuit breaker state
        CircuitState circuit = docker_client.get_circuit_state();

        if (circuit != CircuitState::OPEN) {
            // ── Discover containers ──
            auto containers = docker_client.list_containers(
                config.exclude_containers,
                config.exclude_label_key,
                config.exclude_label_value
            );

            // ── Scrape each container ──
            for (const auto& container : containers) {
                if (!g_running.load(std::memory_order_relaxed)) break;

                try {
                    // Time the collection
                    auto t0 = std::chrono::steady_clock::now();

                    // Fetch raw stats JSON
                    std::string raw_stats = docker_client.get_container_stats(container.id);

                    // Compute collection duration
                    auto t1 = std::chrono::steady_clock::now();
                    int duration_ms = static_cast<int>(
                        std::chrono::duration_cast<std::chrono::milliseconds>(t1 - t0).count()
                    );

                    // Parse into structured metrics
                    ContainerMetrics metrics = parser.parse(
                        raw_stats, container.id, container.name, duration_ms
                    );

                    // Validate metrics
                    if (!parser.validate(metrics)) {
                        logger.warn("Invalid metrics — skipping", {
                            {"container", container.name},
                            {"cpu_pct", metrics.cpu_usage_pct},
                            {"memory_mb", metrics.memory_usage_mb}
                        });
                        containers_skipped++;
                        continue;
                    }

                    // Publish to Redis
                    bool published = redis.publish(metrics);
                    if (published) {
                        publish_successes++;
                    } else {
                        publish_failures++;
                    }

                    containers_scraped++;

                    // Debug-level per-container log
                    logger.debug("Scraped container", {
                        {"container", container.name},
                        {"cpu_pct", std::round(metrics.cpu_usage_pct * 100) / 100},
                        {"memory_mb", std::round(metrics.memory_usage_mb * 10) / 10},
                        {"memory_pct", std::round(metrics.memory_usage_pct * 10) / 10},
                        {"collection_ms", duration_ms},
                        {"published", published}
                    });

                } catch (const DockerApiError& e) {
                    if (e.http_status_code == 404) {
                        // Container vanished mid-poll — normal during scaling events
                        logger.debug("Container removed during poll", {
                            {"container", container.name},
                            {"id", container.short_id}
                        });
                    } else {
                        logger.error("Failed to scrape container", {
                            {"container", container.name},
                            {"error", e.what()},
                            {"http_status", e.http_status_code}
                        });
                    }
                    containers_skipped++;

                } catch (const std::exception& e) {
                    logger.error("Unexpected error scraping container", {
                        {"container", container.name},
                        {"error", e.what()}
                    });
                    containers_skipped++;
                }
            }

        } else {
            // Circuit breaker is OPEN — skip this cycle
            logger.warn("Circuit breaker OPEN — skipping poll cycle", {
                {"circuit_state", circuit_state_string(circuit)}
            });
        }

        // ── Update health file ──
        touch_health_file();

        // ── Cycle summary (INFO level) ──
        auto cycle_end = std::chrono::steady_clock::now();
        int cycle_duration_ms = static_cast<int>(
            std::chrono::duration_cast<std::chrono::milliseconds>(cycle_end - cycle_start).count()
        );

        total_cycles++;
        total_containers_scraped += containers_scraped;

        logger.debug("Poll cycle complete", {
            {"cycle", total_cycles},
            {"scraped", containers_scraped},
            {"skipped", containers_skipped},
            {"published", publish_successes},
            {"buffered_failures", publish_failures},
            {"cycle_duration_ms", cycle_duration_ms},
            {"redis_buffer_size", redis.get_buffer_size()},
            {"redis_connected", redis.is_connected()},
            {"circuit_state", circuit_state_string(docker_client.get_circuit_state())}
        });

        // ── Smart sleep ──
        // Subtract collection time from poll interval to maintain consistent cadence
        auto elapsed = cycle_end - cycle_start;
        auto sleep_time = poll_interval - elapsed;

        if (sleep_time > std::chrono::milliseconds(0)) {
            std::this_thread::sleep_for(sleep_time);
        } else {
            // Collection took longer than poll interval
            logger.warn("Poll cycle exceeded interval", {
                {"cycle_duration_ms", cycle_duration_ms},
                {"interval_ms", config.poll_interval_sec * 1000}
            });
        }
    }

    // ════════════════════════════════════════════════════════════════
    // GRACEFUL SHUTDOWN
    // ════════════════════════════════════════════════════════════════

    logger.info("Shutdown signal received — initiating graceful shutdown");

    // Calculate uptime
    auto shutdown_time = std::chrono::steady_clock::now();
    auto uptime = std::chrono::duration_cast<std::chrono::seconds>(
        shutdown_time - startup_time
    ).count();

    // Log final statistics
    logger.info("Final statistics", {
        {"uptime_seconds", uptime},
        {"total_cycles", total_cycles},
        {"total_containers_scraped", total_containers_scraped},
        {"total_published", redis.get_published_count()},
        {"total_dropped", redis.get_dropped_count()},
        {"remaining_buffer", redis.get_buffer_size()}
    });

    // Remove health file (Docker HEALTHCHECK will fail → signals container stopping)
    remove_health_file();
    logger.info("Health indicator removed");

    // Destructors handle cleanup:
    // - DockerClient::~DockerClient() → curl_easy_cleanup()
    // - RedisPublisher::~RedisPublisher() → redisFree() + log stats

    logger.info("Pulse Telemetry Agent stopped cleanly");

    return 0;
}
```

---

## 5.4 — Complete CMakeLists.txt

**File:** [CMakeLists.txt](file:///c:/Github/Pulse/Pulse/agents/CMakeLists.txt)

```cmake
cmake_minimum_required(VERSION 3.16)
project(pulse-agent VERSION 1.0.0 LANGUAGES CXX)

# ── C++ Standard ──
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)  # For IDE intellisense (clangd, VSCode)

# ── Pass version to source code ──
add_compile_definitions(PULSE_AGENT_VERSION="${PROJECT_VERSION}")

# ── Find system dependencies ──
find_package(CURL REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(HIREDIS REQUIRED hiredis)

# ── Fetch header-only dependencies ──
include(FetchContent)
FetchContent_Declare(json
    GIT_REPOSITORY https://github.com/nlohmann/json.git
    GIT_TAG v3.11.3
)
FetchContent_MakeAvailable(json)

# ── Agent executable ──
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

# ── Compiler warnings (strict) ──
target_compile_options(pulse-agent PRIVATE
    -Wall -Wextra -Wpedantic -Werror
    -Wno-unused-parameter  # Allow unused params in callbacks
)

# ── Debug build: sanitizers ──
if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    target_compile_options(pulse-agent PRIVATE
        -fsanitize=address,undefined
        -fno-omit-frame-pointer
        -g
    )
    target_link_options(pulse-agent PRIVATE
        -fsanitize=address,undefined
    )
endif()

# ── CTest ──
enable_testing()
add_test(NAME agent_help COMMAND pulse-agent --help)
add_test(NAME agent_version COMMAND pulse-agent --version)

# ── Valgrind memory check ──
find_program(VALGRIND valgrind)
if(VALGRIND)
    add_custom_target(memcheck
        COMMAND ${VALGRIND}
            --leak-check=full
            --show-reachable=yes
            --error-exitcode=1
            --track-origins=yes
            $<TARGET_FILE:pulse-agent> --help
        DEPENDS pulse-agent
        COMMENT "Running Valgrind memory check"
    )
endif()

# ── Install ──
install(TARGETS pulse-agent DESTINATION bin)
```

---

## 5.5 — Three-Stage Dockerfile

**File:** [Dockerfile](file:///c:/Github/Pulse/Pulse/agents/Dockerfile)

```dockerfile
# ═══════════════════════════════════════════════════════════════════
# Pulse Telemetry Agent — Multi-Stage Docker Build
# ═══════════════════════════════════════════════════════════════════
#
# Stage 1: deps     — Install build dependencies and cache them
# Stage 2: builder  — Copy source and compile the agent
# Stage 3: runtime  — Minimal runtime image with only the binary
#
# Build:   docker build -t pulse-agent .
# Run:     docker run --rm -e PIPELINE_ID=test -v /var/run/docker.sock:/var/run/docker.sock:ro pulse-agent
# Size:    ~50 MB (vs ~800 MB for full gcc image)
# ═══════════════════════════════════════════════════════════════════

# ── Stage 1: Dependency Cache ──
# This layer changes only when CMakeLists.txt changes (dependency list)
# Avoids re-downloading nlohmann/json on every source code change
FROM gcc:13-bookworm AS deps

RUN apt-get update && apt-get install -y \
    cmake \
    pkg-config \
    libcurl4-openssl-dev \
    libhiredis-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY CMakeLists.txt .

# Pre-fetch nlohmann/json to cache this layer
# The cmake configure will partially fail (no source files) but dependencies are fetched
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release 2>/dev/null || true

# ── Stage 2: Build ──
FROM deps AS builder

COPY include/ include/
COPY src/ src/

# Full build
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --parallel $(nproc)

# Verify the binary was built
RUN test -f build/pulse-agent && echo "Build successful" || (echo "Build FAILED" && exit 1)

# ── Stage 3: Runtime ──
FROM debian:bookworm-slim AS runtime

# Install only the shared libraries needed at runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
    libcurl4 \
    libhiredis0.14 \
    && rm -rf /var/lib/apt/lists/*

# Copy the compiled binary from builder
COPY --from=builder /build/build/pulse-agent /usr/local/bin/pulse-agent

# Create health file directory
RUN mkdir -p /tmp

# Non-root user for security
RUN useradd -r -s /bin/false pulse && \
    chown pulse:pulse /tmp
USER pulse

ENTRYPOINT ["pulse-agent"]
CMD ["--help"]

# ── Labels ──
LABEL maintainer="Pulse Team"
LABEL description="Ultra-lightweight C++ telemetry agent for container monitoring"
LABEL com.pulse.role="infrastructure"
LABEL com.pulse.component="telemetry-agent"
```

---

## Phase 5 — Final Verification Checklist

This is the complete end-to-end verification after all phases are complete.

```bash
# ═══════════════════════════════════════════════════════════════════
# COMPLETE END-TO-END TEST SEQUENCE
# ═══════════════════════════════════════════════════════════════════

# ── 1. Build everything ──
cd c:\Github\Pulse\Pulse\infrastructure
docker compose build

# ── 2. Start the full stack ──
docker compose up -d

# ── 3. Verify all containers are running ──
docker compose ps
# Expected: redis (healthy), test-web (running), test-api (running), pulse-agent (healthy)

# ── 4. Check agent logs ──
docker compose logs pulse-agent --tail 20
# Expected: JSON log lines showing startup, container discovery, and poll cycles

# ── 5. Verify telemetry in Redis ──
docker exec -it pulse-redis redis-cli SUBSCRIBE "pulse:telemetry:dev-local"
# Expected: JSON metric payloads every ~3 seconds
# Verify fields: pipeline_id, container_id, container_name, timestamp,
#                agent_version, host_hostname, collection_duration_ms,
#                metrics.cpu_usage_pct, metrics.memory_usage_mb, etc.

# ── 6. Verify self-exclusion ──
# Check that pulse-agent and redis are NOT in the telemetry data:
docker compose logs pulse-agent 2>&1 | grep "monitored_containers"
# Should NOT include "pulse-agent" or "pulse-redis"

# ── 7. Stress test — CPU spike detection ──
curl -s http://localhost:5000/compute?n=38
# While running, check agent output — cpu_usage_pct for test-api should spike

# ── 8. Stress test — Memory leak detection ──
curl -s -X POST http://localhost:5000/leak?mb=50
curl -s -X POST http://localhost:5000/leak?mb=50
# Check agent output — memory_usage_mb for test-api should climb

# ── 9. Redis resilience test ──
docker compose stop redis
sleep 15  # Wait for buffer to accumulate
docker compose start redis
docker compose logs pulse-agent --tail 30
# Expected: "Drained N buffered payloads" message

# ── 10. Graceful shutdown test ──
docker compose stop pulse-agent
docker compose logs pulse-agent --tail 10
# Expected: "Shutdown signal received", "Final statistics", "stopped cleanly"

# ── 11. Observer effect measurement ──
docker compose up -d pulse-agent
docker stats pulse-agent --no-stream
# Expected: MEM USAGE < 5 MB, CPU < 0.5%

# ── 12. Health check verification ──
docker inspect --format='{{.State.Health.Status}}' pulse-agent
# Expected: "healthy"

# ── 13. Help and version ──
docker run --rm pulse-agent --help
# Expected: Usage information
docker run --rm pulse-agent --version
# Expected: pulse-agent version 1.0.0

# ── 14. Configuration validation ──
docker run --rm pulse-agent
# Expected: Error about missing PIPELINE_ID

docker run --rm -e PIPELINE_ID=test -e POLL_INTERVAL_SEC=0 pulse-agent
# Expected: Error about POLL_INTERVAL_SEC must be 1-60

# ── 15. Clean up ──
docker compose down -v
```

---

## File Manifest — All 19 Files

| # | File Path | Phase | Type | Lines (est.) |
|---|---|---|---|---|
| 1 | `infrastructure/docker-compose.yml` | 1 | Infrastructure | ~60 |
| 2 | `infrastructure/docker-compose.dev.yml` | 1 | Infrastructure | ~30 |
| 3 | `infrastructure/config/redis.conf` | 1 | Configuration | ~25 |
| 4 | `infrastructure/test-workloads/api/app.py` | 1 | Python | ~100 |
| 5 | `infrastructure/test-workloads/api/requirements.txt` | 1 | Dependencies | ~3 |
| 6 | `infrastructure/test-workloads/api/Dockerfile` | 1 | Build | ~10 |
| 7 | `agents/include/docker_client.h` | 2 | C++ Header | ~120 |
| 8 | `agents/src/docker_client.cpp` | 2 | C++ Source | ~250 |
| 9 | `agents/include/metric_parser.h` | 3 | C++ Header | ~80 |
| 10 | `agents/src/metric_parser.cpp` | 3 | C++ Source | ~220 |
| 11 | `agents/include/redis_publisher.h` | 4 | C++ Header | ~100 |
| 12 | `agents/src/redis_publisher.cpp` | 4 | C++ Source | ~200 |
| 13 | `agents/include/logger.h` | 5 | C++ Header | ~60 |
| 14 | `agents/src/logger.cpp` | 5 | C++ Source | ~80 |
| 15 | `agents/include/config.h` | 5 | C++ Header | ~70 |
| 16 | `agents/src/config.cpp` | 5 | C++ Source | ~150 |
| 17 | `agents/src/main.cpp` | 5 | C++ Source | ~300 |
| 18 | `agents/CMakeLists.txt` | 5 | Build System | ~65 |
| 19 | `agents/Dockerfile` | 5 | Build | ~40 |
| | | | **Total** | **~1,963** |

---

## Dependency Graph

```mermaid
graph TD
    subgraph "Phase 5 — Orchestration"
        MAIN["main.cpp\n<i>Entry point + polling loop</i>"]
        CONFIG["config.h / config.cpp\n<i>CLI + env var parsing</i>"]
        LOGGER["logger.h / logger.cpp\n<i>Structured JSON logging</i>"]
        CMAKE["CMakeLists.txt\n<i>Build system</i>"]
        DOCKER_FILE["Dockerfile\n<i>3-stage build</i>"]
    end

    subgraph "Phase 4 — Publishing"
        REDIS_PUB["redis_publisher.h/cpp\n<i>Buffered Redis Pub/Sub</i>"]
    end

    subgraph "Phase 3 — Parsing"
        PARSER["metric_parser.h/cpp\n<i>Docker stats → metrics</i>"]
    end

    subgraph "Phase 2 — Docker Communication"
        DOCKER_CLI["docker_client.h/cpp\n<i>Unix socket + circuit breaker</i>"]
    end

    subgraph "Phase 1 — Infrastructure"
        COMPOSE["docker-compose.yml\n<i>Redis + test containers</i>"]
        REDIS_CONF["redis.conf"]
        TEST_APP["test-workloads/api\n<i>Flask stress app</i>"]
    end

    MAIN --> CONFIG
    MAIN --> LOGGER
    MAIN --> DOCKER_CLI
    MAIN --> PARSER
    MAIN --> REDIS_PUB

    REDIS_PUB --> PARSER
    REDIS_PUB --> LOGGER

    DOCKER_CLI --> LOGGER

    CMAKE --> MAIN
    CMAKE --> DOCKER_CLI
    CMAKE --> PARSER
    CMAKE --> REDIS_PUB
    CMAKE --> LOGGER
    CMAKE --> CONFIG

    DOCKER_FILE --> CMAKE

    COMPOSE --> REDIS_CONF
    COMPOSE --> TEST_APP
    COMPOSE --> DOCKER_FILE

    style MAIN fill:#e94560,stroke:#fff,color:#fff
    style CONFIG fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style LOGGER fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style REDIS_PUB fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style PARSER fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style DOCKER_CLI fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
    style COMPOSE fill:#94e2d5,stroke:#1e1e2e,color:#1e1e2e
```

---

> [!TIP]
> **Implementation Order Matters:** Always implement and test each phase completely before moving to the next. Phase 1 provides the running containers needed to test Phase 2. Phase 2 provides the raw JSON needed to test Phase 3. Phase 3 provides the structs needed for Phase 4. Phase 5 ties everything together.

> [!IMPORTANT]
> **Key Success Metrics:**
> - Agent RSS memory: **< 5 MB** (target: ~2 MB)
> - Agent CPU usage: **< 0.5%** per poll cycle
> - Metric payload size: **< 1 KB** per container per poll
> - Redis publish latency: **< 1 ms** per message
> - Docker stats collection: **< 50 ms** per container
> - Total poll cycle: **< 500 ms** for 10 containers
