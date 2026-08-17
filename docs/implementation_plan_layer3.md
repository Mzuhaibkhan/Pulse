# Layer 3 — The ML Prediction Pipeline (The Intellect): Implementation Plan

> **Scope:** Data collection, preprocessing, feature engineering, predictive labeling, model training, hyperparameter tuning, evaluation, model export, and integration with Layer 2
> **Target Directory:** `c:\Github\Pulse\Pulse\ml\`, `c:\Github\Pulse\Pulse\infrastructure\scripts\`

---

## Background & Objective

Layer 3 is the intelligence core of Pulse. It operates in two distinct phases:

1. **Offline Training Phase** — Collect raw telemetry from stress tests → preprocess → engineer features → apply predictive labels → train a Random Forest classifier → serialize to `.pkl`
2. **Live Inference Phase** — The trained `.pkl` model is loaded by Layer 2's FastAPI backend at startup and used for real-time predictions (this integration already exists in the Layer 2 plan via `classifier.py`)

This plan covers the **entire Offline Training Phase** end-to-end, from raw data generation to a fully evaluated, production-ready model.

**The ML pipeline flow:**

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  Stress Test  │ ──▶ │  Capture to  │ ──▶ │  Preprocess  │ ──▶ │   Feature    │ ──▶ │  Predictive  │
│  Scripts      │     │  Raw CSV     │     │  & Clean     │     │  Engineering │     │  Labeling    │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
                                                                                           │
                                                                                           ▼
                     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
                     │  Deploy to   │ ◀── │  Serialize   │ ◀── │   Train      │ ◀── │  Train/Test  │
                     │  Layer 2     │     │  to .pkl     │     │  Random      │     │  Split       │
                     │  Backend     │     │  (joblib)    │     │  Forest      │     │  (80/20)     │
                     └──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
```

---

## User Review Required

> [!IMPORTANT]
> **Data Source:** This plan generates training data by running stress tests against the Docker containers provisioned in Layer 1's `docker-compose.yml`. Layer 1 infrastructure (Redis, test containers, C++ agent) must be operational before data collection begins. If Layer 1 is not ready, we include a **synthetic data generator** as a fallback.

> [!IMPORTANT]
> **Notebook vs Scripts:** The architecture specifies both a Jupyter notebook (`feature_engineering.ipynb`) for interactive exploration AND Python scripts for reproducible automation. This plan delivers **both** — the notebook is for development/exploration, and the scripts are the production-grade pipeline.

> [!WARNING]
> **Model output path:** The trained model is serialized to `ml/models/devops_rf_model.pkl` and **automatically copied** to `backend/app/ml/models/devops_rf_model.pkl` so Layer 2 can load it. This creates a deliberate coupling — any retraining must be followed by a backend restart or hot-reload.

---

## Open Questions

> [!IMPORTANT]
> **Q1:** How long should we run the stress tests to collect sufficient training data? The plan defaults to **3 distinct scenarios** (normal operation, gradual ramp, crash injection) running for **30 minutes each**, producing ~600 samples per container per scenario (~1,800 total per container). Is this sufficient or should we plan for longer collection windows?

> [!IMPORTANT]
> **Q2:** The architecture shows `n_estimators=100, max_depth=10` for the Random Forest. Should we run hyperparameter tuning (GridSearchCV) to explore other configurations, or strictly use these values?

> [!IMPORTANT]
> **Q3:** Should the evaluation report include ROC curves and cross-validation scores, or is a simple classification report + confusion matrix sufficient for the project?

> [!IMPORTANT]
> **Q4:** For the predictive labeling, the architecture uses manually specified crash timestamps. Should we also implement **automatic crash detection** (e.g., detect when a container disappears from the telemetry stream, or when CPU/memory hits 100% and flatlines)?

---

## Proposed Changes

This plan is broken into **7 phases**, each producing a testable deliverable.

---

### Phase 1: Python Environment & Project Scaffolding

Set up the ML workspace with all dependencies isolated from the backend.

---

#### [NEW] [requirements.txt](file:///c:/Github/Pulse/Pulse/ml/requirements.txt)

ML-specific dependencies, pinned for reproducibility:

```
# ── Data Processing ──
pandas==2.2.2
numpy==1.26.4

# ── Machine Learning ──
scikit-learn==1.5.1
joblib==1.4.2

# ── Visualization ──
matplotlib==3.9.2
seaborn==0.13.2

# ── Jupyter Notebook ──
jupyter==1.1.1
ipykernel==6.29.5
notebook==7.2.2

# ── Data Capture (Redis subscription) ──
redis==5.1.0

# ── Utilities ──
python-dotenv==1.0.1
tqdm==4.66.5
```

**Why each dependency:**

| Package | Purpose |
|---|---|
| `pandas` | Core data manipulation — rolling windows, groupby, merge, time-series indexing |
| `numpy` | Numerical operations — array manipulation, random seed control |
| `scikit-learn` | RandomForestClassifier, train_test_split, classification_report, confusion_matrix, GridSearchCV |
| `joblib` | Model serialization (`joblib.dump()`) and deserialization (`joblib.load()`) |
| `matplotlib` | Plotting — confusion matrix heatmaps, feature importance charts, time-series plots |
| `seaborn` | Statistical visualization — enhanced heatmaps, distribution plots |
| `jupyter` + `ipykernel` + `notebook` | Interactive notebook environment for exploration and documentation |
| `redis` | Subscribe to live telemetry channels to capture training data |
| `tqdm` | Progress bars for long-running data processing steps |
| `python-dotenv` | Load environment variables from `.env` for Redis connection info |

---

#### [NEW] Complete directory structure

```
ml/
├── notebooks/
│   └── feature_engineering.ipynb       # Interactive exploration notebook
├── scripts/
│   ├── capture_telemetry.py            # Subscribe to Redis, dump to CSV
│   ├── generate_synthetic_data.py      # Fallback: synthetic data generator
│   ├── preprocess.py                   # Raw CSV cleaning & validation
│   ├── feature_engineer.py             # Rolling-window feature computation
│   ├── label_data.py                   # Predictive labeling (3-min windows)
│   ├── train_model.py                  # Model training & serialization
│   └── evaluate.py                     # Model evaluation & reporting
├── data/
│   ├── raw/                            # Raw CSVs captured from telemetry
│   │   └── .gitkeep
│   ├── processed/                      # Cleaned & feature-engineered CSVs
│   │   └── .gitkeep
│   └── labeled/                        # Labeled training-ready CSVs
│       └── .gitkeep
├── models/                             # Trained model artifacts
│   └── .gitkeep
├── reports/                            # Evaluation reports & plots
│   └── .gitkeep
├── requirements.txt
└── README.md
```

---

#### [NEW] [README.md](file:///c:/Github/Pulse/Pulse/ml/README.md)

Documentation for the ML pipeline:

```markdown
# Pulse ML Pipeline — Layer 3

## Quick Start

# 1. Create virtual environment
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
.venv\Scripts\activate     # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the full pipeline
python scripts/capture_telemetry.py    # Capture raw data (or use synthetic)
python scripts/preprocess.py           # Clean raw data
python scripts/feature_engineer.py     # Compute rolling features
python scripts/label_data.py           # Apply predictive labels
python scripts/train_model.py          # Train & export model
python scripts/evaluate.py             # Generate evaluation report

## Pipeline Scripts (run in order)
| Script | Input | Output |
|---|---|---|
| capture_telemetry.py | Redis Pub/Sub stream | data/raw/container_metrics_raw.csv |
| generate_synthetic_data.py | None (fallback) | data/raw/container_metrics_raw.csv |
| preprocess.py | data/raw/*.csv | data/processed/metrics_cleaned.csv |
| feature_engineer.py | data/processed/metrics_cleaned.csv | data/processed/metrics_featured.csv |
| label_data.py | data/processed/metrics_featured.csv | data/labeled/metrics_labeled.csv |
| train_model.py | data/labeled/metrics_labeled.csv | models/devops_rf_model.pkl |
| evaluate.py | models/devops_rf_model.pkl + data | reports/*.png + reports/evaluation.txt |
```

---

### Phase 2: Data Collection Infrastructure

Scripts to generate real-world telemetry data through stress testing.

---

#### [NEW] [stress_test.sh](file:///c:/Github/Pulse/Pulse/infrastructure/scripts/stress_test.sh)

Automated load testing script that generates realistic container stress patterns:

```bash
#!/bin/bash
# ============================================================
# Pulse Stress Test Script
# Generates realistic load patterns against Docker containers
# for ML training data collection.
#
# Usage: ./stress_test.sh [scenario] [duration_minutes]
# Scenarios: normal, ramp, spike, memory_leak
# ============================================================

set -euo pipefail

SCENARIO="${1:-normal}"
DURATION_MIN="${2:-30}"
DURATION_SEC=$((DURATION_MIN * 60))
TARGET_CONTAINER="${3:-test-web}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Stress Test — Scenario: $SCENARIO         "
echo "║  Duration: ${DURATION_MIN} minutes               "
echo "║  Target: $TARGET_CONTAINER                       "
echo "╚══════════════════════════════════════════════════╝"

case "$SCENARIO" in
    normal)
        # Normal traffic — baseline healthy data
        # Light, steady load simulating regular user traffic
        echo "[INFO] Running normal baseline load..."
        docker run --rm --name stress-normal \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout "${DURATION_SEC}s"
        ;;

    ramp)
        # Gradual ramp-up — generates TRANSIENT_SPIKE data
        # CPU increases in 5-minute steps: 10% → 30% → 60% → 90% → 60% → 30%
        echo "[INFO] Running gradual ramp-up scenario..."
        STEP_DURATION=$((DURATION_SEC / 6))
        for WORKERS in 1 2 4 8 4 2; do
            echo "[INFO] Ramp step: $WORKERS CPU workers for ${STEP_DURATION}s"
            docker run --rm --name "stress-ramp-${WORKERS}" \
                --network pulse-net \
                progrium/stress \
                --cpu "$WORKERS" --vm 1 --vm-bytes 128M \
                --timeout "${STEP_DURATION}s" || true
        done
        ;;

    spike)
        # Sudden traffic spike — generates TRANSIENT_SPIKE data
        # Alternates between idle and heavy bursts
        echo "[INFO] Running traffic spike scenario..."
        END_TIME=$(($(date +%s) + DURATION_SEC))
        while [ "$(date +%s)" -lt "$END_TIME" ]; do
            # Idle period: 60 seconds
            echo "[INFO] Idle period (60s)..."
            sleep 60
            # Burst period: 30 seconds of heavy load
            echo "[INFO] SPIKE! Heavy burst (30s)..."
            docker run --rm --name stress-spike \
                --network pulse-net \
                progrium/stress \
                --cpu 4 --vm 2 --vm-bytes 256M \
                --timeout 30s || true
        done
        ;;

    memory_leak)
        # Simulated memory leak — generates IMPENDING_CRASH data
        # Memory grows monotonically until container is killed
        echo "[INFO] Running memory leak scenario..."
        docker run --rm --name stress-memleak \
            --network pulse-net \
            --memory 512m \
            progrium/stress \
            --vm 1 --vm-bytes 64M --vm-keep \
            --timeout "${DURATION_SEC}s" || true
        ;;

    crash)
        # Immediate crash injection — for labeling crash timestamps
        echo "[INFO] Running crash injection..."
        # Phase 1: Normal for 5 minutes
        echo "[INFO] Phase 1: Normal load (5 minutes)..."
        docker run --rm --name stress-pre-crash \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout 300s || true
        # Phase 2: Escalating load for 3 minutes (pre-crash danger zone)
        echo "[INFO] Phase 2: Escalating load (3 minutes — DANGER ZONE)..."
        docker run --rm --name stress-escalate \
            --network pulse-net \
            --memory 256m \
            progrium/stress \
            --cpu 8 --vm 4 --vm-bytes 200M \
            --timeout 180s || true
        # Phase 3: OOM crash
        echo "[INFO] Phase 3: Triggering OOM crash..."
        docker run --rm --name stress-crash \
            --network pulse-net \
            --memory 128m \
            progrium/stress \
            --vm 1 --vm-bytes 256M \
            --timeout 60s || true
        echo "[CRASH] Container killed by OOM at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        ;;

    *)
        echo "Unknown scenario: $SCENARIO"
        echo "Usage: $0 [normal|ramp|spike|memory_leak|crash] [duration_minutes]"
        exit 1
        ;;
esac

echo "[DONE] Stress test scenario '$SCENARIO' completed."
```

---

#### [NEW] [simulate_crash.sh](file:///c:/Github/Pulse/Pulse/infrastructure/scripts/simulate_crash.sh)

Controlled failure injection script — creates known crash events at recorded timestamps:

```bash
#!/bin/bash
# ============================================================
# Pulse Crash Simulation Script
# Runs a controlled sequence of: normal → escalation → crash
# Records exact crash timestamps to a file for predictive labeling.
#
# Usage: ./simulate_crash.sh [num_crashes] [output_file]
# ============================================================

set -euo pipefail

NUM_CRASHES="${1:-3}"
OUTPUT_FILE="${2:-../ml/data/raw/crash_timestamps.txt}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Crash Simulation                          "
echo "║  Planned crashes: $NUM_CRASHES                   "
echo "║  Timestamp log: $OUTPUT_FILE                     "
echo "╚══════════════════════════════════════════════════╝"

# Clear previous timestamps
> "$OUTPUT_FILE"

for i in $(seq 1 "$NUM_CRASHES"); do
    echo ""
    echo "══════════════════════════════════════════════"
    echo "  CRASH SEQUENCE $i / $NUM_CRASHES"
    echo "══════════════════════════════════════════════"

    # Phase 1: Normal operation (5 minutes) — generates healthy data
    NORMAL_DURATION=300
    echo "[PHASE 1] Normal operation for ${NORMAL_DURATION}s..."
    docker run --rm --name "crash-sim-normal-$i" \
        --network pulse-net \
        progrium/stress \
        --cpu 1 --vm 1 --vm-bytes 32M \
        --timeout "${NORMAL_DURATION}s" 2>/dev/null || true

    # Phase 2: Gradual escalation (3 minutes) — this is the DANGER ZONE
    # The ML model must learn to recognize THIS pattern
    ESCALATE_DURATION=180
    echo "[PHASE 2] Escalating load for ${ESCALATE_DURATION}s (DANGER ZONE)..."
    ESCALATE_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-escalate-$i" \
        --network pulse-net \
        --memory 256m \
        progrium/stress \
        --cpu 4 --vm 2 --vm-bytes 200M \
        --timeout "${ESCALATE_DURATION}s" 2>/dev/null || true

    # Phase 3: OOM crash — forced memory exhaustion
    echo "[PHASE 3] Triggering OOM crash..."
    CRASH_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-oom-$i" \
        --network pulse-net \
        --memory 64m \
        progrium/stress \
        --vm 1 --vm-bytes 128M \
        --timeout 30s 2>/dev/null || true

    # Record crash timestamp
    echo "$CRASH_TIME" >> "$OUTPUT_FILE"
    echo "[CRASH $i] Recorded at: $CRASH_TIME"

    # Recovery period (2 minutes) — let the system stabilize
    echo "[RECOVERY] Cooling down for 120s..."
    sleep 120
done

echo ""
echo "╔══════════════════════════════════════════════════╗"
echo "║  All $NUM_CRASHES crash sequences completed       "
echo "║  Crash timestamps saved to: $OUTPUT_FILE         "
echo "╚══════════════════════════════════════════════════╝"
echo ""
echo "Recorded crash timestamps:"
cat "$OUTPUT_FILE"
```

---

#### [NEW] [capture_telemetry.py](file:///c:/Github/Pulse/Pulse/ml/scripts/capture_telemetry.py)

Subscribes to Redis Pub/Sub and captures all telemetry to CSV files:

```python
"""
Pulse Telemetry Capture — Subscribes to Redis and dumps metrics to CSV.

This script runs alongside the stress tests to capture the raw telemetry
stream being published by the C++ agents. It produces the CSV files
that the ML pipeline uses for training.

Usage:
    python capture_telemetry.py --duration 1800 --output data/raw/
    python capture_telemetry.py --duration 0  # 0 = run indefinitely

Prerequisites:
    - Redis must be running (from docker-compose)
    - At least one C++ agent must be publishing to pulse:telemetry:*
"""

import redis
import json
import csv
import os
import sys
import signal
import argparse
from datetime import datetime
from pathlib import Path

# ── Configuration ──
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
CHANNEL_PATTERN = "pulse:telemetry:*"

# CSV column order — matches the architecture's metric payload schema
CSV_COLUMNS = [
    "timestamp",
    "pipeline_id",
    "container_id",
    "container_name",
    "cpu_usage_pct",
    "memory_usage_mb",
    "memory_limit_mb",
    "disk_read_bytes",
    "disk_write_bytes",
    "network_rx_bytes",
    "network_tx_bytes",
    "tcp_connections",
    "packet_drops",
]


def parse_args():
    parser = argparse.ArgumentParser(description="Capture telemetry to CSV")
    parser.add_argument("--duration", type=int, default=1800,
                        help="Capture duration in seconds (0=indefinite)")
    parser.add_argument("--output", type=str, default="data/raw",
                        help="Output directory for CSV files")
    parser.add_argument("--redis-host", type=str, default=REDIS_HOST)
    parser.add_argument("--redis-port", type=int, default=REDIS_PORT)
    return parser.parse_args()


def flatten_payload(raw: dict) -> dict:
    """Flatten the nested JSON payload into a flat dict for CSV writing.

    Input format (from C++ agent):
    {
        "pipeline_id": "dev-local",
        "container_id": "abc123",
        "container_name": "test-web",
        "timestamp": "2026-08-15T01:15:03.412Z",
        "metrics": {
            "cpu_usage_pct": 72.4,
            "memory_usage_mb": 512.8,
            ...
        }
    }

    Output format (flat dict for CSV):
    {
        "timestamp": "2026-08-15T01:15:03.412Z",
        "pipeline_id": "dev-local",
        "container_id": "abc123",
        "container_name": "test-web",
        "cpu_usage_pct": 72.4,
        "memory_usage_mb": 512.8,
        ...
    }
    """
    metrics = raw.get("metrics", {})
    return {
        "timestamp": raw.get("timestamp"),
        "pipeline_id": raw.get("pipeline_id"),
        "container_id": raw.get("container_id"),
        "container_name": raw.get("container_name"),
        **metrics,
    }


def main():
    args = parse_args()
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate unique filename with timestamp
    start_time = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"container_metrics_raw_{start_time}.csv"

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse Telemetry Capture                         ")
    print(f"║  Redis: {args.redis_host}:{args.redis_port}      ")
    print(f"║  Pattern: {CHANNEL_PATTERN}                      ")
    print(f"║  Output: {output_file}                           ")
    print(f"║  Duration: {'indefinite' if args.duration == 0 else f'{args.duration}s'}")
    print(f"╚══════════════════════════════════════════════════╝")

    # Connect to Redis
    r = redis.Redis(host=args.redis_host, port=args.redis_port,
                    decode_responses=True)
    pubsub = r.pubsub()
    pubsub.psubscribe(CHANNEL_PATTERN)

    # Open CSV file
    csv_file = open(output_file, "w", newline="")
    writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
    writer.writeheader()

    # Graceful shutdown handler
    running = True
    count = 0

    def shutdown(sig, frame):
        nonlocal running
        running = False
        print(f"\n[SHUTDOWN] Captured {count} metrics to {output_file}")

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # Start capture
    start = datetime.utcnow()
    print(f"[{start.isoformat()}] Listening for metrics...")

    for message in pubsub.listen():
        if not running:
            break

        # Check duration limit
        if args.duration > 0:
            elapsed = (datetime.utcnow() - start).total_seconds()
            if elapsed >= args.duration:
                print(f"[DONE] Duration limit reached ({args.duration}s)")
                break

        if message["type"] != "pmessage":
            continue

        try:
            raw = json.loads(message["data"])
            flat = flatten_payload(raw)
            writer.writerow(flat)
            csv_file.flush()  # flush after each write for safety
            count += 1

            if count % 100 == 0:
                print(f"  [{datetime.utcnow().isoformat()}] "
                      f"Captured {count} metrics...")

        except (json.JSONDecodeError, KeyError) as e:
            print(f"  [WARN] Skipping malformed message: {e}")

    csv_file.close()
    pubsub.punsubscribe(CHANNEL_PATTERN)
    pubsub.close()

    print(f"\n═══════════════════════════════════════════════════")
    print(f"  Total metrics captured: {count}")
    print(f"  Output file: {output_file}")
    print(f"  File size: {output_file.stat().st_size / 1024:.1f} KB")
    print(f"═══════════════════════════════════════════════════")


if __name__ == "__main__":
    main()
```

---

#### [NEW] [generate_synthetic_data.py](file:///c:/Github/Pulse/Pulse/ml/scripts/generate_synthetic_data.py)

Fallback synthetic data generator — creates realistic training data without live infrastructure:

```python
"""
Pulse Synthetic Data Generator — Creates realistic telemetry data
for ML training when live infrastructure is not available.

Generates 3 scenarios:
1. HEALTHY: Normal baseline operation (~70% of data)
2. TRANSIENT_SPIKE: Brief CPU spikes that recover (~15% of data)
3. PRE-CRASH: Escalating resource exhaustion ending in OOM (~15% of data)

Usage:
    python generate_synthetic_data.py --samples 5000 --output data/raw/

Output:
    data/raw/container_metrics_raw.csv
    data/raw/crash_timestamps.txt
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import argparse

def generate_healthy_data(n_samples, start_time, pipeline_id, container_id):
    """Generate normal operating metrics with minor noise."""
    timestamps = [start_time + timedelta(seconds=i*3) for i in range(n_samples)]
    return pd.DataFrame({
        "timestamp": timestamps,
        "pipeline_id": pipeline_id,
        "container_id": container_id,
        "container_name": f"container-{container_id[:8]}",
        "cpu_usage_pct": np.clip(np.random.normal(35, 12, n_samples), 1, 85),
        "memory_usage_mb": np.clip(np.random.normal(256, 40, n_samples), 50, 450),
        "memory_limit_mb": 1024.0,
        "disk_read_bytes": np.random.randint(1000, 50000, n_samples),
        "disk_write_bytes": np.random.randint(500, 30000, n_samples),
        "network_rx_bytes": np.random.randint(5000, 200000, n_samples),
        "network_tx_bytes": np.random.randint(3000, 100000, n_samples),
        "tcp_connections": np.random.randint(20, 100, n_samples),
        "packet_drops": np.random.choice([0, 0, 0, 0, 1], n_samples),
    })

def generate_spike_data(n_samples, start_time, pipeline_id, container_id):
    """Generate transient spike pattern — high CPU that recovers."""
    base = generate_healthy_data(n_samples, start_time, pipeline_id, container_id)
    # Insert 2-3 spike bursts
    n_spikes = np.random.randint(2, 4)
    for _ in range(n_spikes):
        spike_start = np.random.randint(0, n_samples - 30)
        spike_len = np.random.randint(10, 30)
        spike_end = min(spike_start + spike_len, n_samples)
        # CPU spikes to 85-98%
        base.loc[spike_start:spike_end, "cpu_usage_pct"] = \
            np.random.uniform(85, 98, spike_end - spike_start + 1)
        # Network also spikes
        base.loc[spike_start:spike_end, "network_rx_bytes"] = \
            np.random.randint(500000, 2000000, spike_end - spike_start + 1)
    return base

def generate_crash_data(n_samples, start_time, pipeline_id, container_id):
    """Generate pre-crash escalation pattern ending in resource exhaustion.

    Pattern:
    - First 60% of samples: Normal operation
    - Next 20%: Gradual escalation (monotonically rising CPU + memory)
    - Final 20%: Critical zone (CPU > 95%, memory approaching limit)
    """
    base = generate_healthy_data(n_samples, start_time, pipeline_id, container_id)
    escalation_start = int(n_samples * 0.6)
    critical_start = int(n_samples * 0.8)

    # Gradual escalation phase
    for i in range(escalation_start, critical_start):
        progress = (i - escalation_start) / (critical_start - escalation_start)
        base.loc[i, "cpu_usage_pct"] = 50 + progress * 40 + np.random.normal(0, 3)
        base.loc[i, "memory_usage_mb"] = 300 + progress * 500 + np.random.normal(0, 10)
        base.loc[i, "network_rx_bytes"] = int(100000 + progress * 900000)

    # Critical phase — resources maxed out
    for i in range(critical_start, n_samples):
        progress = (i - critical_start) / (n_samples - critical_start)
        base.loc[i, "cpu_usage_pct"] = 92 + progress * 7 + np.random.normal(0, 1)
        base.loc[i, "memory_usage_mb"] = 800 + progress * 200 + np.random.normal(0, 5)
        base.loc[i, "tcp_connections"] = int(150 + progress * 200)
        base.loc[i, "packet_drops"] = int(progress * 15)

    # Clamp values
    base["cpu_usage_pct"] = base["cpu_usage_pct"].clip(1, 100)
    base["memory_usage_mb"] = base["memory_usage_mb"].clip(50, 1024)

    return base

def main():
    parser = argparse.ArgumentParser(description="Generate synthetic telemetry")
    parser.add_argument("--samples", type=int, default=5000,
                        help="Total samples to generate")
    parser.add_argument("--output", type=str, default="data/raw")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    np.random.seed(args.seed)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    start_time = datetime(2026, 8, 15, 10, 0, 0)
    pipeline_id = "dev-local"

    # Generate data for 3 containers with different patterns
    healthy_samples = int(args.samples * 0.50)
    spike_samples = int(args.samples * 0.25)
    crash_samples = int(args.samples * 0.25)

    print(f"Generating {args.samples} synthetic telemetry samples...")
    print(f"  Healthy: {healthy_samples}")
    print(f"  Spike:   {spike_samples}")
    print(f"  Crash:   {crash_samples}")

    dfs = []

    # Container 1: Healthy baseline
    dfs.append(generate_healthy_data(
        healthy_samples, start_time, pipeline_id, "container-healthy-001"
    ))

    # Container 2: Transient spikes
    t2 = start_time + timedelta(seconds=healthy_samples * 3)
    dfs.append(generate_spike_data(
        spike_samples, t2, pipeline_id, "container-spike-002"
    ))

    # Container 3: Pre-crash escalation (multiple crash events)
    crash_timestamps = []
    crash_per_event = crash_samples // 3  # 3 crash events
    t3 = t2 + timedelta(seconds=spike_samples * 3)
    for crash_i in range(3):
        crash_start = t3 + timedelta(seconds=crash_i * (crash_per_event * 3 + 600))
        crash_df = generate_crash_data(
            crash_per_event, crash_start, pipeline_id, "container-crash-003"
        )
        dfs.append(crash_df)
        # Record crash timestamp (end of each crash sequence)
        crash_time = crash_start + timedelta(seconds=crash_per_event * 3)
        crash_timestamps.append(crash_time.strftime("%Y-%m-%dT%H:%M:%SZ"))

    # Combine all data
    full_df = pd.concat(dfs, ignore_index=True)
    full_df = full_df.sort_values("timestamp").reset_index(drop=True)

    # Save CSV
    csv_path = output_dir / "container_metrics_raw.csv"
    full_df.to_csv(csv_path, index=False)
    print(f"\nSaved {len(full_df)} samples to {csv_path}")
    print(f"  File size: {csv_path.stat().st_size / 1024:.1f} KB")
    print(f"  Time span: {full_df['timestamp'].iloc[0]} → {full_df['timestamp'].iloc[-1]}")

    # Save crash timestamps
    crash_file = output_dir / "crash_timestamps.txt"
    with open(crash_file, "w") as f:
        for ts in crash_timestamps:
            f.write(ts + "\n")
    print(f"\nSaved {len(crash_timestamps)} crash timestamps to {crash_file}")
    for ts in crash_timestamps:
        print(f"  💥 {ts}")

if __name__ == "__main__":
    main()
```

---

### Phase 3: Raw Data Preprocessing

Clean and validate the captured telemetry data.

---

#### [NEW] [preprocess.py](file:///c:/Github/Pulse/Pulse/ml/scripts/preprocess.py)

```python
"""
Pulse Data Preprocessor — Cleans and validates raw telemetry CSVs.

Steps:
1. Load all CSV files from data/raw/
2. Parse timestamps to datetime
3. Sort chronologically
4. Validate column completeness
5. Remove duplicates
6. Handle missing values (forward-fill for time-series continuity)
7. Cast column types
8. Report data quality statistics
9. Save cleaned output

Usage:
    python preprocess.py
    python preprocess.py --input data/raw/ --output data/processed/

Input:  data/raw/container_metrics_raw*.csv
Output: data/processed/metrics_cleaned.csv
"""

import pandas as pd
import numpy as np
import glob
from pathlib import Path
import argparse
import sys

# Expected columns from the C++ agent's JSON schema
EXPECTED_COLUMNS = [
    "timestamp", "pipeline_id", "container_id", "container_name",
    "cpu_usage_pct", "memory_usage_mb", "memory_limit_mb",
    "disk_read_bytes", "disk_write_bytes",
    "network_rx_bytes", "network_tx_bytes",
    "tcp_connections", "packet_drops",
]

NUMERIC_COLUMNS = [
    "cpu_usage_pct", "memory_usage_mb", "memory_limit_mb",
    "disk_read_bytes", "disk_write_bytes",
    "network_rx_bytes", "network_tx_bytes",
    "tcp_connections", "packet_drops",
]


def main():
    parser = argparse.ArgumentParser(description="Preprocess raw telemetry")
    parser.add_argument("--input", type=str, default="data/raw")
    parser.add_argument("--output", type=str, default="data/processed")
    args = parser.parse_args()

    input_dir = Path(args.input)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Step 1: Load all raw CSV files ──
    csv_files = sorted(glob.glob(str(input_dir / "container_metrics_raw*.csv")))
    if not csv_files:
        print(f"[ERROR] No CSV files found in {input_dir}")
        sys.exit(1)

    print(f"[Step 1] Loading {len(csv_files)} CSV file(s)...")
    dfs = [pd.read_csv(f) for f in csv_files]
    df = pd.concat(dfs, ignore_index=True)
    print(f"  Total rows loaded: {len(df)}")

    # ── Step 2: Validate columns ──
    print(f"[Step 2] Validating columns...")
    missing_cols = set(EXPECTED_COLUMNS) - set(df.columns)
    if missing_cols:
        print(f"  [ERROR] Missing columns: {missing_cols}")
        sys.exit(1)
    extra_cols = set(df.columns) - set(EXPECTED_COLUMNS)
    if extra_cols:
        print(f"  [INFO] Extra columns (will keep): {extra_cols}")
    print(f"  ✅ All {len(EXPECTED_COLUMNS)} expected columns present")

    # ── Step 3: Parse timestamps ──
    print(f"[Step 3] Parsing timestamps...")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    print(f"  Time range: {df['timestamp'].min()} → {df['timestamp'].max()}")

    # ── Step 4: Sort chronologically ──
    print(f"[Step 4] Sorting by timestamp...")
    df = df.sort_values("timestamp").reset_index(drop=True)

    # ── Step 5: Remove duplicates ──
    before = len(df)
    df = df.drop_duplicates(
        subset=["timestamp", "pipeline_id", "container_id"],
        keep="first",
    )
    dupes_removed = before - len(df)
    print(f"[Step 5] Removed {dupes_removed} duplicate rows")

    # ── Step 6: Handle missing values ──
    print(f"[Step 6] Handling missing values...")
    null_counts = df[NUMERIC_COLUMNS].isnull().sum()
    total_nulls = null_counts.sum()
    if total_nulls > 0:
        print(f"  Found {total_nulls} null values:")
        for col, count in null_counts[null_counts > 0].items():
            print(f"    {col}: {count} nulls")
        # Forward-fill within each (pipeline, container) group
        df[NUMERIC_COLUMNS] = df.groupby(
            ["pipeline_id", "container_id"]
        )[NUMERIC_COLUMNS].transform(lambda x: x.fillna(method="ffill"))
        # Any remaining NaN (at start of group) → fill with 0
        df[NUMERIC_COLUMNS] = df[NUMERIC_COLUMNS].fillna(0)
        print(f"  ✅ Nulls resolved via forward-fill + zero-fill")
    else:
        print(f"  ✅ No missing values")

    # ── Step 7: Type casting ──
    print(f"[Step 7] Casting column types...")
    df["cpu_usage_pct"] = df["cpu_usage_pct"].astype(float)
    df["memory_usage_mb"] = df["memory_usage_mb"].astype(float)
    df["memory_limit_mb"] = df["memory_limit_mb"].astype(float)
    for col in ["disk_read_bytes", "disk_write_bytes",
                "network_rx_bytes", "network_tx_bytes",
                "tcp_connections", "packet_drops"]:
        df[col] = df[col].astype(int)

    # ── Step 8: Data quality report ──
    print(f"\n{'='*60}")
    print(f"  DATA QUALITY REPORT")
    print(f"{'='*60}")
    print(f"  Total samples: {len(df)}")
    print(f"  Unique pipelines: {df['pipeline_id'].nunique()}")
    print(f"  Unique containers: {df['container_id'].nunique()}")
    print(f"  Time span: {(df['timestamp'].max() - df['timestamp'].min())}")
    print(f"  Avg samples per container: "
          f"{len(df) / df['container_id'].nunique():.0f}")
    print(f"\n  Per-metric statistics:")
    print(df[NUMERIC_COLUMNS].describe().to_string())
    print(f"{'='*60}\n")

    # ── Step 9: Save cleaned output ──
    output_file = output_dir / "metrics_cleaned.csv"
    df.to_csv(output_file, index=False)
    print(f"[Step 9] Saved cleaned data to {output_file}")
    print(f"  File size: {output_file.stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
```

---

### Phase 4: Feature Engineering Pipeline

Compute the 5 rolling-window features defined in the architecture.

---

#### [NEW] [feature_engineer.py](file:///c:/Github/Pulse/Pulse/ml/scripts/feature_engineer.py)

```python
"""
Pulse Feature Engineering Pipeline — Transforms raw metrics into
temporally-aware feature vectors for the ML model.

Features computed (from architecture spec):
┌───────────────────┬───────────────────────────────────┬─────────────┬───────────────────────┐
│ Feature           │ Formula                           │ Window      │ Purpose               │
├───────────────────┼───────────────────────────────────┼─────────────┼───────────────────────┤
│ cpu_1m_avg        │ Rolling mean of cpu_usage_pct     │ 20 samples  │ Smooths short-term    │
│                   │                                   │ (~1 min)    │ noise                 │
│ cpu_5m_avg        │ Rolling mean of cpu_usage_pct     │ 100 samples │ Captures sustained    │
│                   │                                   │ (~5 min)    │ load trends           │
│ mem_30s_delta     │ diff(memory_usage_mb, periods=10) │ 10 samples  │ Detects memory leaks  │
│                   │                                   │ (~30 sec)   │ (monotonic rise)      │
│ net_rx_1m_std     │ Rolling std of network_rx_bytes   │ 20 samples  │ Detects traffic spike │
│                   │                                   │ (~1 min)    │ volatility            │
│ cpu_mem_ratio     │ cpu_usage_pct / memory_usage_pct  │ Instant     │ Identifies resource   │
│                   │                                   │             │ imbalance             │
└───────────────────┴───────────────────────────────────┴─────────────┴───────────────────────┘

CRITICAL: All features are computed PER (pipeline_id, container_id) pair.
          No cross-contamination between pipelines or containers.

Usage:
    python feature_engineer.py
    python feature_engineer.py --input data/processed/metrics_cleaned.csv

Input:  data/processed/metrics_cleaned.csv
Output: data/processed/metrics_featured.csv
"""

import pandas as pd
import numpy as np
from pathlib import Path
import argparse
from tqdm import tqdm

# Window sizes (in number of 3-second samples)
WINDOW_1M = 20      # 20 × 3s = 60 seconds = 1 minute
WINDOW_5M = 100     # 100 × 3s = 300 seconds = 5 minutes
WINDOW_30S = 10     # 10 × 3s = 30 seconds


def compute_features_for_group(group_df: pd.DataFrame) -> pd.DataFrame:
    """Compute all 5 features for a single (pipeline_id, container_id) group.

    This function is applied independently to each container's data,
    ensuring strict isolation between pipelines.

    Args:
        group_df: DataFrame containing metrics for ONE container, sorted by time

    Returns:
        DataFrame with original columns + 5 new feature columns
    """
    df = group_df.copy()

    # ── Feature 1: cpu_1m_avg ──
    # Rolling mean of cpu_usage_pct over ~1 minute (20 samples)
    # Purpose: Smooths short-term CPU jitter to reveal sustained load
    df["cpu_1m_avg"] = df["cpu_usage_pct"].rolling(
        window=WINDOW_1M, min_periods=1
    ).mean()

    # ── Feature 2: cpu_5m_avg ──
    # Rolling mean of cpu_usage_pct over ~5 minutes (100 samples)
    # Purpose: Captures longer-term sustained load trends
    df["cpu_5m_avg"] = df["cpu_usage_pct"].rolling(
        window=WINDOW_5M, min_periods=1
    ).mean()

    # ── Feature 3: mem_30s_delta ──
    # Memory change over ~30 seconds (diff over 10 samples)
    # Purpose: Positive = memory growing (leak), negative = memory freeing
    df["mem_30s_delta"] = df["memory_usage_mb"].diff(periods=WINDOW_30S)

    # ── Feature 4: net_rx_1m_std ──
    # Rolling standard deviation of network_rx_bytes over ~1 minute
    # Purpose: High std = volatile traffic (spike detection)
    df["net_rx_1m_std"] = df["network_rx_bytes"].rolling(
        window=WINDOW_1M, min_periods=1
    ).std()

    # ── Feature 5: cpu_mem_ratio ──
    # Instantaneous ratio: cpu_usage_pct / memory_usage_pct
    # Purpose: High = CPU-bound, Low = memory-bound (resource imbalance)
    memory_pct = (df["memory_usage_mb"] / df["memory_limit_mb"]) * 100.0
    memory_pct = memory_pct.replace(0, np.nan)  # avoid division by zero
    df["cpu_mem_ratio"] = df["cpu_usage_pct"] / memory_pct

    return df


def main():
    parser = argparse.ArgumentParser(description="Feature engineering pipeline")
    parser.add_argument("--input", type=str,
                        default="data/processed/metrics_cleaned.csv")
    parser.add_argument("--output", type=str,
                        default="data/processed/metrics_featured.csv")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Load cleaned data
    print(f"[Step 1] Loading cleaned data from {input_path}...")
    df = pd.read_csv(input_path, parse_dates=["timestamp"])
    df = df.sort_values(["pipeline_id", "container_id", "timestamp"])
    print(f"  Loaded {len(df)} samples across "
          f"{df['container_id'].nunique()} containers")

    # Compute features PER (pipeline_id, container_id) pair
    print(f"[Step 2] Computing features per (pipeline, container) pair...")
    groups = df.groupby(["pipeline_id", "container_id"])
    featured_dfs = []

    for (pid, cid), group in tqdm(groups, desc="  Processing"):
        featured_group = compute_features_for_group(group)
        featured_dfs.append(featured_group)

    df_featured = pd.concat(featured_dfs, ignore_index=True)

    # Handle NaN values created by rolling windows at the start
    print(f"[Step 3] Handling NaN values from rolling windows...")
    nan_before = df_featured[["cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta",
                               "net_rx_1m_std", "cpu_mem_ratio"]].isnull().sum()
    print(f"  NaN counts before fill:")
    for col, cnt in nan_before.items():
        print(f"    {col}: {cnt}")

    # Fill NaN: mem_30s_delta starts with NaN (first 10 samples have no diff)
    df_featured["mem_30s_delta"] = df_featured["mem_30s_delta"].fillna(0.0)
    df_featured["net_rx_1m_std"] = df_featured["net_rx_1m_std"].fillna(0.0)
    df_featured["cpu_mem_ratio"] = df_featured["cpu_mem_ratio"].fillna(0.0)

    # Drop rows where BOTH cpu averages are still NaN (should be 0 after min_periods=1)
    df_featured = df_featured.dropna(subset=["cpu_1m_avg", "cpu_5m_avg"])

    # Report feature statistics
    feature_cols = ["cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta",
                    "net_rx_1m_std", "cpu_mem_ratio"]
    print(f"\n{'='*60}")
    print(f"  FEATURE ENGINEERING REPORT")
    print(f"{'='*60}")
    print(f"  Total samples after feature engineering: {len(df_featured)}")
    print(f"  Features computed: {feature_cols}")
    print(f"\n  Feature statistics:")
    print(df_featured[feature_cols].describe().round(4).to_string())
    print(f"{'='*60}\n")

    # Save
    df_featured.to_csv(output_path, index=False)
    print(f"[Step 4] Saved featured data to {output_path}")
    print(f"  File size: {output_path.stat().st_size / 1024:.1f} KB")
    print(f"  Columns: {list(df_featured.columns)}")


if __name__ == "__main__":
    main()
```

---

### Phase 5: Predictive Labeling

Apply the 3-minute pre-crash window labeling strategy.

---

#### [NEW] [label_data.py](file:///c:/Github/Pulse/Pulse/ml/scripts/label_data.py)

```python
"""
Pulse Predictive Labeler — Applies the 3-state classification labels.

LABELING STRATEGY (from architecture):

Timeline:  ──────────[healthy]──────────[⚠️ 3 min danger zone]──[💥 CRASH]──
Labels:    ────────── 0 ────────────────── 2 ──────────────────── (event) ──

States:
  0 = HEALTHY            Normal operating range
  1 = TRANSIENT_SPIKE    High CPU, but recovers naturally (no action needed)
  2 = IMPENDING_CRASH    Sustained exhaustion → failure within 3 minutes

The key insight: We label the 3 minutes BEFORE a crash as state 2,
not the crash itself. This teaches the model to recognize PRECURSORS
to failure, enabling proactive remediation.

Usage:
    python label_data.py
    python label_data.py --crash-file data/raw/crash_timestamps.txt

Input:  data/processed/metrics_featured.csv + data/raw/crash_timestamps.txt
Output: data/labeled/metrics_labeled.csv
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import timedelta
import argparse

# Labeling thresholds
DANGER_WINDOW_MINUTES = 3       # 3-minute pre-crash window → label as 2
TRANSIENT_CPU_THRESHOLD = 90    # CPU > 90% but NOT in danger zone → label as 1
CRASH_CPU_THRESHOLD = 98        # Auto-detect: CPU ≥ 98% sustained
CRASH_MEMORY_THRESHOLD = 0.95   # Auto-detect: Memory ≥ 95% of limit


def load_crash_timestamps(crash_file: Path) -> list:
    """Load manually recorded crash timestamps from file.

    File format: one ISO 8601 timestamp per line
    Example:
        2026-08-15T10:15:00Z
        2026-08-15T11:42:00Z
    """
    if not crash_file.exists():
        print(f"  [WARN] Crash timestamp file not found: {crash_file}")
        return []

    timestamps = []
    with open(crash_file) as f:
        for line in f:
            line = line.strip()
            if line:
                timestamps.append(pd.Timestamp(line))
    print(f"  Loaded {len(timestamps)} crash timestamps from file")
    return timestamps


def auto_detect_crashes(df: pd.DataFrame) -> list:
    """Automatically detect crash events from telemetry patterns.

    Detection rules:
    1. CPU ≥ 98% for 5+ consecutive samples AND memory ≥ 95% of limit
    2. Container disappears from telemetry (gap > 30 seconds)
    """
    crash_times = []

    for (pid, cid), group in df.groupby(["pipeline_id", "container_id"]):
        group = group.sort_values("timestamp")

        # Rule 1: CPU + Memory threshold
        memory_pct = group["memory_usage_mb"] / group["memory_limit_mb"]
        cpu_critical = group["cpu_usage_pct"] >= CRASH_CPU_THRESHOLD
        mem_critical = memory_pct >= CRASH_MEMORY_THRESHOLD

        combined = cpu_critical & mem_critical

        # Find runs of 5+ consecutive critical samples
        runs = combined.astype(int).groupby(
            (combined != combined.shift()).cumsum()
        )
        for _, run in runs:
            if run.sum() >= 5:  # 5 consecutive = 15 seconds sustained
                crash_idx = run.index[-1]
                crash_time = group.loc[crash_idx, "timestamp"]
                crash_times.append(crash_time)

        # Rule 2: Telemetry gaps (container disappeared)
        time_diffs = group["timestamp"].diff()
        gaps = time_diffs[time_diffs > timedelta(seconds=30)]
        for idx in gaps.index:
            gap_time = group.loc[idx, "timestamp"]
            crash_times.append(gap_time)

    return sorted(set(crash_times))


def main():
    parser = argparse.ArgumentParser(description="Predictive labeling pipeline")
    parser.add_argument("--input", type=str,
                        default="data/processed/metrics_featured.csv")
    parser.add_argument("--output", type=str,
                        default="data/labeled/metrics_labeled.csv")
    parser.add_argument("--crash-file", type=str,
                        default="data/raw/crash_timestamps.txt")
    parser.add_argument("--auto-detect", action="store_true", default=True,
                        help="Enable automatic crash detection")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    crash_file = Path(args.crash_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Load featured data
    print(f"[Step 1] Loading featured data from {input_path}...")
    df = pd.read_csv(input_path, parse_dates=["timestamp"])
    print(f"  Loaded {len(df)} samples")

    # ── Step 2: Collect crash timestamps ──
    print(f"[Step 2] Collecting crash timestamps...")

    crash_timestamps = load_crash_timestamps(crash_file)

    if args.auto_detect:
        print(f"  Running auto-detection...")
        auto_crashes = auto_detect_crashes(df)
        print(f"  Auto-detected {len(auto_crashes)} crash events")
        # Merge manual + auto-detected, remove duplicates within 60s
        all_crashes = sorted(set(crash_timestamps + auto_crashes))
        # Deduplicate crashes within 60 seconds of each other
        if all_crashes:
            deduped = [all_crashes[0]]
            for ct in all_crashes[1:]:
                if (ct - deduped[-1]).total_seconds() > 60:
                    deduped.append(ct)
            crash_timestamps = deduped
        else:
            crash_timestamps = all_crashes

    print(f"  Total crash events: {len(crash_timestamps)}")
    for i, ct in enumerate(crash_timestamps):
        print(f"    💥 Crash {i+1}: {ct}")

    # ── Step 3: Initialize all labels as HEALTHY (0) ──
    print(f"[Step 3] Initializing labels...")
    df["system_state"] = 0  # 0 = HEALTHY

    # ── Step 4: Label IMPENDING_CRASH (2) ──
    # The 3-minute window BEFORE each crash
    print(f"[Step 4] Labeling IMPENDING_CRASH (state=2) zones...")
    crash_labeled = 0
    for crash_time in crash_timestamps:
        danger_start = crash_time - timedelta(minutes=DANGER_WINDOW_MINUTES)
        danger_mask = (df["timestamp"] >= danger_start) & (df["timestamp"] < crash_time)
        count = danger_mask.sum()
        df.loc[danger_mask, "system_state"] = 2
        crash_labeled += count
        print(f"    Danger zone: {danger_start} → {crash_time} "
              f"({count} samples labeled)")

    print(f"  Total IMPENDING_CRASH samples: {crash_labeled}")

    # ── Step 5: Label TRANSIENT_SPIKE (1) ──
    # High CPU but NOT in a danger zone
    print(f"[Step 5] Labeling TRANSIENT_SPIKE (state=1) zones...")
    transient_mask = (
        (df["cpu_usage_pct"] > TRANSIENT_CPU_THRESHOLD) &
        (df["system_state"] != 2)  # Don't overwrite crash labels!
    )
    transient_count = transient_mask.sum()
    df.loc[transient_mask, "system_state"] = 1
    print(f"  Total TRANSIENT_SPIKE samples: {transient_count}")

    # ── Step 6: Report class distribution ──
    print(f"\n{'='*60}")
    print(f"  LABELING REPORT")
    print(f"{'='*60}")
    distribution = df["system_state"].value_counts().sort_index()
    total = len(df)
    state_names = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}
    for state, count in distribution.items():
        pct = count / total * 100
        name = state_names.get(state, "UNKNOWN")
        bar = "█" * int(pct / 2)
        print(f"  State {state} ({name:17s}): {count:6d} ({pct:5.1f}%) {bar}")
    print(f"  {'─'*50}")
    print(f"  Total: {total}")
    print(f"{'='*60}\n")

    # Validate: we must have at least some samples of each class
    for state in [0, 1, 2]:
        if state not in distribution.index:
            print(f"  [WARN] No samples for state {state} ({state_names[state]})!")
            print(f"         The model cannot learn this class.")

    # Save labeled data
    df.to_csv(output_path, index=False)
    print(f"[Step 6] Saved labeled data to {output_path}")
    print(f"  File size: {output_path.stat().st_size / 1024:.1f} KB")
    print(f"  Columns: {list(df.columns)}")


if __name__ == "__main__":
    main()
```

---

### Phase 6: Model Training & Export

Train the Random Forest classifier and serialize it for Layer 2.

---

#### [NEW] [train_model.py](file:///c:/Github/Pulse/Pulse/ml/scripts/train_model.py)

```python
"""
Pulse Model Training Pipeline — Trains and exports the Random Forest classifier.

Architecture specification:
  - Algorithm: RandomForestClassifier
  - n_estimators: 100
  - max_depth: 10
  - Train/test split: 80/20, NO shuffle (time-series: preserve temporal order)
  - Features: [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]
  - Target: system_state (0=healthy, 1=transient, 2=impending_crash)
  - Serialization: joblib.dump()

Usage:
    python train_model.py
    python train_model.py --tune   # Run GridSearchCV hyperparameter tuning

Input:  data/labeled/metrics_labeled.csv
Output: models/devops_rf_model.pkl
        (also copies to ../backend/app/ml/models/devops_rf_model.pkl)
"""

import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split, GridSearchCV
from sklearn.metrics import classification_report, accuracy_score
import joblib
from pathlib import Path
import argparse
import json
import shutil
from datetime import datetime

# Feature columns (MUST match the order expected by Layer 2's classifier.py)
FEATURE_COLUMNS = [
    "cpu_1m_avg",
    "cpu_5m_avg",
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
]

TARGET_COLUMN = "system_state"

STATE_NAMES = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}

# Default hyperparameters from architecture
DEFAULT_PARAMS = {
    "n_estimators": 100,
    "max_depth": 10,
    "random_state": 42,
    "n_jobs": -1,           # use all CPU cores
    "class_weight": "balanced",  # handle class imbalance
}

# Hyperparameter grid for GridSearchCV
TUNING_GRID = {
    "n_estimators": [50, 100, 200],
    "max_depth": [5, 10, 15, 20, None],
    "min_samples_split": [2, 5, 10],
    "min_samples_leaf": [1, 2, 4],
    "class_weight": ["balanced", None],
}


def main():
    parser = argparse.ArgumentParser(description="Train Random Forest classifier")
    parser.add_argument("--input", type=str,
                        default="data/labeled/metrics_labeled.csv")
    parser.add_argument("--output", type=str,
                        default="models/devops_rf_model.pkl")
    parser.add_argument("--tune", action="store_true", default=False,
                        help="Run GridSearchCV hyperparameter tuning")
    parser.add_argument("--test-size", type=float, default=0.2,
                        help="Test set fraction (default: 0.2 = 80/20 split)")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # ── Step 1: Load labeled data ──
    print(f"[Step 1] Loading labeled data from {input_path}...")
    df = pd.read_csv(input_path, parse_dates=["timestamp"])
    df = df.sort_values("timestamp")
    print(f"  Total samples: {len(df)}")
    print(f"  Class distribution:")
    for state, count in df[TARGET_COLUMN].value_counts().sort_index().items():
        print(f"    {state} ({STATE_NAMES[state]}): {count}")

    # ── Step 2: Prepare feature matrix and target vector ──
    print(f"[Step 2] Preparing features and target...")
    X = df[FEATURE_COLUMNS].copy()
    y = df[TARGET_COLUMN].copy()

    # Validate no NaN in features
    nan_count = X.isnull().sum().sum()
    if nan_count > 0:
        print(f"  [WARN] {nan_count} NaN values in features — filling with 0")
        X = X.fillna(0)

    print(f"  Feature matrix shape: {X.shape}")
    print(f"  Target vector shape: {y.shape}")

    # ── Step 3: Time-series aware train/test split ──
    # CRITICAL: shuffle=False preserves temporal order
    # This prevents data leakage where future data trains the model
    # that predicts past events
    print(f"[Step 3] Splitting data (train={1-args.test_size:.0%} / "
          f"test={args.test_size:.0%}, shuffle=False)...")
    X_train, X_test, y_train, y_test = train_test_split(
        X, y,
        test_size=args.test_size,
        shuffle=False,          # TEMPORAL ORDER PRESERVED
        random_state=42,
    )
    print(f"  Train set: {len(X_train)} samples")
    print(f"  Test set:  {len(X_test)} samples")
    print(f"  Train class distribution:")
    for state, count in y_train.value_counts().sort_index().items():
        print(f"    {state}: {count}")
    print(f"  Test class distribution:")
    for state, count in y_test.value_counts().sort_index().items():
        print(f"    {state}: {count}")

    # ── Step 4: Train model ──
    if args.tune:
        print(f"[Step 4] Running GridSearchCV hyperparameter tuning...")
        print(f"  Grid: {TUNING_GRID}")
        base_model = RandomForestClassifier(random_state=42, n_jobs=-1)
        grid_search = GridSearchCV(
            base_model, TUNING_GRID,
            cv=5,                   # 5-fold cross-validation
            scoring="f1_weighted",  # optimize for weighted F1
            n_jobs=-1,
            verbose=1,
        )
        grid_search.fit(X_train, y_train)
        model = grid_search.best_estimator_
        print(f"  Best parameters: {grid_search.best_params_}")
        print(f"  Best CV score: {grid_search.best_score_:.4f}")
    else:
        print(f"[Step 4] Training RandomForestClassifier...")
        print(f"  Parameters: {DEFAULT_PARAMS}")
        model = RandomForestClassifier(**DEFAULT_PARAMS)
        model.fit(X_train, y_train)

    # ── Step 5: Evaluate on test set ──
    print(f"[Step 5] Evaluating on test set...")
    y_pred = model.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)

    print(f"\n{'='*60}")
    print(f"  MODEL EVALUATION REPORT")
    print(f"{'='*60}")
    print(f"  Accuracy: {accuracy:.4f} ({accuracy*100:.2f}%)")
    print(f"\n  Classification Report:")
    target_names = [f"{STATE_NAMES[i]} ({i})" for i in sorted(y.unique())]
    report = classification_report(y_test, y_pred, target_names=target_names)
    print(report)

    # ── Step 6: Feature importances ──
    print(f"  Feature Importances:")
    importances = model.feature_importances_
    importance_pairs = sorted(
        zip(FEATURE_COLUMNS, importances),
        key=lambda x: x[1],
        reverse=True,
    )
    for feat, imp in importance_pairs:
        bar = "█" * int(imp * 50)
        print(f"    {feat:20s}: {imp:.4f} {bar}")
    print(f"{'='*60}\n")

    # ── Step 7: Serialize model ──
    print(f"[Step 7] Serializing model to {output_path}...")
    joblib.dump(model, output_path)
    model_size = output_path.stat().st_size / 1024
    print(f"  Model file size: {model_size:.1f} KB")

    # ── Step 8: Copy to backend directory ──
    backend_model_path = Path("../backend/app/ml/models/devops_rf_model.pkl")
    if backend_model_path.parent.exists():
        shutil.copy2(output_path, backend_model_path)
        print(f"[Step 8] Copied model to {backend_model_path}")
    else:
        print(f"[Step 8] Backend directory not found at {backend_model_path.parent}")
        print(f"  Copy manually: cp {output_path} {backend_model_path}")

    # ── Step 9: Save training metadata ──
    metadata = {
        "trained_at": datetime.utcnow().isoformat(),
        "model_type": "RandomForestClassifier",
        "sklearn_version": __import__("sklearn").__version__,
        "parameters": model.get_params(),
        "features": FEATURE_COLUMNS,
        "target": TARGET_COLUMN,
        "classes": list(map(int, model.classes_)),
        "n_train_samples": len(X_train),
        "n_test_samples": len(X_test),
        "accuracy": float(accuracy),
        "feature_importances": dict(zip(FEATURE_COLUMNS,
                                        map(float, importances))),
    }
    metadata_path = output_path.parent / "training_metadata.json"
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2, default=str)
    print(f"[Step 9] Saved training metadata to {metadata_path}")


if __name__ == "__main__":
    main()
```

---

### Phase 7: Model Evaluation & Reporting

Comprehensive evaluation with visualizations for project presentation.

---

#### [NEW] [evaluate.py](file:///c:/Github/Pulse/Pulse/ml/scripts/evaluate.py)

```python
"""
Pulse Model Evaluation — Generates comprehensive evaluation report
with visualizations for project documentation and presentation.

Outputs:
  1. Confusion matrix heatmap (PNG)
  2. Feature importance bar chart (PNG)
  3. Prediction confidence distribution (PNG)
  4. Per-class precision/recall/F1 table
  5. Cross-validation scores
  6. Textual evaluation report (TXT)

Usage:
    python evaluate.py
    python evaluate.py --model models/devops_rf_model.pkl

Input:  models/devops_rf_model.pkl + data/labeled/metrics_labeled.csv
Output: reports/*.png + reports/evaluation_report.txt
"""

import pandas as pd
import numpy as np
import joblib
import matplotlib
matplotlib.use("Agg")  # non-interactive backend for headless environments
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.metrics import (
    classification_report, confusion_matrix, accuracy_score,
    precision_recall_fscore_support, roc_curve, auc,
)
from sklearn.model_selection import cross_val_score
from sklearn.preprocessing import label_binarize
from pathlib import Path
import argparse
from datetime import datetime

# Feature columns (must match training)
FEATURE_COLUMNS = [
    "cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta",
    "net_rx_1m_std", "cpu_mem_ratio",
]
TARGET_COLUMN = "system_state"
STATE_NAMES = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}
STATE_COLORS = {0: "#a6e3a1", 1: "#f9e2af", 2: "#e94560"}


def plot_confusion_matrix(y_true, y_pred, output_path):
    """Generate and save confusion matrix heatmap."""
    cm = confusion_matrix(y_true, y_pred)
    labels = [STATE_NAMES[i] for i in sorted(set(y_true) | set(y_pred))]

    fig, ax = plt.subplots(figsize=(8, 6))
    sns.heatmap(cm, annot=True, fmt="d", cmap="YlOrRd",
                xticklabels=labels, yticklabels=labels, ax=ax,
                linewidths=0.5, linecolor="gray")
    ax.set_xlabel("Predicted State", fontsize=12)
    ax.set_ylabel("Actual State", fontsize=12)
    ax.set_title("Pulse ML Classifier — Confusion Matrix", fontsize=14)
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Saved confusion matrix to {output_path}")


def plot_feature_importance(model, feature_names, output_path):
    """Generate and save feature importance bar chart."""
    importances = model.feature_importances_
    indices = np.argsort(importances)[::-1]

    fig, ax = plt.subplots(figsize=(10, 6))
    colors = ["#e94560", "#f9e2af", "#a6e3a1", "#89b4fa", "#cba6f7"]
    bars = ax.barh(
        range(len(feature_names)),
        importances[indices],
        color=[colors[i % len(colors)] for i in range(len(feature_names))],
        edgecolor="white",
    )
    ax.set_yticks(range(len(feature_names)))
    ax.set_yticklabels([feature_names[i] for i in indices], fontsize=11)
    ax.set_xlabel("Importance Score", fontsize=12)
    ax.set_title("Feature Importances — What Drives Predictions?", fontsize=14)
    ax.invert_yaxis()

    # Add value labels
    for bar, val in zip(bars, importances[indices]):
        ax.text(val + 0.005, bar.get_y() + bar.get_height()/2,
                f"{val:.4f}", va="center", fontsize=10)

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Saved feature importance chart to {output_path}")


def plot_confidence_distribution(model, X, y, output_path):
    """Generate prediction confidence distribution per class."""
    probas = model.predict_proba(X)
    predictions = model.predict(X)

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    for state, ax in zip(sorted(STATE_NAMES.keys()), axes):
        mask = predictions == state
        if mask.sum() == 0:
            ax.set_title(f"{STATE_NAMES[state]}\n(no predictions)")
            continue
        confidences = probas[mask, state]
        ax.hist(confidences, bins=30, color=STATE_COLORS[state],
                edgecolor="white", alpha=0.8)
        ax.axvline(np.mean(confidences), color="black", linestyle="--",
                   label=f"Mean: {np.mean(confidences):.3f}")
        ax.set_xlabel("Confidence Score", fontsize=10)
        ax.set_ylabel("Count", fontsize=10)
        ax.set_title(f"{STATE_NAMES[state]} (n={mask.sum()})", fontsize=12)
        ax.legend()

    plt.suptitle("Prediction Confidence Distribution by Class", fontsize=14)
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Saved confidence distribution to {output_path}")


def plot_roc_curves(model, X, y, output_path):
    """Generate ROC curves for each class (One-vs-Rest)."""
    classes = sorted(model.classes_)
    y_bin = label_binarize(y, classes=classes)
    y_prob = model.predict_proba(X)

    fig, ax = plt.subplots(figsize=(8, 6))
    colors = [STATE_COLORS[c] for c in classes]

    for i, (cls, color) in enumerate(zip(classes, colors)):
        fpr, tpr, _ = roc_curve(y_bin[:, i], y_prob[:, i])
        roc_auc = auc(fpr, tpr)
        ax.plot(fpr, tpr, color=color, linewidth=2,
                label=f"{STATE_NAMES[cls]} (AUC = {roc_auc:.3f})")

    ax.plot([0, 1], [0, 1], "k--", linewidth=1, alpha=0.5)
    ax.set_xlabel("False Positive Rate", fontsize=12)
    ax.set_ylabel("True Positive Rate", fontsize=12)
    ax.set_title("ROC Curves (One-vs-Rest)", fontsize=14)
    ax.legend(fontsize=10)
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Saved ROC curves to {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate trained model")
    parser.add_argument("--model", type=str,
                        default="models/devops_rf_model.pkl")
    parser.add_argument("--data", type=str,
                        default="data/labeled/metrics_labeled.csv")
    parser.add_argument("--output", type=str, default="reports")
    args = parser.parse_args()

    model_path = Path(args.model)
    data_path = Path(args.data)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Load model
    print(f"[Step 1] Loading model from {model_path}...")
    model = joblib.load(model_path)
    print(f"  Model type: {type(model).__name__}")
    print(f"  Parameters: n_estimators={model.n_estimators}, "
          f"max_depth={model.max_depth}")

    # Load data
    print(f"[Step 2] Loading evaluation data from {data_path}...")
    df = pd.read_csv(data_path, parse_dates=["timestamp"])
    df = df.sort_values("timestamp")

    X = df[FEATURE_COLUMNS].fillna(0)
    y = df[TARGET_COLUMN]

    # Time-series split: use last 20% as test set
    split_idx = int(len(X) * 0.8)
    X_test = X.iloc[split_idx:]
    y_test = y.iloc[split_idx:]
    print(f"  Evaluation set: {len(X_test)} samples (last 20%)")

    # Predictions
    y_pred = model.predict(X_test)
    y_pred_full = model.predict(X)

    # ── Step 3: Generate visualizations ──
    print(f"[Step 3] Generating visualizations...")

    plot_confusion_matrix(
        y_test, y_pred,
        output_dir / "confusion_matrix.png"
    )
    plot_feature_importance(
        model, FEATURE_COLUMNS,
        output_dir / "feature_importance.png"
    )
    plot_confidence_distribution(
        model, X_test, y_test,
        output_dir / "confidence_distribution.png"
    )
    plot_roc_curves(
        model, X_test, y_test,
        output_dir / "roc_curves.png"
    )

    # ── Step 4: Cross-validation ──
    print(f"[Step 4] Running 5-fold cross-validation...")
    cv_scores = cross_val_score(model, X, y, cv=5, scoring="f1_weighted")
    print(f"  CV F1 scores: {cv_scores.round(4)}")
    print(f"  CV Mean F1: {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")

    # ── Step 5: Generate text report ──
    print(f"[Step 5] Generating evaluation report...")
    accuracy = accuracy_score(y_test, y_pred)
    report = classification_report(
        y_test, y_pred,
        target_names=[f"{STATE_NAMES[i]} ({i})" for i in sorted(y.unique())]
    )

    report_text = f"""
╔══════════════════════════════════════════════════════════════╗
║          PULSE ML MODEL — EVALUATION REPORT                  ║
╚══════════════════════════════════════════════════════════════╝

Generated: {datetime.utcnow().isoformat()}
Model:     {model_path}
Data:      {data_path}
Test Size: {len(X_test)} samples (last 20% of data)

════════════════════════════════════════════════════════════════
  OVERALL METRICS
════════════════════════════════════════════════════════════════

  Accuracy:     {accuracy:.4f} ({accuracy*100:.2f}%)
  CV Mean F1:   {cv_scores.mean():.4f} ± {cv_scores.std():.4f}
  CV F1 Scores: {cv_scores.round(4).tolist()}

════════════════════════════════════════════════════════════════
  PER-CLASS CLASSIFICATION REPORT
════════════════════════════════════════════════════════════════

{report}

════════════════════════════════════════════════════════════════
  FEATURE IMPORTANCES
════════════════════════════════════════════════════════════════

"""
    for feat, imp in sorted(
        zip(FEATURE_COLUMNS, model.feature_importances_),
        key=lambda x: x[1], reverse=True,
    ):
        bar = "█" * int(imp * 40)
        report_text += f"  {feat:20s}: {imp:.4f} {bar}\n"

    report_text += f"""
════════════════════════════════════════════════════════════════
  MODEL PARAMETERS
════════════════════════════════════════════════════════════════

  n_estimators:   {model.n_estimators}
  max_depth:      {model.max_depth}
  class_weight:   {model.class_weight}
  n_features:     {model.n_features_in_}
  classes:        {list(model.classes_)}

════════════════════════════════════════════════════════════════
  GENERATED ARTIFACTS
════════════════════════════════════════════════════════════════

  reports/confusion_matrix.png
  reports/feature_importance.png
  reports/confidence_distribution.png
  reports/roc_curves.png
  reports/evaluation_report.txt
"""

    report_path = output_dir / "evaluation_report.txt"
    with open(report_path, "w") as f:
        f.write(report_text)
    print(f"\n{report_text}")
    print(f"  Saved report to {report_path}")


if __name__ == "__main__":
    main()
```

---

#### [NEW] [feature_engineering.ipynb](file:///c:/Github/Pulse/Pulse/ml/notebooks/feature_engineering.ipynb)

Interactive Jupyter notebook for exploration and documentation. Structure (not creating the actual `.ipynb` JSON, will scaffold it as a Python-creatable notebook):

**Notebook sections:**

| # | Section | Content |
|---|---|---|
| 1 | **Setup & Imports** | Load libraries, set plotting style, define constants |
| 2 | **Load Raw Data** | Read CSV, display shape, dtypes, first 10 rows |
| 3 | **Exploratory Data Analysis** | Time-series plots of CPU, memory, network per container. Distribution histograms. Correlation heatmap |
| 4 | **Feature Engineering** | Demonstrate each of the 5 features with before/after plots. Show rolling window effect visually |
| 5 | **Predictive Labeling** | Visualize the 3-minute danger zones on the time-series. Show class distribution |
| 6 | **Train/Test Split** | Visualize the temporal split boundary |
| 7 | **Model Training** | Train Random Forest, print parameters |
| 8 | **Evaluation** | Confusion matrix, classification report, feature importances inline |
| 9 | **Export Model** | `joblib.dump()` and verify file exists |

This notebook will be created as a Python script that generates the `.ipynb` file using `nbformat`, since we can't directly write `.ipynb` files.

---

## Complete File Summary

| # | File | Type | Component |
|---|---|---|---|
| 1 | `ml/requirements.txt` | [NEW] | Dependencies |
| 2 | `ml/README.md` | [NEW] | Documentation |
| 3 | `ml/scripts/capture_telemetry.py` | [NEW] | Data collection |
| 4 | `ml/scripts/generate_synthetic_data.py` | [NEW] | Synthetic data fallback |
| 5 | `ml/scripts/preprocess.py` | [NEW] | Data cleaning |
| 6 | `ml/scripts/feature_engineer.py` | [NEW] | Rolling-window features |
| 7 | `ml/scripts/label_data.py` | [NEW] | Predictive labeling |
| 8 | `ml/scripts/train_model.py` | [NEW] | RF training + export |
| 9 | `ml/scripts/evaluate.py` | [NEW] | Evaluation + reporting |
| 10 | `ml/notebooks/feature_engineering.ipynb` | [NEW] | Interactive notebook |
| 11 | `ml/data/raw/.gitkeep` | [NEW] | Directory placeholder |
| 12 | `ml/data/processed/.gitkeep` | [NEW] | Directory placeholder |
| 13 | `ml/data/labeled/.gitkeep` | [NEW] | Directory placeholder |
| 14 | `ml/models/.gitkeep` | [NEW] | Directory placeholder |
| 15 | `ml/reports/.gitkeep` | [NEW] | Directory placeholder |
| 16 | `infrastructure/scripts/stress_test.sh` | [NEW] | Load testing |
| 17 | `infrastructure/scripts/simulate_crash.sh` | [NEW] | Crash injection |
| 18 | `infrastructure/docker-compose.yml` | [MODIFY] | Add stress container |

**Total: 17 new files + 1 modified file**

---

## Verification Plan

### Phase-by-Phase Testing

#### Phase 2: Data Collection

```bash
# Option A: Synthetic data (no infrastructure needed)
cd ml
python scripts/generate_synthetic_data.py --samples 5000 --output data/raw/
# Verify: data/raw/container_metrics_raw.csv exists with 5000 rows
# Verify: data/raw/crash_timestamps.txt exists with 3 crash times

# Option B: Real telemetry (requires Layer 1 running)
# Terminal 1: Start infrastructure
cd infrastructure && docker compose up -d redis test-web pulse-agent

# Terminal 2: Start data capture
cd ml && python scripts/capture_telemetry.py --duration 600 --output data/raw/

# Terminal 3: Run stress tests
cd infrastructure && ./scripts/stress_test.sh normal 5
cd infrastructure && ./scripts/simulate_crash.sh 2 ../ml/data/raw/crash_timestamps.txt
```

#### Phase 3: Preprocessing

```bash
cd ml
python scripts/preprocess.py --input data/raw/ --output data/processed/

# Verify:
# - data/processed/metrics_cleaned.csv exists
# - No NaN values in output
# - Data quality report printed with statistics
```

#### Phase 4: Feature Engineering

```bash
cd ml
python scripts/feature_engineer.py

# Verify:
# - data/processed/metrics_featured.csv exists
# - Has 5 new columns: cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio
# - Feature statistics are reasonable (no infinities, no extreme outliers)
```

#### Phase 5: Labeling

```bash
cd ml
python scripts/label_data.py

# Verify:
# - data/labeled/metrics_labeled.csv exists
# - system_state column contains values {0, 1, 2}
# - Class distribution: ~70% state 0, ~15% state 1, ~15% state 2
# - 3-minute danger zones are correctly identified
```

#### Phase 6: Training

```bash
cd ml
python scripts/train_model.py

# Verify:
# - models/devops_rf_model.pkl exists
# - models/training_metadata.json exists with hyperparameters
# - Accuracy > 80% on test set
# - Model file size is reasonable (< 10 MB)
# - File was copied to ../backend/app/ml/models/devops_rf_model.pkl

# With hyperparameter tuning:
python scripts/train_model.py --tune
```

#### Phase 7: Evaluation

```bash
cd ml
python scripts/evaluate.py

# Verify:
# - reports/confusion_matrix.png exists
# - reports/feature_importance.png exists
# - reports/confidence_distribution.png exists
# - reports/roc_curves.png exists
# - reports/evaluation_report.txt exists
# - Cross-validation F1 > 0.75
```

### End-to-End Pipeline Test

```bash
# Run the complete pipeline from scratch:
cd ml
python scripts/generate_synthetic_data.py --samples 5000
python scripts/preprocess.py
python scripts/feature_engineer.py
python scripts/label_data.py
python scripts/train_model.py
python scripts/evaluate.py

# Verify model works with Layer 2:
cd ../backend
python -c "
import joblib
model = joblib.load('app/ml/models/devops_rf_model.pkl')
import numpy as np
features = np.array([[45.2, 42.1, 3.5, 15000, 1.2]])
pred = model.predict(features)
proba = model.predict_proba(features)
print(f'Prediction: {pred[0]}')
print(f'Confidence: {proba[0]}')
print(f'Classes: {model.classes_}')
print(f'Features expected: {model.n_features_in_}')
"
```

### Manual Verification Checklist

- [ ] Synthetic data generator produces realistic patterns (healthy / spike / crash)
- [ ] Preprocessing correctly handles missing values and duplicates
- [ ] Feature engineering computes features PER (pipeline_id, container_id) — no cross-contamination
- [ ] Predictive labeling correctly marks the 3-minute window BEFORE each crash as state 2
- [ ] Transient spikes (state 1) are labeled correctly — high CPU but NOT in a danger zone
- [ ] Train/test split preserves temporal order (shuffle=False)
- [ ] Model achieves reasonable accuracy (>80%) on test set
- [ ] Feature importances are extractable and make domain sense
- [ ] Model serializes correctly via joblib and loads without errors
- [ ] Model copied to backend directory loads successfully in Layer 2's classifier
- [ ] Evaluation report and all 4 PNG visualizations are generated
- [ ] Jupyter notebook runs end-to-end without errors

