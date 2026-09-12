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

## Directory Structure

```
ml/
├── notebooks/
│   └── feature_engineering.ipynb       # Interactive exploration notebook
├── scripts/
│   ├── run_pipeline.py                 # Single-command pipeline runner
│   ├── capture_telemetry.py            # Subscribe to Redis, dump to CSV
│   ├── generate_synthetic_data.py      # Fallback: synthetic data generator
│   ├── preprocess.py                   # Raw CSV cleaning & validation
│   ├── feature_engineer.py             # Rolling-window feature computation
│   ├── label_data.py                   # Predictive labeling (3-min windows)
│   ├── train_model.py                  # Model training & serialization
│   └── evaluate.py                     # Model evaluation & reporting
├── data/
│   ├── raw/                            # Raw CSVs captured from telemetry
│   ├── processed/                      # Cleaned & feature-engineered CSVs
│   └── labeled/                        # Labeled training-ready CSVs
├── models/                             # Trained model artifacts
├── reports/                            # Evaluation reports & plots
└── requirements.txt
```

## Resuming a Failed Pipeline

If a step fails mid-pipeline, fix the issue and resume from that step:

```bash
# Example: feature engineering failed, resume from step 3
python scripts/run_pipeline.py --synthetic --samples 5000 --from-step 3
```

## Performance Targets

| Metric | Target |
|---|---|
| ML inference latency | < 1 ms per prediction |
| Model accuracy | > 90% on test set |
| Class imbalance handling | Stratified split preserving 70/20/10 distribution |
| Training data minimum | 2,000 labeled samples |
