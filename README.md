# Pulse — Predictive Self-Healing DevOps Engine

> **Formal Title:** Predictive Self-Healing in Containerized Environments Using Machine Learning  
> **Version:** 2.0 — Multi-Pipeline Autonomous Container Scaler & Real-Time Observability Platform

Pulse is an **autonomous DevOps engine** that continuously monitors, predicts, and remediates container failures across an entire fleet of independent pipelines — all without human intervention. It replaces reactive alert-and-respond workflows with proactive, AI-driven infrastructure management.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────┐
│                        Monitored Fleet                           │
│   Pipeline A (prod)    Pipeline B (staging)    Pipeline C (dev)  │
└──────────┬─────────────────────┬──────────────────────┬─────────┘
           │                     │                      │
    ┌──────▼──────┐       ┌──────▼──────┐       ┌──────▼──────┐
    │ C++ Agent A │       │ C++ Agent B │       │ C++ Agent C │  ← Layer 1
    │ 32MB / 0.25 │       │ 32MB / 0.25 │       │ 32MB / 0.25 │    Telemetry
    └──────┬──────┘       └──────┬──────┘       └──────┬──────┘
           └──────────────┬──────┘──────────────┘
                          │ JSON metrics (Redis Pub/Sub)
                    ┌─────▼──────────────────────┐
                    │    Redis (Message Broker)   │
                    └─────┬──────────────────────┘
                          │
                    ┌─────▼──────────────────────────────┐
                    │  FastAPI Control Engine             │  ← Layer 2
                    │  • Feature engineering (rolling)   │    Control Engine
                    │  • Random Forest ML inference      │  ← Layer 3
                    │  • Pipeline-scoped control loop    │    ML Pipeline
                    │  • Cooldown / anti-thrash guard    │
                    │  • REST API + WebSocket broadcast  │
                    └─────┬──────────────┬──────────────┘
                          │              │
                ┌─────────▼───┐   ┌──────▼──────────┐
                │ TimescaleDB │   │ Next.js Dashboard│  ← Layer 4
                │ (metrics +  │   │  http://localhost│    Management
                │  audit log) │   │  :3000           │    Console
                └─────────────┘   └──────────────────┘
```

### ML Health States

| State | Value | Meaning | Dashboard Color |
|-------|-------|---------|-----------------|
| `HEALTHY` | 0 | Normal operation | 🟢 Green |
| `TRANSIENT_SPIKE` | 1 | High CPU, self-resolving | 🟡 Amber |
| `IMPENDING_CRASH` | 2 | Sustained exhaustion — crash within 3 min | 🔴 Red |

---

## Quick Start

### Prerequisites

- **Docker Desktop** ≥ 24.0 with Docker Compose v2
- **Git** for cloning
- **Python 3.11+** (only for the stress demo script — optional)

### 1. Clone the repository

```bash
git clone https://github.com/Mzuhaibkhan/Pulse.git
cd Pulse
```

### 2. Create the local secrets

The stack refuses to start without them. Copy `infrastructure/.env.example`
to `infrastructure/.env`, replace every `__SET_ME__`, and create the three
secret files under `infrastructure/secrets/` — the full walkthrough is in
[`infrastructure/README.md`](infrastructure/README.md#secrets-setup).

### 3. Start the full stack

```bash
cd infrastructure
docker compose up -d                          # dev: auto-loads docker-compose.override.yml
# docker compose -f docker-compose.yml up -d  # prod: base file only, no dev override
```

In dev this starts the services below in dependency order. Only Caddy's `:80`
is published by the base file; the `127.0.0.1` bindings come from the dev
override and are absent in prod (see
[`infrastructure/README.md`](infrastructure/README.md)).

| Service | Host port (dev) | Description |
|---------|-----------------|-------------|
| `caddy` | 80 | Edge proxy — dashboard at `/`, API at `/api`, WebSocket at `/ws` |
| `redis` | 127.0.0.1:6379 | Message broker (Redis Pub/Sub) |
| `timescaledb` | 127.0.0.1:5432 | Time-series + audit database |
| `pulse-agent` | — | C++ telemetry agent (monitors other containers) |
| `test-web` | — | Nginx workload (generates steady-state metrics) |
| `test-api` | 127.0.0.1:5000 | Flask stress workload (CPU / memory / disk endpoints) |
| `pulse-backend` | 127.0.0.1:8000 | FastAPI control engine + WebSocket server |
| `pulse-dashboard` | — | Next.js management console (served through Caddy) |
| `redis-commander` | 127.0.0.1:8081 | Redis debug UI (dev only, basic auth) |

### 4. Open the dashboard

```
http://localhost/
```

You should see the **Fleet Overview** cards populate within ~10 seconds as the agent starts streaming metrics.

### 5. Verify the backend

```bash
curl http://localhost/api/health
# → {"status":"healthy","components":{...},"version":"1.0.0"}

curl http://localhost/api/pipelines
# → [{"pipeline_id":"dev-local","display_name":"dev-local",...}]
```

---

## Running the IMPENDING_CRASH Demo

The stress demo drives the `test-api` container through 4 escalating phases to trigger the ML classifier and showcase autonomous remediation.

### Install demo dependencies

```bash
pip install requests
```

### Run the demo

```bash
cd infrastructure
python scripts/stress_demo.py   # reads TEST_API_TOKEN from infrastructure/.env
```

**What you'll see in the terminal:**

```
══════════════════════════════════════════════════════════════
  Pulse — IMPENDING_CRASH Demo
══════════════════════════════════════════════════════════════

  Target workload : http://localhost:5000
  Backend API     : http://localhost:80
  Dashboard       : http://localhost:80/

  Watch the dashboard — container health will progress:
  ● HEALTHY → ● TRANSIENT_SPIKE → ● IMPENDING_CRASH

══════════════════════════════════════════════════════════════
  Phase 1 / 4 — Baseline  [0–30s]
══════════════════════════════════════════════════════════════
  Expected classifier state: HEALTHY 🟢

══════════════════════════════════════════════════════════════
  Phase 2 / 4 — CPU Spike  [30–90s]
══════════════════════════════════════════════════════════════
  Expected classifier state: TRANSIENT_SPIKE 🟡

══════════════════════════════════════════════════════════════
  Phase 3 / 4 — Sustained Exhaustion  [90–180s]
══════════════════════════════════════════════════════════════
  Expected classifier state: IMPENDING_CRASH 🔴
  Watch the dashboard — Pulse should trigger RESTART_CONTAINER autonomously
```

**What you'll see in the dashboard:**

1. `test-api` container node in the Topology Graph turns **red** and pulses
2. The header fleet health pills update: `🔴 1 At-Risk`
3. A `RESTART_CONTAINER` event appears in the Action Feed with confidence ~94%
4. The container self-heals and returns to **green** in Phase 4

### Demo options

```bash
# Target a remote host
python scripts/stress_demo.py --host 192.168.1.50 --port 5000

# Skip pipeline registration (if already registered from a previous run)
python scripts/stress_demo.py --skip-register

# Custom backend
python scripts/stress_demo.py --backend-host 192.168.1.50 --backend-port 8000
```

---

## Development Setup

### Backend (FastAPI)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux / macOS

pip install -r requirements.txt

# Start Redis and TimescaleDB first (the dev override publishes them on 127.0.0.1)
cd ../infrastructure && docker compose up -d redis timescaledb

# Run the backend in development mode
cd ../backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --workers 1
```

> **⚠ Important:** Always use `--workers 1`. The feature engine maintains in-memory rolling deque buffers that are not shared across processes.

### Frontend (Next.js)

```bash
cd frontend
npm install
npm run dev
# → http://localhost:3000
```

### C++ Agent (local build)

```bash
cd agents
mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
cmake --build . --config Release

# Run against local Docker socket
./pulse-agent
```

### ML Training Pipeline

```bash
cd ml

# Capture training data (requires backend + agent running)
python scripts/capture_telemetry.py --duration 300 --output data/raw/

# Run stress scenarios during capture
# (in a separate terminal) python ../infrastructure/scripts/stress_demo.py

# Train the model
python scripts/train_model.py --input data/raw/ --output models/

# Evaluate
python scripts/evaluate_model.py --model models/devops_rf_model.pkl
```

---

## API Reference

All endpoints are prefixed with `/api`. The backend runs on port **8000**.

### Health

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Component health status |

### Pipelines

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/pipelines` | List all registered pipelines |
| `POST` | `/api/pipelines` | Register a new pipeline |
| `DELETE` | `/api/pipelines/{id}` | Deactivate a pipeline |

**Register a pipeline:**
```bash
curl -X POST http://localhost:8000/api/pipelines \
  -H "Content-Type: application/json" \
  -d '{
    "pipeline_id":  "my-pipeline",
    "display_name": "My Production Cluster",
    "environment":  "production",
    "host":         "192.168.1.50",
    "port":         5000
  }'
```

### Data Queries

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/metrics/{pipeline_id}/{container_id}?limit=50` | Recent raw metrics |
| `GET` | `/api/predictions?pipeline_id=X&limit=50` | Recent ML predictions |
| `GET` | `/api/actions?pipeline_id=X&limit=50` | Action audit log |

### Cooldown

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/cooldown/{pipeline_id}/{container_id}` | Check cooldown status |
| `DELETE` | `/api/cooldown/{pipeline_id}/{container_id}` | Clear cooldown (admin) |

### Debug

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/debug/feature-buffers` | Rolling buffer fill levels |
| `GET` | `/api/debug/stats` | All component internal stats |

### WebSocket

```
ws://localhost:8000/ws
```

Streams 3 message types in real time:

```json
{ "type": "metric",     "data": { "pipeline_id": "...", "container_id": "...", "metrics": {...} }, "timestamp": "..." }
{ "type": "prediction", "data": { "pipeline_id": "...", "state": 2, "confidence": 0.94, ... },     "timestamp": "..." }
{ "type": "action",     "data": { "action_type": "RESTART_CONTAINER", "result": "success", ... },  "timestamp": "..." }
```

---

## Project Structure

```
Pulse/
├── agents/                    # Layer 1 — C++ Telemetry Agent
│   ├── src/
│   │   ├── main.cpp           # Entry point, polling loop
│   │   ├── docker_client.cpp  # Docker Unix socket reader
│   │   ├── redis_publisher.cpp# Redis Pub/Sub publisher
│   │   └── metrics.cpp        # Metric struct + JSON serialization
│   ├── CMakeLists.txt
│   └── Dockerfile
│
├── backend/                   # Layer 2 — FastAPI Control Engine
│   ├── app/
│   │   ├── api/               # REST routes + WebSocket endpoint
│   │   ├── ingestion/         # Redis subscriber + feature engine
│   │   ├── control/           # ML inference, control loop, cooldown
│   │   ├── storage/           # TimescaleDB writer + audit logger
│   │   ├── gateway/           # WebSocket broadcast manager
│   │   └── ml/models/         # devops_rf_model.pkl
│   └── Dockerfile
│
├── ml/                        # Layer 3 — ML Training Pipeline
│   ├── scripts/
│   │   ├── capture_telemetry.py  # Redis → CSV data capture
│   │   ├── feature_engineer.py   # Rolling feature engineering
│   │   ├── train_model.py        # Random Forest training
│   │   └── evaluate_model.py     # Confusion matrix + accuracy
│   └── data/
│       ├── raw/               # Captured CSVs
│       └── processed/         # Engineered feature DataFrames
│
├── frontend/                  # Layer 4 — Next.js Management Console
│   ├── src/
│   │   ├── app/               # Next.js App Router pages
│   │   ├── components/        # React components
│   │   ├── hooks/             # useWebSocket, useMediaQuery
│   │   ├── stores/            # Zustand fleet state store
│   │   └── lib/               # types, constants, utils
│   └── Dockerfile
│
├── infrastructure/            # Docker orchestration
│   ├── docker-compose.yml     # Base stack (what prod runs, with -f)
│   ├── docker-compose.override.yml # Dev override (auto-loaded locally)
│   ├── README.md              # Dev vs prod usage + secrets setup
│   ├── config/
│   │   ├── redis.conf
│   │   ├── init.sql           # TimescaleDB hypertable setup
│   │   └── init_dev.sql       # Dev-only seed (mounted by the override)
│   ├── scripts/
│   │   └── stress_demo.py     # IMPENDING_CRASH demo script
│   └── test-workloads/
│       └── api/               # Flask stress workload (CPU + memory)
│
└── docs/                      # Architecture + implementation plans
    ├── ARCHITECTURE.md
    └── implementation_plan_layer*.md
```

---

## Tech Stack

| Component | Technology | Purpose |
|-----------|------------|---------|
| Telemetry Agent | **C++** (libcurl, nlohmann/json, hiredis) | Ultra-low overhead Docker socket scraper (32 MB RAM limit) |
| Message Broker | **Redis** Pub/Sub | Fan-in telemetry from all pipeline agents |
| Control Engine | **FastAPI** (Python) | Feature engineering, ML inference, control loop, REST + WebSocket |
| ML Classifier | **Random Forest** (scikit-learn) | 3-class health state prediction (0/1/2) |
| Time-Series DB | **TimescaleDB** (PostgreSQL) | Hypertable for metrics + relational audit log |
| Dashboard | **Next.js 16** + TypeScript | Real-time fleet observability UI |
| State Management | **Zustand** | High-velocity WebSocket update handling (~33 msgs/s) |
| Charts | **Recharts** | Live CPU/memory/network area charts |
| Topology | **React Flow** | Interactive pipeline → container graph |
| Containerization | **Docker Compose** | Full-stack orchestration |

---

## Key Design Decisions

### Why `--workers 1` for Uvicorn?
The feature engine stores per-container rolling deques **in process memory**. Multiple workers = multiple isolated deque sets = incorrect rolling averages. The single worker handles all 33 msgs/sec easily since it's async I/O.

### Why C++ for the agent?
The observer effect — a Python agent collecting metrics would itself consume enough CPU to distort readings. The C++ agent stays under **32 MB RAM / 0.25 CPU cores** at all times.

### Why Zustand Maps instead of plain objects?
`Map<pipeline_id, PipelineState>` gives O(1) lookup and allows shallow cloning of only the **affected pipeline** on every WebSocket message — critical for maintaining 60 FPS React rendering at 33 msgs/sec.

### Why "worst state wins" aggregation?
A single IMPENDING_CRASH container must surface immediately at the pipeline level. The `aggregateHealth()` function short-circuits on the first `IMPENDING_CRASH` it finds — O(1) in the worst case.

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Dashboard shows "Offline" | Backend not started or port 8000 blocked |
| No pipeline cards appear | Agent not running or `PIPELINE_ID` env var not set |
| `IMPENDING_CRASH` not triggering | Check `GET /api/debug/feature-buffers` — buffers need ≥12 points (36s) |
| Cooldown blocking remediations | `DELETE /api/cooldown/{pipeline_id}/{container_id}` to clear |
| Docker build fails | Ensure `output: 'standalone'` in `next.config.ts` |
| TimescaleDB init fails | Delete the `timescaledb_data` volume: `docker volume rm pulse_timescaledb_data` |

---

## License

MIT — see [LICENSE](LICENSE) for details.
