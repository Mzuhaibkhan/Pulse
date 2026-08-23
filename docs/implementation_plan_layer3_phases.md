# Layer 3 — The ML Prediction Pipeline: 5-Phase Implementation Blueprint

> **Scope:** Complete step-by-step implementation guide for the offline ML training pipeline — data collection, preprocessing, feature engineering, predictive labeling, model training, hyperparameter tuning, evaluation, model versioning, and Layer 2 integration
> **Target Directory:** `c:\Github\Pulse\Pulse\ml\`, `c:\Github\Pulse\Pulse\infrastructure\scripts\`
> **Architecture Reference:** [ARCHITECTURE.md](file:///c:/Github/Pulse/Pulse/docs/ARCHITECTURE.md)
> **Improved Plan Reference:** [implementation_plan_layer3.md](file:///c:/Github/Pulse/Pulse/docs/implementation_plan_layer3.md)
> **Total Estimated Files:** 18
> **Total Estimated Lines of Code:** ~3,200

---

## How to Read This Document

This document breaks the entire Layer 3 ML pipeline into **5 sequential phases**. Each phase is self-contained, produces a **testable deliverable**, and must be verified before proceeding to the next. Within each phase, every file is specified with:

- **Complete function signatures** with every parameter, return type, and docstring
- **Line-by-line implementation logic** — pseudocode-level detail for every function
- **Data format specifications** — exact CSV column schemas, expected data types, value ranges
- **Mathematical formulas** — the exact rolling-window computations for each feature
- **Labeling strategy** — the complete logic for 3-state classification
- **Training configuration** — hyperparameters, cross-validation strategy, serialization format
- **Testing commands** — exact shell commands to verify each phase works

```mermaid
graph LR
    P1["Phase 1\nProject\nFoundation"]
    P2["Phase 2\nData Collection\n& Generation"]
    P3["Phase 3\nData\nProcessing"]
    P4["Phase 4\nLabeling\n& Training"]
    P5["Phase 5\nEvaluation\n& Integration"]

    P1 --> P2 --> P3 --> P4 --> P5

    style P1 fill:#16213e,stroke:#a6e3a1,color:#cdd6f4
    style P2 fill:#16213e,stroke:#89b4fa,color:#cdd6f4
    style P3 fill:#16213e,stroke:#f9e2af,color:#cdd6f4
    style P4 fill:#16213e,stroke:#cba6f7,color:#cdd6f4
    style P5 fill:#16213e,stroke:#e94560,color:#cdd6f4
```

---

# Phase 1: Project Foundation

**Objective:** Set up the complete Python ML workspace — virtual environment, all dependencies, directory skeleton with `.gitkeep` files, README documentation, and the single-command pipeline runner. After this phase, you will have a fully structured ML project ready for implementation, and `pip install -r requirements.txt` will succeed.

**Deliverables:**
- `ml/requirements.txt` — All pinned ML dependencies
- `ml/README.md` — Pipeline documentation with quick-start guide
- `ml/scripts/run_pipeline.py` — Single-command pipeline executor (NEW in v2)
- Directory skeleton: `ml/data/{raw,processed,labeled}/`, `ml/models/`, `ml/reports/`, `ml/notebooks/`, `ml/scripts/`

**Estimated time:** 1-2 hours

---

## 1.1 — Python Dependencies

**File:** [requirements.txt](file:///c:/Github/Pulse/Pulse/ml/requirements.txt)

```
# ══════════════════════════════════════════════════════════════════
# Pulse ML Pipeline — Python Dependencies
# All versions pinned for reproducibility
# ══════════════════════════════════════════════════════════════════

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
nbformat==5.10.4

# ── Data Capture (Redis subscription) ──
redis==5.1.0

# ── Utilities ──
python-dotenv==1.0.1
tqdm==4.66.5
```

**Why each dependency:**

| Package | Purpose | Used In |
|---|---|---|
| `pandas==2.2.2` | Core data manipulation — rolling windows, groupby, merge, time-series indexing | `preprocess.py`, `feature_engineer.py`, `label_data.py`, `evaluate.py` |
| `numpy==1.26.4` | Numerical operations — array manipulation, random seed control, statistics | `generate_synthetic_data.py`, `train_model.py`, `evaluate.py` |
| `scikit-learn==1.5.1` | RandomForestClassifier, train_test_split, classification_report, confusion_matrix, GridSearchCV, cross_val_score, ROC curves | `train_model.py`, `evaluate.py` |
| `joblib==1.4.2` | Model serialization (`joblib.dump()`) and deserialization (`joblib.load()`) | `train_model.py`, `evaluate.py` |
| `matplotlib==3.9.2` | Plotting — confusion matrix heatmaps, feature importance charts, time-series plots, ROC curves, learning curves | `evaluate.py`, `feature_engineering.ipynb` |
| `seaborn==0.13.2` | Statistical visualization — enhanced heatmaps, distribution plots, pair plots | `evaluate.py`, `feature_engineering.ipynb` |
| `jupyter==1.1.1` | Interactive notebook environment meta-package | `feature_engineering.ipynb` |
| `ipykernel==6.29.5` | IPython kernel for Jupyter — allows running notebooks in venvs | `feature_engineering.ipynb` |
| `notebook==7.2.2` | Jupyter Notebook server — runs the `.ipynb` UI | `feature_engineering.ipynb` |
| `nbformat==5.10.4` | Programmatic notebook creation — generates `.ipynb` JSON structure | Notebook scaffold script |
| `redis==5.1.0` | Subscribe to live telemetry channels to capture training data | `capture_telemetry.py` |
| `python-dotenv==1.0.1` | Load environment variables from `.env` for Redis connection info | `capture_telemetry.py` |
| `tqdm==4.66.5` | Progress bars for long-running data processing steps | `feature_engineer.py`, `preprocess.py`, `run_pipeline.py` |

---

## 1.2 — Directory Skeleton

Create the complete directory tree with `.gitkeep` placeholder files:

```
ml/
├── notebooks/
│   └── feature_engineering.ipynb       # Interactive exploration notebook
├── scripts/
│   ├── run_pipeline.py                 # (NEW v2) Single-command pipeline runner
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

**Every `.gitkeep` file is an empty file.** It exists solely to ensure Git tracks the empty directories.

---

## 1.3 — README Documentation

**File:** [README.md](file:///c:/Github/Pulse/Pulse/ml/README.md)

```markdown
# Pulse ML Pipeline — Layer 3

The intelligence core of Pulse. Trains a Random Forest classifier to predict
container health states from telemetry metrics.

## States
| State | Code | Meaning | Action |
|---|---|---|---|
| HEALTHY | 0 | Normal operation | None |
| TRANSIENT_SPIKE | 1 | High CPU, will recover naturally | None |
| IMPENDING_CRASH | 2 | Sustained exhaustion, failure within 3 min | Auto-remediate |

## Quick Start

```bash
# 1. Create virtual environment
python -m venv .venv
.venv\Scripts\activate     # Windows
source .venv/bin/activate  # Linux/Mac

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the full pipeline (synthetic data, no infrastructure needed)
python scripts/run_pipeline.py --synthetic --samples 5000

# 4. Or run each step manually
python scripts/generate_synthetic_data.py --samples 5000 --output data/raw/
python scripts/preprocess.py
python scripts/feature_engineer.py
python scripts/label_data.py
python scripts/train_model.py
python scripts/evaluate.py
```

## Pipeline Flow

| Step | Script | Input | Output |
|---|---|---|---|
| 1 | `capture_telemetry.py` OR `generate_synthetic_data.py` | Redis stream / None | `data/raw/container_metrics_raw.csv` |
| 2 | `preprocess.py` | `data/raw/*.csv` | `data/processed/metrics_cleaned.csv` |
| 3 | `feature_engineer.py` | `data/processed/metrics_cleaned.csv` | `data/processed/metrics_featured.csv` |
| 4 | `label_data.py` | `data/processed/metrics_featured.csv` | `data/labeled/metrics_labeled.csv` |
| 5 | `train_model.py` | `data/labeled/metrics_labeled.csv` | `models/devops_rf_model.pkl` |
| 6 | `evaluate.py` | `models/*.pkl` + `data/labeled/*.csv` | `reports/*.png` + `reports/evaluation_report.txt` |

## Features (5 core)

| Feature | Formula | Window | Purpose |
|---|---|---|---|
| `cpu_1m_avg` | Rolling mean of `cpu_usage_pct` | 20 samples (~1 min) | Smooths CPU noise |
| `cpu_5m_avg` | Rolling mean of `cpu_usage_pct` | 100 samples (~5 min) | Sustained load trends |
| `mem_30s_delta` | `diff(memory_usage_mb, 10)` | 10 samples (~30 sec) | Detects memory leaks |
| `net_rx_1m_std` | Rolling std of `network_rx_bytes` | 20 samples (~1 min) | Traffic spike volatility |
| `cpu_mem_ratio` | `cpu_usage_pct / memory_usage_pct` | Instant | Resource imbalance |

## Model Output

The trained model is saved to `models/devops_rf_model.pkl` and automatically
copied to `../backend/app/ml/models/devops_rf_model.pkl` for Layer 2 to load.
```

---

## 1.4 — Pipeline Runner (NEW in v2)

**File:** [run_pipeline.py](file:///c:/Github/Pulse/Pulse/ml/scripts/run_pipeline.py)

```python
"""
Pulse ML Pipeline Runner — Executes the entire training pipeline in sequence.

This script runs all 6 pipeline steps in order, with progress reporting,
timing, and error handling. Each step validates its inputs and outputs.

Usage:
    # Full pipeline with synthetic data:
    python scripts/run_pipeline.py --synthetic --samples 5000

    # Full pipeline with live data capture:
    python scripts/run_pipeline.py --capture --duration 1800

    # Resume from a specific step:
    python scripts/run_pipeline.py --from-step 4

    # Training with hyperparameter tuning:
    python scripts/run_pipeline.py --synthetic --samples 5000 --tune

Steps:
    1. generate_synthetic_data / capture_telemetry  (data collection)
    2. preprocess                                    (cleaning)
    3. feature_engineer                              (feature computation)
    4. label_data                                    (predictive labeling)
    5. train_model                                   (training + export)
    6. evaluate                                      (charts + report)
"""

import subprocess
import sys
import time
import argparse
from pathlib import Path
from datetime import datetime


class PipelineStep:
    """Represents a single step in the ML pipeline."""

    def __init__(self, number: int, name: str, script: str,
                 args: list = None, input_files: list = None,
                 output_files: list = None):
        self.number = number
        self.name = name
        self.script = script
        self.args = args or []
        self.input_files = input_files or []
        self.output_files = output_files or []

    def validate_inputs(self) -> bool:
        """Check that all required input files exist."""
        for f in self.input_files:
            if not Path(f).exists():
                print(f"  [ERROR] Required input missing: {f}")
                return False
        return True

    def validate_outputs(self) -> bool:
        """Check that all expected output files were created."""
        for f in self.output_files:
            if not Path(f).exists():
                print(f"  [ERROR] Expected output missing: {f}")
                return False
        return True

    def run(self) -> bool:
        """Execute this pipeline step.

        Returns:
            True if the step completed successfully, False otherwise
        """
        print(f"\n{'='*60}")
        print(f"  STEP {self.number}: {self.name}")
        print(f"  Script: {self.script}")
        print(f"  Args: {' '.join(self.args) if self.args else '(none)'}")
        print(f"{'='*60}")

        # Validate inputs
        if self.input_files and not self.validate_inputs():
            return False

        # Execute
        start = time.time()
        cmd = [sys.executable, self.script] + self.args
        try:
            result = subprocess.run(
                cmd, check=True, cwd=str(Path(__file__).parent.parent)
            )
            elapsed = time.time() - start
            print(f"\n  ✅ Step {self.number} completed in {elapsed:.1f}s")

            # Validate outputs
            if self.output_files and not self.validate_outputs():
                print(f"  [WARN] Some expected outputs are missing")

            return True

        except subprocess.CalledProcessError as e:
            elapsed = time.time() - start
            print(f"\n  ❌ Step {self.number} FAILED after {elapsed:.1f}s")
            print(f"     Exit code: {e.returncode}")
            return False


def build_pipeline(args) -> list:
    """Build the list of pipeline steps based on command-line arguments.

    Args:
        args: Parsed command-line arguments

    Returns:
        List of PipelineStep objects in execution order
    """
    steps = []

    # Step 1: Data collection
    if args.synthetic:
        steps.append(PipelineStep(
            number=1,
            name="Generate Synthetic Data",
            script="scripts/generate_synthetic_data.py",
            args=["--samples", str(args.samples), "--output", "data/raw/"],
            input_files=[],
            output_files=["data/raw/container_metrics_raw.csv",
                          "data/raw/crash_timestamps.txt"],
        ))
    elif args.capture:
        steps.append(PipelineStep(
            number=1,
            name="Capture Live Telemetry",
            script="scripts/capture_telemetry.py",
            args=["--duration", str(args.duration), "--output", "data/raw/"],
            input_files=[],
            output_files=[],  # Dynamic filename
        ))
    else:
        # Skip step 1 — assume data already exists
        steps.append(None)

    # Step 2: Preprocessing
    steps.append(PipelineStep(
        number=2,
        name="Preprocess Raw Data",
        script="scripts/preprocess.py",
        args=["--input", "data/raw/", "--output", "data/processed/"],
        input_files=[],  # Glob-based, validated inside script
        output_files=["data/processed/metrics_cleaned.csv"],
    ))

    # Step 3: Feature Engineering
    steps.append(PipelineStep(
        number=3,
        name="Feature Engineering",
        script="scripts/feature_engineer.py",
        args=["--input", "data/processed/metrics_cleaned.csv",
              "--output", "data/processed/metrics_featured.csv"],
        input_files=["data/processed/metrics_cleaned.csv"],
        output_files=["data/processed/metrics_featured.csv"],
    ))

    # Step 4: Predictive Labeling
    steps.append(PipelineStep(
        number=4,
        name="Predictive Labeling",
        script="scripts/label_data.py",
        args=["--input", "data/processed/metrics_featured.csv",
              "--output", "data/labeled/metrics_labeled.csv",
              "--crash-file", "data/raw/crash_timestamps.txt"],
        input_files=["data/processed/metrics_featured.csv"],
        output_files=["data/labeled/metrics_labeled.csv"],
    ))

    # Step 5: Model Training
    train_args = ["--input", "data/labeled/metrics_labeled.csv",
                  "--output", "models/devops_rf_model.pkl"]
    if args.tune:
        train_args.append("--tune")
    steps.append(PipelineStep(
        number=5,
        name="Train Model" + (" (with tuning)" if args.tune else ""),
        script="scripts/train_model.py",
        args=train_args,
        input_files=["data/labeled/metrics_labeled.csv"],
        output_files=["models/devops_rf_model.pkl",
                       "models/training_metadata.json"],
    ))

    # Step 6: Evaluation
    steps.append(PipelineStep(
        number=6,
        name="Model Evaluation",
        script="scripts/evaluate.py",
        args=["--model", "models/devops_rf_model.pkl",
              "--data", "data/labeled/metrics_labeled.csv",
              "--output", "reports/"],
        input_files=["models/devops_rf_model.pkl",
                      "data/labeled/metrics_labeled.csv"],
        output_files=["reports/confusion_matrix.png",
                       "reports/feature_importance.png",
                       "reports/evaluation_report.txt"],
    ))

    return steps


def main():
    parser = argparse.ArgumentParser(
        description="Pulse ML Pipeline Runner"
    )
    data_group = parser.add_mutually_exclusive_group()
    data_group.add_argument(
        "--synthetic", action="store_true",
        help="Generate synthetic training data"
    )
    data_group.add_argument(
        "--capture", action="store_true",
        help="Capture live telemetry from Redis"
    )
    parser.add_argument(
        "--samples", type=int, default=5000,
        help="Number of synthetic samples (default: 5000)"
    )
    parser.add_argument(
        "--duration", type=int, default=1800,
        help="Capture duration in seconds (default: 1800)"
    )
    parser.add_argument(
        "--tune", action="store_true",
        help="Run hyperparameter tuning (slower)"
    )
    parser.add_argument(
        "--from-step", type=int, default=1,
        help="Resume from step N (1-6)"
    )
    args = parser.parse_args()

    print(f"╔══════════════════════════════════════════════════════════╗")
    print(f"║  Pulse ML Pipeline Runner                               ║")
    print(f"║  Started: {datetime.utcnow().isoformat()}               ")
    print(f"╚══════════════════════════════════════════════════════════╝")

    pipeline = build_pipeline(args)
    total_start = time.time()
    results = {}

    for step in pipeline:
        if step is None:
            continue
        if step.number < args.from_step:
            print(f"\n  [SKIP] Step {step.number}: {step.name}")
            continue

        success = step.run()
        results[step.number] = success

        if not success:
            print(f"\n  ❌ Pipeline FAILED at step {step.number}")
            print(f"     Fix the error and re-run with --from-step {step.number}")
            sys.exit(1)

    total_elapsed = time.time() - total_start

    print(f"\n{'='*60}")
    print(f"  PIPELINE COMPLETE")
    print(f"  Total time: {total_elapsed:.1f}s ({total_elapsed/60:.1f} min)")
    print(f"  Steps completed: {len(results)}")
    print(f"{'='*60}")

    # Summary
    for num, success in sorted(results.items()):
        status = "✅" if success else "❌"
        print(f"  {status} Step {num}")


if __name__ == "__main__":
    main()
```

**Key design decisions:**
- **`--from-step` flag**: Allows resuming from any step without re-running the entire pipeline. Essential for iterating on labeling or training.
- **Input/output validation**: Each step checks that required files exist before executing, and verifies outputs were created after.
- **Subprocess isolation**: Each script runs as a separate Python process, preventing memory leaks between steps and ensuring clean state.
- **Error propagation**: If any step fails, the pipeline stops immediately and prints instructions for resuming.

---

## Phase 1 — Verification Checklist

```bash
# Step 1: Create virtual environment
cd c:\Github\Pulse\Pulse\ml
python -m venv .venv
.venv\Scripts\activate     # Windows

# Step 2: Install dependencies
pip install -r requirements.txt

# Step 3: Verify all imports
python -c "import pandas; import numpy; import sklearn; import matplotlib; import seaborn; import redis; import tqdm; print('All imports OK')"

# Step 4: Verify directory structure
dir /s /b data\raw\.gitkeep data\processed\.gitkeep data\labeled\.gitkeep models\.gitkeep reports\.gitkeep
# Expected: 5 .gitkeep files found

# Step 5: Verify pipeline runner loads
python -c "from scripts.run_pipeline import PipelineStep; print('Pipeline runner OK')"
```

---

# Phase 2: Data Collection & Generation

**Objective:** Build all infrastructure for generating training data — stress test scripts for real container load generation, a crash simulation script with timestamp recording, a Redis telemetry capture tool, and a synthetic data generator for when live infrastructure isn't available. After this phase, you will have a `data/raw/container_metrics_raw.csv` file with thousands of realistic telemetry samples.

**Deliverables:**
- `infrastructure/scripts/stress_test.sh` — 5 load scenarios
- `infrastructure/scripts/simulate_crash.sh` — Controlled crash injection
- `ml/scripts/capture_telemetry.py` — Redis Pub/Sub → CSV capture
- `ml/scripts/generate_synthetic_data.py` — Realistic synthetic data fallback

**Dependencies:** Phase 1 (Python environment)

**Estimated time:** 3-4 hours

---

## 2.1 — Stress Test Script

**File:** [stress_test.sh](file:///c:/Github/Pulse/Pulse/infrastructure/scripts/stress_test.sh)

**Purpose:** Generates realistic container stress patterns by running the `progrium/stress` Docker image with various load profiles. Each scenario produces different telemetry patterns that the ML model must learn to classify.

**5 scenarios:**

| Scenario | Pattern | ML Label | Duration |
|---|---|---|---|
| `normal` | Steady low CPU + memory | HEALTHY (0) | Configurable (default 30 min) |
| `ramp` | CPU ramps: 10% → 30% → 60% → 90% → 60% → 30% | TRANSIENT_SPIKE (1) | 6 steps × 5 min |
| `spike` | Alternating: 60s idle + 30s heavy burst | TRANSIENT_SPIKE (1) | Configurable |
| `memory_leak` | Monotonically growing memory with `--vm-keep` | IMPENDING_CRASH (2) | Until OOM |
| `crash` | 5 min normal → 3 min escalation → OOM kill | IMPENDING_CRASH (2) | ~9 min |

**Complete implementation:**

```bash
#!/bin/bash
# ============================================================
# Pulse Stress Test Script
# Generates realistic load patterns against Docker containers
# for ML training data collection.
#
# Usage: ./stress_test.sh [scenario] [duration_minutes]
# Scenarios: normal, ramp, spike, memory_leak, crash
#
# Prerequisites:
#   - Docker installed and running
#   - pulse-net Docker network exists (from docker-compose)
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
        echo "[INFO] Running normal baseline load..."
        docker run --rm --name stress-normal \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout "${DURATION_SEC}s"
        ;;
    ramp)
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
        echo "[INFO] Running traffic spike scenario..."
        END_TIME=$(($(date +%s) + DURATION_SEC))
        while [ "$(date +%s)" -lt "$END_TIME" ]; do
            echo "[INFO] Idle period (60s)..."
            sleep 60
            echo "[INFO] SPIKE! Heavy burst (30s)..."
            docker run --rm --name stress-spike \
                --network pulse-net \
                progrium/stress \
                --cpu 4 --vm 2 --vm-bytes 256M \
                --timeout 30s || true
        done
        ;;
    memory_leak)
        echo "[INFO] Running memory leak scenario..."
        docker run --rm --name stress-memleak \
            --network pulse-net \
            --memory 512m \
            progrium/stress \
            --vm 1 --vm-bytes 64M --vm-keep \
            --timeout "${DURATION_SEC}s" || true
        ;;
    crash)
        echo "[INFO] Running crash injection..."
        echo "[INFO] Phase 1: Normal load (5 minutes)..."
        docker run --rm --name stress-pre-crash \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout 300s || true
        echo "[INFO] Phase 2: Escalating load (3 minutes — DANGER ZONE)..."
        docker run --rm --name stress-escalate \
            --network pulse-net \
            --memory 256m \
            progrium/stress \
            --cpu 8 --vm 4 --vm-bytes 200M \
            --timeout 180s || true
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

## 2.2 — Crash Simulation Script

**File:** [simulate_crash.sh](file:///c:/Github/Pulse/Pulse/infrastructure/scripts/simulate_crash.sh)

**Purpose:** Runs a controlled sequence of normal → escalation → OOM crash multiple times, recording the exact crash timestamps to a file. These timestamps are the **ground truth** for the predictive labeling step.

**Crash sequence (repeats `NUM_CRASHES` times):**

```
Phase 1 (5 min) → Normal CPU, low memory → HEALTHY data
Phase 2 (3 min) → 4 CPU workers, 200MB → DANGER ZONE (this is what the model learns)
Phase 3 (30s)   → OOM: allocate 128MB in 64MB container → CRASH EVENT
Recovery (2 min) → Sleep → Let system stabilize
```

**Complete implementation:**

```bash
#!/bin/bash
# ============================================================
# Pulse Crash Simulation Script
# Runs controlled crash sequences and records timestamps.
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

> "$OUTPUT_FILE"

for i in $(seq 1 "$NUM_CRASHES"); do
    echo ""
    echo "══════════════════════════════════════════════"
    echo "  CRASH SEQUENCE $i / $NUM_CRASHES"
    echo "══════════════════════════════════════════════"

    # Phase 1: Normal operation (5 minutes)
    NORMAL_DURATION=300
    echo "[PHASE 1] Normal operation for ${NORMAL_DURATION}s..."
    docker run --rm --name "crash-sim-normal-$i" \
        --network pulse-net \
        progrium/stress \
        --cpu 1 --vm 1 --vm-bytes 32M \
        --timeout "${NORMAL_DURATION}s" 2>/dev/null || true

    # Phase 2: Gradual escalation (3 minutes) — DANGER ZONE
    ESCALATE_DURATION=180
    echo "[PHASE 2] Escalating load for ${ESCALATE_DURATION}s (DANGER ZONE)..."
    ESCALATE_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-escalate-$i" \
        --network pulse-net \
        --memory 256m \
        progrium/stress \
        --cpu 4 --vm 2 --vm-bytes 200M \
        --timeout "${ESCALATE_DURATION}s" 2>/dev/null || true

    # Phase 3: OOM crash
    echo "[PHASE 3] Triggering OOM crash..."
    CRASH_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-oom-$i" \
        --network pulse-net \
        --memory 64m \
        progrium/stress \
        --vm 1 --vm-bytes 128M \
        --timeout 30s 2>/dev/null || true

    echo "$CRASH_TIME" >> "$OUTPUT_FILE"
    echo "[CRASH $i] Recorded at: $CRASH_TIME"

    # Recovery period (2 minutes)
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

## 2.3 — Redis Telemetry Capture

**File:** [capture_telemetry.py](file:///c:/Github/Pulse/Pulse/ml/scripts/capture_telemetry.py)

**Purpose:** Subscribes to the `pulse:telemetry:*` Redis Pub/Sub pattern and captures every metric payload to a CSV file. Runs alongside stress tests to build the training dataset.

**CSV schema produced:**

| Column | Type | Source |
|---|---|---|
| `timestamp` | ISO 8601 string | `payload.timestamp` |
| `pipeline_id` | string | `payload.pipeline_id` |
| `container_id` | string | `payload.container_id` |
| `container_name` | string | `payload.container_name` |
| `cpu_usage_pct` | float | `payload.metrics.cpu_usage_pct` |
| `memory_usage_mb` | float | `payload.metrics.memory_usage_mb` |
| `memory_limit_mb` | float | `payload.metrics.memory_limit_mb` |
| `memory_usage_pct` | float | `payload.metrics.memory_usage_pct` (v2, default 0) |
| `disk_read_bytes` | int | `payload.metrics.disk_read_bytes` |
| `disk_write_bytes` | int | `payload.metrics.disk_write_bytes` |
| `network_rx_bytes` | int | `payload.metrics.network_rx_bytes` |
| `network_tx_bytes` | int | `payload.metrics.network_tx_bytes` |
| `tcp_connections` | int | `payload.metrics.tcp_connections` |
| `packet_drops` | int | `payload.metrics.packet_drops` |
| `pids_current` | int | `payload.metrics.pids_current` (v2, default 0) |

**Key behaviors:**
- Pattern subscription (`pulse:telemetry:*`) — captures from ALL pipelines automatically
- Graceful shutdown on SIGINT/SIGTERM — writes total count and file stats
- Flushes CSV after every write — no data loss on crash
- Progress reporting every 100 messages
- Duration limit or run indefinitely (duration=0)
- v2 field support with backward-compatible fallback defaults

**Complete function signatures:**

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `parse_args()` | — | `argparse.Namespace` | Parse CLI args: `--duration`, `--output`, `--redis-host`, `--redis-port` |
| `flatten_payload(raw)` | `dict` | `dict` | Flatten nested JSON `{..., metrics: {...}}` → flat dict for CSV |
| `main()` | — | None | Connect to Redis, open CSV, listen for messages, write rows |

---

## 2.4 — Synthetic Data Generator

**File:** [generate_synthetic_data.py](file:///c:/Github/Pulse/Pulse/ml/scripts/generate_synthetic_data.py)

**Purpose:** Creates realistic telemetry data for ML training WITHOUT requiring live infrastructure. This is the primary data source during development, and serves as a fallback when Layer 1 is not operational.

**3 data generation patterns:**

### Pattern 1: HEALTHY (50% of samples)
```
CPU:     Random normal(35, 12), clipped [1, 85]
Memory:  Random normal(256, 40), clipped [50, 450]
Network: Random uniform [5000, 200000]
TCP:     Random uniform [20, 100]
Packets: Mostly 0, occasional 1
```

### Pattern 2: TRANSIENT_SPIKE (25% of samples)
```
Base:    Same as healthy
Spikes:  2-3 random bursts of 10-30 samples where:
  CPU:      Jumps to uniform [85, 98]
  Network:  Jumps to uniform [500000, 2000000]
Recovery: Returns to healthy baseline after each spike
```

### Pattern 3: PRE-CRASH (25% of samples)
```
Phase 1 (60% of group): Normal healthy data
Phase 2 (20% of group): Gradual escalation
  CPU:    50 → 90 (linear + noise)
  Memory: 300 → 800 (linear + noise)
  Network: 100K → 1M (linear)
Phase 3 (20% of group): Critical zone
  CPU:    92 → 99 (linear + noise)
  Memory: 800 → 1000 (linear + noise)
  TCP:    150 → 350 (linear)
  Packets: 0 → 15 (linear)
```

**Outputs:**
1. `data/raw/container_metrics_raw.csv` — Combined dataset sorted by timestamp
2. `data/raw/crash_timestamps.txt` — One timestamp per line for each simulated crash event

**Complete function signatures:**

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `generate_healthy_data(n, start, pid, cid)` | `int, datetime, str, str` | `pd.DataFrame` | Normal operating metrics with noise |
| `generate_spike_data(n, start, pid, cid)` | `int, datetime, str, str` | `pd.DataFrame` | Healthy base + random CPU/network bursts |
| `generate_crash_data(n, start, pid, cid)` | `int, datetime, str, str` | `pd.DataFrame` | 60% normal → 20% escalation → 20% critical |
| `main()` | — | None | Generate all patterns, combine, save to CSV |

---

## Phase 2 — Verification Checklist

```bash
# Option A: Synthetic data (no infrastructure)
cd c:\Github\Pulse\Pulse\ml
python scripts/generate_synthetic_data.py --samples 5000 --output data/raw/

# Verify outputs:
python -c "
import pandas as pd
df = pd.read_csv('data/raw/container_metrics_raw.csv')
print(f'Rows: {len(df)}')
print(f'Columns: {list(df.columns)}')
print(f'Containers: {df[\"container_id\"].nunique()}')
print(f'Time range: {df[\"timestamp\"].iloc[0]} → {df[\"timestamp\"].iloc[-1]}')

# Verify crash timestamps
with open('data/raw/crash_timestamps.txt') as f:
    crashes = [l.strip() for l in f if l.strip()]
print(f'Crash timestamps: {len(crashes)}')
for c in crashes:
    print(f'  💥 {c}')
"
# Expected: 5000 rows, 14+ columns, 3+ containers, 3 crash timestamps

# Option B: Live capture (requires Layer 1 running)
# Terminal 1:
cd infrastructure && docker compose up -d redis test-web pulse-agent
# Terminal 2:
cd ml && python scripts/capture_telemetry.py --duration 300 --output data/raw/
# Terminal 3:
cd infrastructure && bash scripts/stress_test.sh normal 5
```

---

# Phase 3: Data Processing

**Objective:** Clean the raw telemetry CSV and compute the 5 rolling-window features that the ML model will be trained on. After this phase, you will have a clean, feature-engineered dataset ready for labeling.

**Deliverables:**
- `ml/scripts/preprocess.py` — Raw CSV cleaning, validation, outlier detection
- `ml/scripts/feature_engineer.py` — 5 rolling-window features per (pipeline, container)

**Dependencies:** Phase 2 (raw data CSV)

**Estimated time:** 3-4 hours

---

## 3.1 — Data Preprocessor

**File:** [preprocess.py](file:///c:/Github/Pulse/Pulse/ml/scripts/preprocess.py)

**Purpose:** Cleans and validates the raw telemetry CSV produced by Phase 2. Ensures data quality before feature engineering.

**Processing pipeline (9 steps):**

| Step | Operation | Details |
|---|---|---|
| 1 | Load all CSV files | Glob `data/raw/container_metrics_raw*.csv`, concat |
| 2 | Validate columns | Check all 14+ expected columns present |
| 3 | Parse timestamps | Convert to `datetime64[ns, UTC]` |
| 4 | Sort chronologically | Order by `timestamp` ascending |
| 5 | Remove duplicates | Dedup on `(timestamp, pipeline_id, container_id)` |
| 6 | Handle missing values | Forward-fill per (pipeline, container) group, then zero-fill |
| 7 | Type casting | Float for metrics, int for counters |
| 8 | Data quality report | Print statistics, distributions, anomaly flags |
| 9 | Save cleaned CSV | Write to `data/processed/metrics_cleaned.csv` |

**Expected columns (v2 compatible):**

```python
EXPECTED_COLUMNS = [
    "timestamp", "pipeline_id", "container_id", "container_name",
    "cpu_usage_pct", "memory_usage_mb", "memory_limit_mb",
    "disk_read_bytes", "disk_write_bytes",
    "network_rx_bytes", "network_tx_bytes",
    "tcp_connections", "packet_drops",
]

# v2 optional columns (if present, keep; if not, ignore)
V2_OPTIONAL_COLUMNS = [
    "memory_usage_pct", "pids_current",
    "agent_version", "host_hostname", "collection_duration_ms",
]
```

**Missing value strategy:**
1. **Forward-fill** within each `(pipeline_id, container_id)` group — preserves time-series continuity
2. **Zero-fill** for any remaining NaN at the start of a group — conservative default
3. **Never drop rows** — every data point matters for temporal features

**Outlier detection (v2 enhancement):**
```python
# Flag (don't remove) statistical outliers using IQR method
for col in NUMERIC_COLUMNS:
    Q1 = df[col].quantile(0.25)
    Q3 = df[col].quantile(0.75)
    IQR = Q3 - Q1
    lower = Q1 - 1.5 * IQR
    upper = Q3 + 1.5 * IQR
    outlier_count = ((df[col] < lower) | (df[col] > upper)).sum()
    if outlier_count > 0:
        print(f"  [INFO] {col}: {outlier_count} outliers detected (not removed)")
```

**Output:** `data/processed/metrics_cleaned.csv` — same columns as input, cleaned and validated.

---

## 3.2 — Feature Engineering Pipeline

**File:** [feature_engineer.py](file:///c:/Github/Pulse/Pulse/ml/scripts/feature_engineer.py)

**Purpose:** Transforms raw metrics into 5 temporally-aware feature vectors. This is the most critical data transformation — these features are what the ML model actually trains on.

**CRITICAL DESIGN PRINCIPLE: PIPELINE ISOLATION**

All features are computed PER `(pipeline_id, container_id)` pair. Feature state from Pipeline A's web server NEVER contaminates Pipeline B's database container. This is achieved by `groupby([pipeline_id, container_id])` before applying rolling windows.

**The 5 features:**

### Feature 1: `cpu_1m_avg` — CPU 1-Minute Rolling Average
```
Formula:    rolling_mean(cpu_usage_pct, window=20)
Window:     20 samples × 3 seconds = 60 seconds = 1 minute
min_periods: 1 (use whatever data is available at start)
Purpose:    Smooths short-term CPU jitter to reveal sustained load
Behavior:   When CPU is stable at 50%, this stays ~50%.
            When CPU spikes to 95%, this slowly rises toward 95%.
            Distinguishes transient spikes from sustained load.
```

### Feature 2: `cpu_5m_avg` — CPU 5-Minute Rolling Average
```
Formula:    rolling_mean(cpu_usage_pct, window=100)
Window:     100 samples × 3 seconds = 300 seconds = 5 minutes
min_periods: 1
Purpose:    Captures longer-term sustained load trends
Behavior:   Responds much slower than cpu_1m_avg.
            A transient spike barely moves this feature.
            A sustained load gradually shifts it upward.
            The GAP between cpu_1m_avg and cpu_5m_avg signals acceleration.
```

### Feature 3: `mem_30s_delta` — Memory 30-Second Delta
```
Formula:    diff(memory_usage_mb, periods=10)
Window:     10 samples × 3 seconds = 30 seconds
Purpose:    Detects memory leaks (monotonically positive = leak)
Behavior:   Stable memory → ~0 delta
            Memory leak → consistently positive delta
            Memory freed → negative delta
            This is THE key feature for memory leak detection.
```

### Feature 4: `net_rx_1m_std` — Network RX 1-Minute Standard Deviation
```
Formula:    rolling_std(network_rx_bytes, window=20)
Window:     20 samples × 3 seconds = 60 seconds = 1 minute
min_periods: 1
Purpose:    Detects traffic spike volatility
Behavior:   Steady traffic → low std (stable bandwidth)
            Burst traffic → high std (volatile, unpredictable)
            DDoS/spike → extremely high std
```

### Feature 5: `cpu_mem_ratio` — CPU/Memory Resource Imbalance
```
Formula:    cpu_usage_pct / (memory_usage_mb / memory_limit_mb * 100)
Window:     Instantaneous (no rolling)
Purpose:    Identifies resource imbalance
Behavior:   High ratio → CPU-bound (common in compute-intensive crashes)
            Low ratio → Memory-bound (common in memory leaks)
            Balanced → healthy operation
            Division by zero guard: if memory_pct == 0, ratio = 0.0
```

**NaN handling after feature computation:**
- `mem_30s_delta`: First 10 samples have NaN (no previous data to diff) → fill with 0.0
- `net_rx_1m_std`: First sample has NaN (can't compute std of 1 value) → fill with 0.0
- `cpu_mem_ratio`: Division by zero when `memory_limit_mb == 0` → fill with 0.0
- `cpu_1m_avg` / `cpu_5m_avg`: Never NaN due to `min_periods=1`

**Output:** `data/processed/metrics_featured.csv` — original columns + 5 feature columns.

---

## Phase 3 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\ml

# Step 1: Preprocessing
python scripts/preprocess.py --input data/raw/ --output data/processed/
# Expected: data/processed/metrics_cleaned.csv created
# Expected: Data quality report printed with 0 nulls

# Step 2: Feature engineering
python scripts/feature_engineer.py
# Expected: data/processed/metrics_featured.csv created
# Expected: 5 new columns present

# Step 3: Validate
python -c "
import pandas as pd
df = pd.read_csv('data/processed/metrics_featured.csv')
features = ['cpu_1m_avg', 'cpu_5m_avg', 'mem_30s_delta', 'net_rx_1m_std', 'cpu_mem_ratio']
print('Feature columns present:', all(f in df.columns for f in features))
print('NaN values in features:', df[features].isnull().sum().sum())
print('Feature statistics:')
print(df[features].describe().round(4).to_string())
"
# Expected: All features present, 0 NaN, reasonable statistics
```

---

# Phase 4: Labeling & Training

**Objective:** Apply the 3-state predictive classification labels to the featured dataset, then train a Random Forest classifier. After this phase, you will have a trained `.pkl` model with metadata, ready for evaluation.

**Deliverables:**
- `ml/scripts/label_data.py` — 3-state predictive labeling with hybrid crash detection
- `ml/scripts/train_model.py` — Training, optional tuning, versioned serialization

**Dependencies:** Phase 3 (feature-engineered CSV)

**Estimated time:** 4-5 hours

---

## 4.1 — Predictive Labeling

**File:** [label_data.py](file:///c:/Github/Pulse/Pulse/ml/scripts/label_data.py)

**Purpose:** Applies the 3-state classification labels that the ML model will learn to predict.

**Labeling strategy (from architecture):**

```
Timeline:  ──────────[healthy]──────────[⚠️ 3 min danger zone]──[💥 CRASH]──
Labels:    ────────── 0 ────────────────── 2 ──────────────────── (event) ──
```

| State | Code | Meaning | Labeling Rule |
|---|---|---|---|
| HEALTHY | 0 | Normal operating range | Default — everything not labeled 1 or 2 |
| TRANSIENT_SPIKE | 1 | High CPU, recovers naturally | `cpu_usage_pct > 90%` AND NOT in a danger zone |
| IMPENDING_CRASH | 2 | Sustained exhaustion | Any sample within 3 minutes BEFORE a crash event |

**Key insight:** We label the 3 minutes BEFORE a crash as state 2, not the crash itself. This teaches the model to recognize PRECURSORS to failure, enabling proactive remediation.

**Crash timestamp sources (hybrid detection):**

| Source | Method | Priority |
|---|---|---|
| Manual file | Read from `data/raw/crash_timestamps.txt` | Highest (ground truth) |
| Auto: CPU+Memory | `cpu >= 98%` AND `memory >= 95%` sustained for 5+ samples | Medium |
| Auto: Telemetry gap | Time gap > 30 seconds between consecutive samples | Lower |

**Labeling algorithm (pseudocode):**
```
1. Initialize all samples as HEALTHY (0)
2. Collect crash timestamps from manual file + auto-detection
3. Deduplicate crashes within 60 seconds of each other
4. For each crash timestamp:
   - Mark all samples in [crash_time - 3min, crash_time) as IMPENDING_CRASH (2)
5. For remaining samples:
   - If cpu_usage_pct > 90% AND system_state != 2:
     - Mark as TRANSIENT_SPIKE (1)
6. Report class distribution with visual bar chart
7. Validate all 3 classes have samples
```

**Complete function signatures:**

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `load_crash_timestamps(path)` | `Path` | `list[pd.Timestamp]` | Read ISO timestamps from file |
| `auto_detect_crashes(df)` | `pd.DataFrame` | `list[pd.Timestamp]` | CPU/memory threshold + telemetry gap detection |
| `main()` | — | None | Full labeling pipeline with reporting |

**Output:** `data/labeled/metrics_labeled.csv` — all previous columns + `system_state` column (0, 1, or 2).

---

## 4.2 — Model Training & Export

**File:** [train_model.py](file:///c:/Github/Pulse/Pulse/ml/scripts/train_model.py)

**Purpose:** Trains the Random Forest classifier and serializes it for Layer 2. Supports both default hyperparameters and optional GridSearchCV tuning.

**Architecture specification:**

| Parameter | Value | Rationale |
|---|---|---|
| Algorithm | `RandomForestClassifier` | Handles class imbalance, provides `predict_proba()`, feature importances |
| `n_estimators` | 100 | 100 trees — good accuracy/speed balance |
| `max_depth` | 10 | Prevents overfitting on noisy telemetry data |
| `class_weight` | `"balanced"` | Auto-adjusts for imbalanced classes (70/15/15 split) |
| `random_state` | 42 | Reproducibility |
| `n_jobs` | -1 | Use all CPU cores for parallel tree building |
| Train/test split | 80/20, `shuffle=False` | **CRITICAL:** Preserve temporal order to prevent data leakage |
| Serialization | `joblib.dump()` | Standard for sklearn models |

**Feature order (MUST match Layer 2's `classifier.py`):**
```python
FEATURE_COLUMNS = [
    "cpu_1m_avg",       # Feature 0
    "cpu_5m_avg",       # Feature 1
    "mem_30s_delta",    # Feature 2
    "net_rx_1m_std",    # Feature 3
    "cpu_mem_ratio",    # Feature 4
]
```

**Training pipeline (9 steps):**

| Step | Operation | Details |
|---|---|---|
| 1 | Load labeled data | Read CSV, sort by timestamp |
| 2 | Prepare features | Extract X (5 features) and y (system_state), fill NaN with 0 |
| 3 | Time-series split | 80% train / 20% test, `shuffle=False` |
| 4 | Train model | Default params or GridSearchCV if `--tune` |
| 5 | Evaluate | Classification report + accuracy on test set |
| 6 | Feature importances | Extract and display importance scores |
| 7 | Serialize model | `joblib.dump()` to `models/devops_rf_model.pkl` |
| 8 | Copy to backend | Auto-copy to `../backend/app/ml/models/` |
| 9 | Save metadata | JSON with training date, params, accuracy, data hash |

**Hyperparameter tuning grid (when `--tune` is passed):**
```python
TUNING_GRID = {
    "n_estimators": [50, 100, 200],
    "max_depth": [5, 10, 15, 20, None],
    "min_samples_split": [2, 5, 10],
    "min_samples_leaf": [1, 2, 4],
    "class_weight": ["balanced", None],
}
# Uses 5-fold cross-validation, optimizes weighted F1 score
```

**Model versioning (v2 enhancement):**
```python
# In addition to the "latest" model, save a versioned copy
version = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
versioned_path = output_path.parent / f"devops_rf_model_v{version}.pkl"
shutil.copy2(output_path, versioned_path)
```

**Training metadata JSON (`models/training_metadata.json`):**
```json
{
  "trained_at": "2026-08-23T14:30:00",
  "model_type": "RandomForestClassifier",
  "sklearn_version": "1.5.1",
  "parameters": {
    "n_estimators": 100,
    "max_depth": 10,
    "class_weight": "balanced",
    "random_state": 42,
    "n_jobs": -1
  },
  "features": ["cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta", "net_rx_1m_std", "cpu_mem_ratio"],
  "target": "system_state",
  "classes": [0, 1, 2],
  "n_train_samples": 4000,
  "n_test_samples": 1000,
  "accuracy": 0.9420,
  "feature_importances": {
    "cpu_1m_avg": 0.2534,
    "cpu_5m_avg": 0.2187,
    "mem_30s_delta": 0.1945,
    "net_rx_1m_std": 0.1721,
    "cpu_mem_ratio": 0.1613
  }
}
```

---

## Phase 4 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\ml

# Step 1: Labeling
python scripts/label_data.py
# Expected: data/labeled/metrics_labeled.csv created
# Expected: system_state column with values {0, 1, 2}
# Expected: ~70% state 0, ~15% state 1, ~15% state 2

# Step 2: Verify label distribution
python -c "
import pandas as pd
df = pd.read_csv('data/labeled/metrics_labeled.csv')
dist = df['system_state'].value_counts().sort_index()
names = {0: 'HEALTHY', 1: 'TRANSIENT_SPIKE', 2: 'IMPENDING_CRASH'}
for state, count in dist.items():
    pct = count / len(df) * 100
    print(f'  State {state} ({names[state]:17s}): {count:6d} ({pct:5.1f}%)')
"

# Step 3: Train model
python scripts/train_model.py
# Expected: models/devops_rf_model.pkl created
# Expected: models/training_metadata.json created
# Expected: Accuracy > 80%
# Expected: Model copied to ../backend/app/ml/models/

# Step 4: Train with tuning (optional, slower)
python scripts/train_model.py --tune
# Expected: Best parameters and CV score printed

# Step 5: Verify model loads correctly
python -c "
import joblib, numpy as np
model = joblib.load('models/devops_rf_model.pkl')
features = np.array([[45.2, 42.1, 3.5, 15000, 1.2]])
pred = model.predict(features)
proba = model.predict_proba(features)
print(f'Prediction: {pred[0]}')
print(f'Confidence: {proba[0]}')
print(f'Classes: {model.classes_}')
print(f'Features expected: {model.n_features_in_}')
"
# Expected: Prediction in {0, 1, 2}, confidence array of 3 probabilities
```

---

# Phase 5: Evaluation & Integration

**Objective:** Generate a comprehensive evaluation report with 6 visualizations, build the interactive Jupyter notebook, and deploy the trained model to Layer 2. After this phase, the entire ML pipeline is complete and the model is ready for live inference.

**Deliverables:**
- `ml/scripts/evaluate.py` — 6 charts + text report
- `ml/notebooks/feature_engineering.ipynb` — Interactive exploration notebook

**Dependencies:** Phase 4 (trained model + labeled data)

**Estimated time:** 4-5 hours

---

## 5.1 — Model Evaluation & Reporting

**File:** [evaluate.py](file:///c:/Github/Pulse/Pulse/ml/scripts/evaluate.py)

**Purpose:** Generates a comprehensive evaluation package with 6 visualizations and a detailed text report. These artifacts are critical for project documentation and presentation.

**6 visualizations generated:**

| # | Chart | File | Description |
|---|---|---|---|
| 1 | Confusion Matrix | `reports/confusion_matrix.png` | Heatmap showing correct vs incorrect predictions per class |
| 2 | Feature Importance | `reports/feature_importance.png` | Horizontal bar chart showing which features drive predictions |
| 3 | Confidence Distribution | `reports/confidence_distribution.png` | Per-class histogram of prediction confidence scores |
| 4 | ROC Curves | `reports/roc_curves.png` | One-vs-Rest ROC curves with AUC scores per class |
| 5 | Learning Curve | `reports/learning_curve.png` | (NEW) Training vs validation accuracy as data increases |
| 6 | Prediction Timeline | `reports/prediction_timeline.png` | (NEW) Time-series plot showing actual vs predicted labels |

**Complete function signatures:**

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `plot_confusion_matrix(y_true, y_pred, path)` | `array, array, Path` | None | Seaborn heatmap with counts |
| `plot_feature_importance(model, names, path)` | `model, list, Path` | None | Horizontal bar chart with value labels |
| `plot_confidence_distribution(model, X, y, path)` | `model, array, array, Path` | None | 3-panel histogram (one per class) |
| `plot_roc_curves(model, X, y, path)` | `model, array, array, Path` | None | OvR ROC curves with AUC in legend |
| `plot_learning_curve(model, X, y, path)` | `model, array, array, Path` | None | (NEW) Train/val accuracy vs sample size |
| `plot_prediction_timeline(timestamps, y_true, y_pred, path)` | `array, array, array, Path` | None | (NEW) Time-series with colored labels |
| `main()` | — | None | Load model + data, run all plots, generate report |

**Text evaluation report structure:**

```
╔══════════════════════════════════════════════════════════════╗
║          PULSE ML MODEL — EVALUATION REPORT                  ║
╚══════════════════════════════════════════════════════════════╝

Generated: 2026-08-23T14:30:00
Model:     models/devops_rf_model.pkl
Data:      data/labeled/metrics_labeled.csv

════════════════════════════════════════════════════════════════
  OVERALL METRICS
════════════════════════════════════════════════════════════════

  Accuracy:     0.9420 (94.20%)
  CV Mean F1:   0.9315 ± 0.0082
  CV F1 Scores: [0.9287, 0.9342, 0.9299, 0.9301, 0.9346]

════════════════════════════════════════════════════════════════
  PER-CLASS CLASSIFICATION REPORT
════════════════════════════════════════════════════════════════

              precision  recall  f1-score  support
  HEALTHY       0.97     0.98     0.97      700
  TRANSIENT     0.89     0.85     0.87      150
  CRASH         0.92     0.93     0.93      150

════════════════════════════════════════════════════════════════
  FEATURE IMPORTANCES
════════════════════════════════════════════════════════════════

  cpu_1m_avg          : 0.2534 ██████████
  cpu_5m_avg          : 0.2187 ████████
  mem_30s_delta       : 0.1945 ███████
  net_rx_1m_std       : 0.1721 ██████
  cpu_mem_ratio       : 0.1613 ██████

════════════════════════════════════════════════════════════════
  MODEL PARAMETERS
════════════════════════════════════════════════════════════════

  n_estimators:   100
  max_depth:      10
  class_weight:   balanced
  n_features:     5
  classes:        [0, 1, 2]

════════════════════════════════════════════════════════════════
  GENERATED ARTIFACTS
════════════════════════════════════════════════════════════════

  reports/confusion_matrix.png
  reports/feature_importance.png
  reports/confidence_distribution.png
  reports/roc_curves.png
  reports/learning_curve.png
  reports/prediction_timeline.png
  reports/evaluation_report.txt
```

---

## 5.2 — Jupyter Notebook

**File:** [feature_engineering.ipynb](file:///c:/Github/Pulse/Pulse/ml/notebooks/feature_engineering.ipynb)

**Purpose:** Interactive exploration notebook for development, documentation, and presentation. Contains the complete ML workflow with inline visualizations and explanations.

**Notebook structure (9 sections):**

| # | Section | Content | Key Outputs |
|---|---|---|---|
| 1 | **Setup & Imports** | Load libraries, set plotting style (`seaborn-v0_8-darkgrid`), define constants (window sizes, feature names) | — |
| 2 | **Load Raw Data** | `pd.read_csv()`, `df.shape`, `df.dtypes`, `df.head(10)`, `df.describe()` | Data overview table |
| 3 | **Exploratory Data Analysis** | Time-series plots of CPU, memory, network per container; distribution histograms; correlation heatmap (`sns.heatmap`) | 3-4 inline plots |
| 4 | **Feature Engineering** | Demonstrate each of the 5 features with before/after plots; show rolling window effect visually; compare feature values across healthy vs crash data | 5 feature plots + comparison |
| 5 | **Predictive Labeling** | Visualize the 3-minute danger zones overlaid on time-series; show class distribution bar chart | Danger zone plot + distribution |
| 6 | **Train/Test Split** | Visualize the temporal split boundary on the timeline; verify class distribution in both sets | Split visualization |
| 7 | **Model Training** | `RandomForestClassifier(**params).fit(X_train, y_train)`; print parameters | Training output |
| 8 | **Evaluation** | Inline confusion matrix, classification report, feature importance bar chart, ROC curves | 4 inline plots |
| 9 | **Export Model** | `joblib.dump(model, path)`; verify file exists and size; load and test with sample features | Model file verification |

**Note:** Since `.ipynb` files cannot be written directly by the tools, we create this as a Python script that uses `nbformat` to generate the notebook JSON programmatically, OR create the notebook manually in Jupyter.

---

## 5.3 — Layer 2 Integration

After training and evaluation, the model must be deployed to Layer 2:

```bash
# Automatic (done by train_model.py):
# The training script copies the model to:
#   ../backend/app/ml/models/devops_rf_model.pkl

# Manual verification:
cd c:\Github\Pulse\Pulse\backend
python -c "
import joblib, numpy as np
model = joblib.load('app/ml/models/devops_rf_model.pkl')
features = np.array([[85.0, 82.0, 15.0, 50000.0, 1.7]])
pred = model.predict(features)
proba = model.predict_proba(features)
print(f'Prediction: {pred[0]} (expected: 2 IMPENDING_CRASH)')
print(f'Confidence: {max(proba[0]):.3f}')
"
# Expected: Prediction should lean toward 2 (crash) for high CPU + memory delta
```

**Integration contract with Layer 2:**
- **File path:** `backend/app/ml/models/devops_rf_model.pkl`
- **Format:** joblib-serialized sklearn `RandomForestClassifier`
- **Input shape:** `(1, 5)` numpy array
- **Feature order:** `[cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]`
- **Output:** `predict()` returns `int` in `{0, 1, 2}`; `predict_proba()` returns `float[3]`
- **Classes:** `model.classes_` must be `[0, 1, 2]`

---

## Phase 5 — Final Verification Checklist

```bash
# ═══════════════════════════════════════════════════════════════════
# COMPLETE END-TO-END PIPELINE TEST
# ═══════════════════════════════════════════════════════════════════

cd c:\Github\Pulse\Pulse\ml

# ── Method 1: Pipeline runner (single command) ──
python scripts/run_pipeline.py --synthetic --samples 5000
# Expected: All 6 steps complete with ✅

# ── Method 2: Step-by-step ──
python scripts/generate_synthetic_data.py --samples 5000 --output data/raw/
python scripts/preprocess.py
python scripts/feature_engineer.py
python scripts/label_data.py
python scripts/train_model.py
python scripts/evaluate.py

# ── Verify all outputs ──
python -c "
from pathlib import Path
files = [
    'data/raw/container_metrics_raw.csv',
    'data/raw/crash_timestamps.txt',
    'data/processed/metrics_cleaned.csv',
    'data/processed/metrics_featured.csv',
    'data/labeled/metrics_labeled.csv',
    'models/devops_rf_model.pkl',
    'models/training_metadata.json',
    'reports/confusion_matrix.png',
    'reports/feature_importance.png',
    'reports/confidence_distribution.png',
    'reports/roc_curves.png',
    'reports/evaluation_report.txt',
]
for f in files:
    p = Path(f)
    status = '✅' if p.exists() else '❌'
    size = f'{p.stat().st_size / 1024:.1f} KB' if p.exists() else 'MISSING'
    print(f'  {status} {f} ({size})')
"

# ── Verify Layer 2 integration ──
python -c "
import joblib, numpy as np
model = joblib.load('models/devops_rf_model.pkl')
print(f'Model type: {type(model).__name__}')
print(f'Classes: {model.classes_}')
print(f'Features: {model.n_features_in_}')

# Test healthy prediction
healthy = np.array([[35.0, 33.0, 0.5, 8000, 0.7]])
print(f'Healthy input → prediction={model.predict(healthy)[0]}, confidence={max(model.predict_proba(healthy)[0]):.3f}')

# Test crash prediction
crash = np.array([[95.0, 88.0, 25.0, 80000, 2.1]])
print(f'Crash input   → prediction={model.predict(crash)[0]}, confidence={max(model.predict_proba(crash)[0]):.3f}')
"
```

---

## Complete Data Flow Diagram

```mermaid
graph TD
    subgraph "Phase 2 — Data Collection"
        STRESS["stress_test.sh\n<i>5 load scenarios</i>"]
        CRASH_SIM["simulate_crash.sh\n<i>Controlled OOM crashes</i>"]
        CAPTURE["capture_telemetry.py\n<i>Redis → CSV</i>"]
        SYNTH["generate_synthetic_data.py\n<i>Fallback data</i>"]
    end

    subgraph "Phase 3 — Data Processing"
        PREPROCESS["preprocess.py\n<i>Clean & validate</i>"]
        FEATURES["feature_engineer.py\n<i>5 rolling features</i>"]
    end

    subgraph "Phase 4 — Labeling & Training"
        LABEL["label_data.py\n<i>3-state classification</i>"]
        TRAIN["train_model.py\n<i>Random Forest</i>"]
    end

    subgraph "Phase 5 — Evaluation & Integration"
        EVAL["evaluate.py\n<i>6 charts + report</i>"]
        NOTEBOOK["feature_engineering.ipynb\n<i>Interactive EDA</i>"]
        DEPLOY["Layer 2\nBackend"]
    end

    STRESS --> CAPTURE
    CRASH_SIM --> CAPTURE
    SYNTH --> PREPROCESS
    CAPTURE --> PREPROCESS
    CRASH_SIM -->|crash_timestamps.txt| LABEL

    PREPROCESS -->|metrics_cleaned.csv| FEATURES
    FEATURES -->|metrics_featured.csv| LABEL
    LABEL -->|metrics_labeled.csv| TRAIN
    TRAIN -->|devops_rf_model.pkl| EVAL
    TRAIN -->|devops_rf_model.pkl| DEPLOY

    style STRESS fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CRASH_SIM fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CAPTURE fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style SYNTH fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style PREPROCESS fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style FEATURES fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style LABEL fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style TRAIN fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style EVAL fill:#e94560,stroke:#fff,color:#fff
    style NOTEBOOK fill:#e94560,stroke:#fff,color:#fff
    style DEPLOY fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
```

---

## File Manifest — All 18 Files

| # | File Path | Phase | Type | Lines (est.) |
|---|---|---|---|---|
| 1 | `ml/requirements.txt` | 1 | Dependencies | 25 |
| 2 | `ml/README.md` | 1 | Documentation | 65 |
| 3 | `ml/scripts/run_pipeline.py` | 1 | Pipeline runner | 200 |
| 4 | `ml/data/raw/.gitkeep` | 1 | Directory | 0 |
| 5 | `ml/data/processed/.gitkeep` | 1 | Directory | 0 |
| 6 | `ml/data/labeled/.gitkeep` | 1 | Directory | 0 |
| 7 | `ml/models/.gitkeep` | 1 | Directory | 0 |
| 8 | `ml/reports/.gitkeep` | 1 | Directory | 0 |
| 9 | `infrastructure/scripts/stress_test.sh` | 2 | Load testing | 80 |
| 10 | `infrastructure/scripts/simulate_crash.sh` | 2 | Crash injection | 60 |
| 11 | `ml/scripts/capture_telemetry.py` | 2 | Telemetry capture | 120 |
| 12 | `ml/scripts/generate_synthetic_data.py` | 2 | Synthetic data | 180 |
| 13 | `ml/scripts/preprocess.py` | 3 | Data cleaning | 140 |
| 14 | `ml/scripts/feature_engineer.py` | 3 | Feature pipeline | 120 |
| 15 | `ml/scripts/label_data.py` | 4 | Predictive labeling | 170 |
| 16 | `ml/scripts/train_model.py` | 4 | Model training | 200 |
| 17 | `ml/scripts/evaluate.py` | 5 | Evaluation + charts | 320 |
| 18 | `ml/notebooks/feature_engineering.ipynb` | 5 | Interactive notebook | ~400 |
| | | | **Total** | **~2,080** |

---

## Dependency Graph

```mermaid
graph TD
    subgraph "Phase 1 — Foundation"
        REQS["requirements.txt\n<i>All dependencies</i>"]
        README["README.md\n<i>Documentation</i>"]
        RUNNER["run_pipeline.py\n<i>Pipeline executor</i>"]
    end

    subgraph "Phase 2 — Data"
        STRESS["stress_test.sh"]
        CRASH["simulate_crash.sh"]
        CAPTURE["capture_telemetry.py"]
        SYNTH["generate_synthetic_data.py"]
    end

    subgraph "Phase 3 — Processing"
        PREPROC["preprocess.py"]
        FEAT["feature_engineer.py"]
    end

    subgraph "Phase 4 — ML"
        LABEL["label_data.py"]
        TRAIN["train_model.py"]
    end

    subgraph "Phase 5 — Output"
        EVALUATE["evaluate.py"]
        NOTEBOOK["feature_engineering.ipynb"]
    end

    REQS --> CAPTURE
    REQS --> SYNTH
    REQS --> PREPROC
    REQS --> FEAT
    REQS --> LABEL
    REQS --> TRAIN
    REQS --> EVALUATE

    RUNNER --> SYNTH
    RUNNER --> CAPTURE
    RUNNER --> PREPROC
    RUNNER --> FEAT
    RUNNER --> LABEL
    RUNNER --> TRAIN
    RUNNER --> EVALUATE

    SYNTH --> PREPROC
    CAPTURE --> PREPROC
    CRASH --> LABEL

    PREPROC --> FEAT
    FEAT --> LABEL
    LABEL --> TRAIN
    TRAIN --> EVALUATE
    LABEL --> EVALUATE
    LABEL --> NOTEBOOK

    style RUNNER fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
    style REQS fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
    style SYNTH fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CAPTURE fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style PREPROC fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style FEAT fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style TRAIN fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style LABEL fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style EVALUATE fill:#e94560,stroke:#fff,color:#fff
    style NOTEBOOK fill:#e94560,stroke:#fff,color:#fff
```

---

> [!TIP]
> **Quick Start — Fastest Path to a Trained Model:**
> ```bash
> cd ml
> python -m venv .venv && .venv\Scripts\activate
> pip install -r requirements.txt
> python scripts/run_pipeline.py --synthetic --samples 5000
> ```
> This single command generates data, preprocesses, engineers features, labels, trains, and evaluates — producing a production-ready `.pkl` model in under 2 minutes.

> [!IMPORTANT]
> **Key Success Metrics:**
> - Model accuracy: **≥ 80%** on temporal test set
> - Cross-validation F1: **≥ 0.75** (weighted, 5-fold)
> - IMPENDING_CRASH (state 2) recall: **≥ 85%** — missing a crash is worse than a false alarm
> - Feature engineering: **0 NaN** values in output
> - Labeling: **All 3 classes** must have samples in both train and test sets
> - Model file size: **< 10 MB** (serialized `.pkl`)
> - Pipeline runtime: **< 5 minutes** for 5,000 synthetic samples

> [!WARNING]
> **Temporal Data Leakage Prevention:** The train/test split MUST use `shuffle=False`. If shuffled, future data (which includes crash patterns) leaks into the training set, artificially inflating accuracy. In production, the model would perform significantly worse. This is the most common ML mistake in time-series classification.

> [!CAUTION]
> **Feature Order Contract:** The 5 features MUST be extracted in the exact order `[cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]` in BOTH `train_model.py` AND Layer 2's `classifier.py`. Mismatched feature order silently produces garbage predictions with high confidence — the model won't error, it will just be wrong.
