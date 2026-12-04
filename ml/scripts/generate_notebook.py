"""Generate a notebook that delegates ML logic to the shared pipeline modules."""

from pathlib import Path

import nbformat
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook


def build_notebook() -> nbformat.NotebookNode:
    """Build an interactive view of the canonical eight-step pipeline."""
    nb = new_notebook()
    nb.metadata = {
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        },
        "language_info": {"name": "python", "version": "3.11.0"},
    }
    cells = [
        new_markdown_cell(
            "# Pulse ML Pipeline — Shared Benchmark Notebook\n\n"
            "This notebook calls the same functions as `scripts/run_pipeline.py`. "
            "It does not duplicate feature formulas, label rules, or split logic. "
            "Results describe a synthetic benchmark, not measured production accuracy."
        ),
        new_markdown_cell("## 1. Setup and shared modules"),
        new_code_cell(
            """\
import json
import runpy
import sys
from pathlib import Path

# Run from ml/, or open this notebook from the repository root.
ROOT = Path.cwd()
if not (ROOT / "scripts").is_dir():
    ROOT = ROOT / "ml"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scripts.common import CLASS_LABELS, FEATURE_ORDER
from scripts.export_bundle import export_bundle
from scripts.feature_parity import build_parity_report
from scripts.feature_engineer import compute_all_features
from scripts.generate_synthetic_data import generate_benchmark, write_benchmark
from scripts.label_data import apply_labels, load_events
from scripts.preprocess import (
    cast_types, handle_missing_values, load_raw_data, parse_timestamps,
    save_cleaned, sort_and_dedup, validate_columns,
)
from scripts.split_data import (
    MODEL_SPLITS, OOS, assign_splits, build_manifest, split_row_index, write_manifest,
)
from scripts.train_model import run_selection

plt.style.use("seaborn-v0_8-darkgrid")
print(f"Feature schema: {len(FEATURE_ORDER)} ordered features")
"""
        ),
        new_markdown_cell("## 2. Generate or load raw telemetry"),
        new_code_cell(
            """\
RAW = ROOT / "data/raw/container_metrics_raw.csv"
EVENTS = ROOT / "data/raw/events.csv"

# Set GENERATE = True to reproduce the deterministic benchmark.
GENERATE = False
if GENERATE or not RAW.exists():
    metrics, events = generate_benchmark()
    paths = write_benchmark(metrics, events, ROOT / "data/raw")
    df_raw = metrics
else:
    df_raw = pd.read_csv(RAW)
    if EVENTS.exists():
        events = load_events(EVENTS)

print(df_raw.shape)
df_raw.head()
"""
        ),
        new_markdown_cell("## 3. Explore one run"),
        new_code_cell(
            """\
sample_run = df_raw["run_id"].iloc[0]
sample = df_raw[df_raw["run_id"] == sample_run]
sample.plot(x="timestamp", y=["cpu_usage_pct", "memory_usage_mb"], figsize=(12, 4))
plt.show()
"""
        ),
        new_markdown_cell("## 4. Shared preprocessing and v2 features"),
        new_code_cell(
            """\
df_clean = load_raw_data(ROOT / "data/raw")
df_clean = cast_types(handle_missing_values(sort_and_dedup(
    parse_timestamps(validate_columns(df_clean))
)))
save_cleaned(df_clean, ROOT / "data/processed")

df_featured = compute_all_features(df_clean)
df_featured.to_csv(ROOT / "data/processed/metrics_featured.csv", index=False)
df_featured[list(FEATURE_ORDER)].describe().round(3)
"""
        ),
        new_markdown_cell("## 5. Shared scoped labels and censoring"),
        new_code_cell(
            """\
if not EVENTS.exists():
    raise FileNotFoundError("Run-scoped labeling requires data/raw/events.csv")
df_labeled = apply_labels(df_featured, load_events(EVENTS))
df_labeled.to_csv(ROOT / "data/labeled/metrics_labeled.csv", index=False)

distribution = df_labeled["system_state"].value_counts().sort_index()
pd.Series({CLASS_LABELS[int(k)]: v for k, v in distribution.items()}).plot.bar()
plt.show()
"""
        ),
        new_markdown_cell("## 6. Shared leakage-safe run split"),
        new_code_cell(
            """\
assignments = assign_splits(df_labeled, seed=42)
manifest = build_manifest(df_labeled, assignments, seed=42, fractions=(0.6, 0.2, 0.2))
write_manifest(manifest, ROOT / "data/labeled/split_manifest.json")

indices = split_row_index(df_labeled, assignments)
for split, rows in indices.items():
    print(f"{split:10s} rows={len(rows):7,d} runs={df_labeled.iloc[rows]['run_id'].nunique()}")
print(f"OOS reserved: {OOS}")
"""
        ),
        new_markdown_cell("## 7. Shared training, calibration, and selection"),
        new_code_cell(
            """\
selection = run_selection(
    ROOT / "data/labeled/metrics_labeled.csv",
    ROOT / "data/labeled/split_manifest.json",
    ROOT / "models",
    search_budget=30,
    cv_folds=5,
)
selection["test"]
"""
        ),
        new_markdown_cell("## 8. Shared release-gate evaluation"),
        new_code_cell(
            """\
# evaluate.py is the shared reporting entry point; run it without rebuilding
# the split or duplicating evaluation formulas in the notebook.
parity = build_parity_report(ROOT / "data/processed/metrics_featured.csv")
(ROOT / "reports").mkdir(parents=True, exist_ok=True)
(ROOT / "reports/feature_parity.json").write_text(json.dumps(parity, indent=2) + "\n")
assert parity["passed"], parity

saved_argv = sys.argv
try:
    sys.argv = [
        "evaluate.py",
        "--model", str(ROOT / "models/selected_model.joblib"),
        "--data", str(ROOT / "data/labeled/metrics_labeled.csv"),
        "--manifest", str(ROOT / "data/labeled/split_manifest.json"),
        "--events-file", str(EVENTS),
        "--parity-report", str(ROOT / "reports/feature_parity.json"),
        "--output", str(ROOT / "reports"),
    ]
    try:
        runpy.run_path(str(ROOT / "scripts/evaluate.py"), run_name="__main__")
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
finally:
    sys.argv = saved_argv

import json
metrics = json.loads((ROOT / "reports/evaluation_metrics.json").read_text())
print(f"All release gates passed: {metrics['all_gates_passed']}")
metrics["gates"]
"""
        ),
        new_markdown_cell("## 9. Gated export"),
        new_code_cell(
            """\
# This fails closed when any release gate fails. No raw estimator is copied.
runtime_model = export_bundle(
    ROOT / "models/selected_model.joblib",
    ROOT / "reports/evaluation_metrics.json",
    ROOT.parent / "backend/app/ml/models/devops_rf_model.pkl",
)
print(f"Exported validated runtime bundle: {runtime_model}")
"""
        ),
    ]
    nb.cells = cells
    return nb


def main() -> None:
    output_path = Path(__file__).resolve().parents[1] / "notebooks/feature_engineering.ipynb"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(build_notebook(), output_path)
    print(f"Generated shared-pipeline notebook: {output_path}")


if __name__ == "__main__":
    main()
