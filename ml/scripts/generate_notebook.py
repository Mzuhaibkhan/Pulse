"""
Pulse ML Pipeline — Notebook Generator

Generates the feature_engineering.ipynb notebook programmatically using
nbformat. Run this once to create the notebook; then open it in Jupyter.

Usage:
    python scripts/generate_notebook.py
    jupyter notebook notebooks/feature_engineering.ipynb
"""

import json
from pathlib import Path

import nbformat
from nbformat.v4 import (
    new_notebook,
    new_markdown_cell,
    new_code_cell,
)


def build_notebook() -> nbformat.NotebookNode:
    """Build the complete feature engineering notebook with 9 sections."""
    nb = new_notebook()
    nb.metadata = {
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        },
        "language_info": {
            "name": "python",
            "version": "3.11.0",
        },
    }

    cells = []

    # ── Section 1: Setup & Imports ─────────────────────────────────────
    cells.append(new_markdown_cell("""# Pulse ML Pipeline — Feature Engineering Notebook

**Layer 3 — Intelligence Core**

This notebook walks through the complete ML pipeline interactively:
from raw telemetry data → feature engineering → labeling → training → evaluation.

---"""))

    cells.append(new_markdown_cell("## 1. Setup & Imports"))
    cells.append(new_code_cell("""\
import warnings
warnings.filterwarnings("ignore")

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import seaborn as sns
import joblib
from pathlib import Path
from datetime import timedelta

# Plotting style
plt.style.use("seaborn-v0_8-darkgrid")
sns.set_palette("husl")
%matplotlib inline

# ── Window sizes (must match Layer 2's feature_engine.py) ──────────────
WINDOW_1M  = 20    # 20 samples × 3s = 1 minute
WINDOW_5M  = 100   # 100 samples × 3s = 5 minutes
WINDOW_30S = 10    # 10 samples × 3s = 30 seconds

FEATURE_COLUMNS = [
    "cpu_1m_avg",
    "cpu_5m_avg",
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
]

LABEL_NAMES  = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}
CLASS_COLORS = {0: "#a6e3a1", 1: "#f9e2af", 2: "#f38ba8"}

print("✅ Imports OK")
print(f"   pandas  {pd.__version__}")
print(f"   numpy   {np.__version__}")
print(f"   seaborn {sns.__version__}")
"""))

    # ── Section 2: Load Raw Data ────────────────────────────────────────
    cells.append(new_markdown_cell("## 2. Load Raw Data"))
    cells.append(new_code_cell("""\
RAW_CSV = Path("data/raw/container_metrics_raw.csv")

if not RAW_CSV.exists():
    print("⚠️  Raw data not found. Generating synthetic data...")
    import subprocess, sys
    subprocess.run([sys.executable, "scripts/generate_synthetic_data.py",
                    "--samples", "3000", "--output", "data/raw/"], check=True)

df_raw = pd.read_csv(RAW_CSV)
df_raw["timestamp"] = pd.to_datetime(df_raw["timestamp"], utc=True)
df_raw = df_raw.sort_values("timestamp").reset_index(drop=True)

print(f"Shape:      {df_raw.shape}")
print(f"Containers: {df_raw['container_id'].nunique()}")
print(f"Pipelines:  {df_raw['pipeline_id'].nunique()}")
print(f"Time range: {df_raw['timestamp'].iloc[0]} → {df_raw['timestamp'].iloc[-1]}")
print()
df_raw.head(10)
"""))

    cells.append(new_code_cell("""\
# Column dtypes and null check
print("Column types:")
print(df_raw.dtypes.to_string())
print()
print(f"Null values: {df_raw.isnull().sum().sum()}")
"""))

    cells.append(new_code_cell("""\
# Descriptive statistics
df_raw.describe().round(2)
"""))

    # ── Section 3: EDA ──────────────────────────────────────────────────
    cells.append(new_markdown_cell("## 3. Exploratory Data Analysis"))
    cells.append(new_code_cell("""\
# Pick one container for time-series plots
sample_container = df_raw["container_id"].iloc[0]
df_c = df_raw[df_raw["container_id"] == sample_container].copy()

fig, axes = plt.subplots(3, 1, figsize=(14, 9), sharex=True)
fig.suptitle(f"Raw Telemetry — Container: {sample_container[:12]}…", fontsize=13)

axes[0].plot(df_c["timestamp"], df_c["cpu_usage_pct"],
             color="#89b4fa", linewidth=0.8, alpha=0.8)
axes[0].set_ylabel("CPU (%)")
axes[0].set_ylim(0, 105)

axes[1].plot(df_c["timestamp"], df_c["memory_usage_mb"],
             color="#cba6f7", linewidth=0.8, alpha=0.8)
axes[1].set_ylabel("Memory (MB)")

axes[2].plot(df_c["timestamp"], df_c["network_rx_bytes"] / 1e6,
             color="#f9e2af", linewidth=0.8, alpha=0.8)
axes[2].set_ylabel("Net RX (MB/s)")
axes[2].set_xlabel("Timestamp")

fig.autofmt_xdate()
plt.tight_layout()
plt.show()
"""))

    cells.append(new_code_cell("""\
# Distribution histograms for key metrics
fig, axes = plt.subplots(2, 2, figsize=(12, 8))
fig.suptitle("Metric Distributions (all containers)", fontsize=13)

metrics = ["cpu_usage_pct", "memory_usage_mb", "network_rx_bytes", "tcp_connections"]
colors  = ["#89b4fa", "#cba6f7", "#f9e2af", "#a6e3a1"]
for ax, metric, color in zip(axes.flat, metrics, colors):
    ax.hist(df_raw[metric], bins=40, color=color, edgecolor="white", linewidth=0.3)
    ax.set_title(metric)
    ax.set_xlabel("Value")
    ax.set_ylabel("Count")

plt.tight_layout()
plt.show()
"""))

    cells.append(new_code_cell("""\
# Correlation heatmap
numeric_cols = ["cpu_usage_pct", "memory_usage_mb", "network_rx_bytes",
                "tcp_connections", "packet_drops"]
corr = df_raw[numeric_cols].corr()

fig, ax = plt.subplots(figsize=(8, 6))
sns.heatmap(corr, annot=True, fmt=".2f", cmap="coolwarm",
            center=0, linewidths=0.5, ax=ax)
ax.set_title("Feature Correlation Matrix", fontsize=13)
plt.tight_layout()
plt.show()
"""))

    # ── Section 4: Feature Engineering ─────────────────────────────────
    cells.append(new_markdown_cell("""\
## 4. Feature Engineering

Each feature is computed **per (pipeline_id, container_id) pair** to prevent
cross-container contamination. This matches the isolation guarantee in Layer 2's
`feature_engine.py`."""))

    cells.append(new_code_cell("""\
# Load preprocessed data (or run preprocess.py first)
CLEAN_CSV = Path("data/processed/metrics_cleaned.csv")

if not CLEAN_CSV.exists():
    print("Running preprocess.py...")
    import subprocess, sys
    subprocess.run([sys.executable, "scripts/preprocess.py"], check=True)

df_clean = pd.read_csv(CLEAN_CSV)
df_clean["timestamp"] = pd.to_datetime(df_clean["timestamp"], utc=True)
df_clean = df_clean.sort_values("timestamp").reset_index(drop=True)
print(f"Cleaned data: {df_clean.shape}")
"""))

    cells.append(new_code_cell("""\
# Compute features for the sample container to visualize
df_c = df_clean[df_clean["container_id"] == sample_container].copy().reset_index(drop=True)

# Feature 1 & 2: cpu_1m_avg and cpu_5m_avg
df_c["cpu_1m_avg"] = df_c["cpu_usage_pct"].rolling(WINDOW_1M, min_periods=1).mean()
df_c["cpu_5m_avg"] = df_c["cpu_usage_pct"].rolling(WINDOW_5M, min_periods=1).mean()

# Feature 3: mem_30s_delta
df_c["mem_30s_delta"] = df_c["memory_usage_mb"].diff(WINDOW_30S).fillna(0)

# Feature 4: net_rx_1m_std
df_c["net_rx_1m_std"] = (
    df_c["network_rx_bytes"].rolling(WINDOW_1M, min_periods=1).std().fillna(0)
)

# Feature 5: cpu_mem_ratio
mem_pct = np.where(df_c["memory_limit_mb"] > 0,
                   df_c["memory_usage_mb"] / df_c["memory_limit_mb"] * 100, 0)
df_c["cpu_mem_ratio"] = np.where(mem_pct > 0, df_c["cpu_usage_pct"] / mem_pct, 0)

print("✅ Features computed")
df_c[FEATURE_COLUMNS].describe().round(4)
"""))

    cells.append(new_code_cell("""\
# Visualize CPU features: raw vs 1m vs 5m rolling average
fig, axes = plt.subplots(3, 1, figsize=(14, 9), sharex=True)
fig.suptitle("CPU Rolling Averages (raw vs 1-min vs 5-min)", fontsize=13)

axes[0].plot(df_c["timestamp"], df_c["cpu_usage_pct"],
             alpha=0.5, linewidth=0.6, color="#cdd6f4", label="Raw CPU%")
axes[0].plot(df_c["timestamp"], df_c["cpu_1m_avg"],
             linewidth=1.5, color="#89b4fa", label="cpu_1m_avg (window=20)")
axes[0].set_ylabel("CPU (%)");  axes[0].legend(fontsize=9)

axes[1].plot(df_c["timestamp"], df_c["cpu_usage_pct"],
             alpha=0.3, linewidth=0.6, color="#cdd6f4", label="Raw CPU%")
axes[1].plot(df_c["timestamp"], df_c["cpu_5m_avg"],
             linewidth=1.5, color="#cba6f7", label="cpu_5m_avg (window=100)")
axes[1].set_ylabel("CPU (%)");  axes[1].legend(fontsize=9)

axes[2].plot(df_c["timestamp"], df_c["mem_30s_delta"],
             linewidth=1, color="#f38ba8", label="mem_30s_delta")
axes[2].axhline(0, color="#6c7086", linestyle="--", linewidth=0.8)
axes[2].set_ylabel("Δ Memory (MB)"); axes[2].legend(fontsize=9)
axes[2].set_xlabel("Timestamp")

fig.autofmt_xdate(); plt.tight_layout(); plt.show()
"""))

    # ── Section 5: Predictive Labeling ─────────────────────────────────
    cells.append(new_markdown_cell("""\
## 5. Predictive Labeling

We label the **3 minutes BEFORE** each crash as `IMPENDING_CRASH (2)`, teaching
the model to detect precursors rather than the crash itself."""))

    cells.append(new_code_cell("""\
# Load labeled data (or run label_data.py first)
LABELED_CSV = Path("data/labeled/metrics_labeled.csv")

if not LABELED_CSV.exists():
    # First need featured data
    FEATURED_CSV = Path("data/processed/metrics_featured.csv")
    if not FEATURED_CSV.exists():
        import subprocess, sys
        subprocess.run([sys.executable, "scripts/feature_engineer.py"], check=True)
    import subprocess, sys
    subprocess.run([sys.executable, "scripts/label_data.py"], check=True)

df_labeled = pd.read_csv(LABELED_CSV)
df_labeled["timestamp"] = pd.to_datetime(df_labeled["timestamp"], utc=True)
df_labeled = df_labeled.sort_values("timestamp").reset_index(drop=True)

print(f"Labeled data: {df_labeled.shape}")
dist = df_labeled["system_state"].value_counts().sort_index()
for state, count in dist.items():
    pct = 100 * count / len(df_labeled)
    bar = "█" * int(30 * pct / 100)
    print(f"  State {state} ({LABEL_NAMES[state]:17s}): {count:6,} ({pct:5.1f}%)  {bar}")
"""))

    cells.append(new_code_cell("""\
# Class distribution bar chart
fig, ax = plt.subplots(figsize=(8, 4))
states = [0, 1, 2]
counts = [dist.get(s, 0) for s in states]
colors = [CLASS_COLORS[s] for s in states]
bars = ax.bar([LABEL_NAMES[s] for s in states], counts, color=colors,
              edgecolor="white", linewidth=1)
for bar, count in zip(bars, counts):
    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 20,
            f"{count:,}", ha="center", fontsize=10)
ax.set_ylabel("Sample Count"); ax.set_title("Class Distribution", fontsize=13)
ax.spines[["top", "right"]].set_visible(False)
plt.tight_layout(); plt.show()
"""))

    # ── Section 6: Train/Test Split ─────────────────────────────────────
    cells.append(new_markdown_cell("""\
## 6. Train / Test Split

**`shuffle=False` is critical.** Rolling-window features computed from future
samples would appear in training data if shuffled — causing data leakage."""))

    cells.append(new_code_cell("""\
X = df_labeled[FEATURE_COLUMNS].fillna(0.0).values
y = df_labeled["system_state"].values
split_idx = int(len(X) * 0.80)

X_train, X_test = X[:split_idx], X[split_idx:]
y_train, y_test = y[:split_idx], y[split_idx:]

print(f"Train: {len(X_train):,} samples ({100*len(X_train)/len(X):.0f}%)")
print(f"Test:  {len(X_test):,} samples  ({100*len(X_test)/len(X):.0f}%)")
print()
for split_name, y_split in [("Train", y_train), ("Test", y_test)]:
    print(f"{split_name} class distribution:")
    for s in [0, 1, 2]:
        count = (y_split == s).sum()
        pct = 100 * count / len(y_split)
        print(f"  {LABEL_NAMES[s]:17s}: {count:6,} ({pct:5.1f}%)")
    print()
"""))

    # ── Section 7: Model Training ────────────────────────────────────────
    cells.append(new_markdown_cell("## 7. Model Training"))
    cells.append(new_code_cell("""\
from sklearn.ensemble import RandomForestClassifier

params = {
    "n_estimators": 100,
    "max_depth":    10,
    "class_weight": "balanced",
    "random_state": 42,
    "n_jobs":       -1,
}
print(f"Training RandomForestClassifier with params: {params}")

model = RandomForestClassifier(**params)
model.fit(X_train, y_train)

print(f"\\n✅ Training complete!")
print(f"   n_estimators:   {model.n_estimators}")
print(f"   max_depth:      {model.max_depth}")
print(f"   n_features_in:  {model.n_features_in_}")
print(f"   classes:        {model.classes_}")
"""))

    # ── Section 8: Evaluation ────────────────────────────────────────────
    cells.append(new_markdown_cell("## 8. Evaluation"))
    cells.append(new_code_cell("""\
from sklearn.metrics import (
    accuracy_score, classification_report, confusion_matrix,
    roc_curve, auc
)
from sklearn.preprocessing import label_binarize

y_pred  = model.predict(X_test)
y_proba = model.predict_proba(X_test)
accuracy = accuracy_score(y_test, y_pred)

print(f"Test Accuracy: {accuracy:.4f} ({accuracy*100:.2f}%)\\n")
print(classification_report(y_test, y_pred,
      target_names=[LABEL_NAMES[c] for c in sorted(model.classes_)]))
"""))

    cells.append(new_code_cell("""\
# Confusion matrix
from sklearn.metrics import ConfusionMatrixDisplay
fig, ax = plt.subplots(figsize=(7, 5))
cm = confusion_matrix(y_test, y_pred, labels=[0, 1, 2])
sns.heatmap(cm, annot=True, fmt="d", cmap="Blues",
            xticklabels=[LABEL_NAMES[i] for i in range(3)],
            yticklabels=[LABEL_NAMES[i] for i in range(3)],
            ax=ax, linewidths=0.5)
ax.set_xlabel("Predicted"); ax.set_ylabel("True")
ax.set_title("Confusion Matrix", fontsize=13)
plt.xticks(rotation=30, ha="right"); plt.tight_layout(); plt.show()
"""))

    cells.append(new_code_cell("""\
# Feature importances
importances = model.feature_importances_
indices = np.argsort(importances)
fig, ax = plt.subplots(figsize=(8, 4))
ax.barh([FEATURE_COLUMNS[i] for i in indices], importances[indices],
        color="#89b4fa", edgecolor="#1e1e2e")
ax.set_xlabel("Importance (Gini)")
ax.set_title("Feature Importances", fontsize=13)
ax.spines[["top", "right"]].set_visible(False)
plt.tight_layout(); plt.show()
"""))

    # ── Section 9: Export ────────────────────────────────────────────────
    cells.append(new_markdown_cell("## 9. Export Model"))
    cells.append(new_code_cell("""\
import shutil

model_path = Path("models/devops_rf_model.pkl")
model_path.parent.mkdir(parents=True, exist_ok=True)
joblib.dump(model, model_path)

size_kb = model_path.stat().st_size / 1024
print(f"✅ Model saved: {model_path} ({size_kb:.1f} KB)")

# Copy to Layer 2 backend
backend_path = Path("../backend/app/ml/models/devops_rf_model.pkl")
backend_path.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(model_path, backend_path)
print(f"✅ Copied to Layer 2: {backend_path}")

# Verify it loads and predicts correctly
loaded = joblib.load(model_path)
sample_healthy = np.array([[35.0, 33.0, 0.5,  8000, 0.7]])
sample_crash   = np.array([[95.0, 88.0, 25.0, 80000, 2.1]])
print()
print(f"Model type:    {type(loaded).__name__}")
print(f"Classes:       {loaded.classes_}")
print(f"Features:      {loaded.n_features_in_}")
print()
for label, sample in [("Healthy input", sample_healthy), ("Crash input", sample_crash)]:
    pred  = loaded.predict(sample)[0]
    proba = loaded.predict_proba(sample)[0]
    print(f"{label} → {LABEL_NAMES[pred]} (confidence: {max(proba):.3f})")
"""))

    nb.cells = cells
    return nb


def main():
    output_path = Path("notebooks/feature_engineering.ipynb")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Generating notebook: {output_path}")
    nb = build_notebook()

    with open(output_path, "w", encoding="utf-8") as f:
        nbformat.write(nb, f)

    size_kb = output_path.stat().st_size / 1024
    print(f"✅ Notebook saved: {output_path} ({size_kb:.1f} KB)")
    print(f"\nTo open:")
    print(f"  cd {Path.cwd()}")
    print(f"  jupyter notebook {output_path}")


if __name__ == "__main__":
    main()
