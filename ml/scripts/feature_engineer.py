"""
Pulse ML Pipeline — Feature Engineering (Step 3)

Transforms cleaned raw metrics into 5 temporally-aware feature vectors
using Pandas rolling-window computations grouped per container.

CRITICAL DESIGN PRINCIPLE: PIPELINE ISOLATION
  All features are computed PER (pipeline_id, container_id) pair.
  Feature state from Pipeline A's web server NEVER contaminates
  Pipeline B's database container.
  Achieved by: groupby([pipeline_id, container_id]).transform(lambda g: ...)

The 5 features (must match Layer 2's feature_engine.py exactly):

  1. cpu_1m_avg     — rolling_mean(cpu_usage_pct, window=20)
  2. cpu_5m_avg     — rolling_mean(cpu_usage_pct, window=100)
  3. mem_30s_delta  — diff(memory_usage_mb, periods=10)
  4. net_rx_1m_std  — rolling_std(network_rx_bytes, window=20)
  5. cpu_mem_ratio  — cpu_usage_pct / (memory_usage_mb / memory_limit_mb * 100)

NaN handling:
  mem_30s_delta:  First 10 rows per group → NaN → fill with 0.0
  net_rx_1m_std:  First row per group → NaN → fill with 0.0
  cpu_mem_ratio:  memory_limit_mb == 0 → ZeroDivision → fill with 0.0

Usage:
    python scripts/feature_engineer.py
    python scripts/feature_engineer.py \\
        --input data/processed/metrics_cleaned.csv \\
        --output data/processed/metrics_featured.csv
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from tqdm import tqdm

# ── Window sizes (must match Layer 2's feature_engine.py constants) ────
WINDOW_1M  = 20    # 20 samples × 3 sec = 60 sec = 1 minute
WINDOW_5M  = 100   # 100 samples × 3 sec = 300 sec = 5 minutes
WINDOW_30S = 10    # 10 samples × 3 sec = 30 seconds

FEATURE_COLUMNS = [
    "cpu_1m_avg",
    "cpu_5m_avg",
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute 5 rolling-window features per container"
    )
    parser.add_argument(
        "--input", type=str,
        default="data/processed/metrics_cleaned.csv",
        help="Path to cleaned CSV (default: data/processed/metrics_cleaned.csv)"
    )
    parser.add_argument(
        "--output", type=str,
        default="data/processed/metrics_featured.csv",
        help="Path for featured CSV (default: data/processed/metrics_featured.csv)"
    )
    return parser.parse_args()


def compute_features_for_group(group: pd.DataFrame) -> pd.DataFrame:
    """Compute all 5 features for a single (pipeline_id, container_id) group.

    Called via groupby().apply() — each call receives one container's
    full time series, already sorted chronologically by the preprocessor.

    Args:
        group: DataFrame slice for one (pipeline_id, container_id) pair,
               sorted by timestamp ascending.

    Returns:
        Same DataFrame with 5 new feature columns appended.
    """
    g = group.copy()

    # ── Feature 1: cpu_1m_avg ──────────────────────────────────────
    # Rolling mean of CPU usage over the last 1 minute (20 samples).
    # min_periods=1: use available data at the start of the time series
    # rather than producing NaN for the first 19 samples.
    g["cpu_1m_avg"] = (
        g["cpu_usage_pct"]
        .rolling(window=WINDOW_1M, min_periods=1)
        .mean()
    )

    # ── Feature 2: cpu_5m_avg ──────────────────────────────────────
    # Rolling mean over 5 minutes. Responds much more slowly than
    # cpu_1m_avg. The GAP between cpu_1m_avg and cpu_5m_avg signals
    # whether load is accelerating or plateauing.
    g["cpu_5m_avg"] = (
        g["cpu_usage_pct"]
        .rolling(window=WINDOW_5M, min_periods=1)
        .mean()
    )

    # ── Feature 3: mem_30s_delta ───────────────────────────────────
    # Memory change over 30 seconds. Monotonically positive =
    # memory leak signature. First 10 rows will be NaN → fill with 0.
    g["mem_30s_delta"] = g["memory_usage_mb"].diff(periods=WINDOW_30S)
    g["mem_30s_delta"] = g["mem_30s_delta"].fillna(0.0)

    # ── Feature 4: net_rx_1m_std ───────────────────────────────────
    # Standard deviation of network RX bytes over 1 minute.
    # High std = volatile traffic bursts (DDoS signature, spike detection).
    # First row will be NaN (can't compute std of 1 value) → fill with 0.
    g["net_rx_1m_std"] = (
        g["network_rx_bytes"]
        .rolling(window=WINDOW_1M, min_periods=1)
        .std()
    )
    g["net_rx_1m_std"] = g["net_rx_1m_std"].fillna(0.0)

    # ── Feature 5: cpu_mem_ratio ───────────────────────────────────
    # Instantaneous CPU% / memory%. Guard against division by zero
    # when memory_limit_mb is 0 (unconstrained containers).
    memory_pct = np.where(
        g["memory_limit_mb"] > 0,
        g["memory_usage_mb"] / g["memory_limit_mb"] * 100.0,
        0.0,
    )
    g["cpu_mem_ratio"] = np.where(
        memory_pct > 0,
        g["cpu_usage_pct"] / memory_pct,
        0.0,
    )

    return g


def compute_all_features(df: pd.DataFrame) -> pd.DataFrame:
    """Apply feature computation to all containers with progress reporting.

    Groups by (pipeline_id, container_id) to guarantee isolation between
    containers. Then applies compute_features_for_group() to each group.

    Args:
        df: Cleaned DataFrame from preprocess.py, sorted by timestamp.

    Returns:
        DataFrame with 5 additional feature columns.
    """
    groups = df.groupby(["pipeline_id", "container_id"])
    n_groups = groups.ngroups
    print(f"  Computing features for {n_groups} container(s)...")

    result_frames = []
    with tqdm(total=n_groups, unit="container", ncols=70) as pbar:
        for (pipeline_id, container_id), group in groups:
            featured_group = compute_features_for_group(group)
            result_frames.append(featured_group)
            pbar.set_postfix_str(f"{pipeline_id[:12]}/{container_id[:8]}")
            pbar.update(1)

    return pd.concat(result_frames, ignore_index=True).sort_values("timestamp")


def validate_features(df: pd.DataFrame) -> None:
    """Validate that all 5 feature columns are present and have no NaN."""
    print(f"\n  Feature Validation:")
    all_ok = True
    for col in FEATURE_COLUMNS:
        if col not in df.columns:
            print(f"    ❌ Missing: {col}")
            all_ok = False
            continue
        null_count = df[col].isnull().sum()
        inf_count  = np.isinf(df[col]).sum()
        if null_count > 0 or inf_count > 0:
            print(f"    ⚠️  {col}: {null_count} NaN, {inf_count} Inf values")
            all_ok = False
        else:
            print(f"    ✅ {col}: OK (min={df[col].min():.4f}, max={df[col].max():.4f}, mean={df[col].mean():.4f})")

    if all_ok:
        print(f"\n  All 5 features valid. Zero NaN/Inf values.")
    else:
        print(f"\n  ⚠️  Feature validation found issues.")


def main():
    args = parse_args()
    input_path  = Path(args.input)
    output_path = Path(args.output)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse ML — Feature Engineering")
    print(f"║  Input:  {input_path}")
    print(f"║  Output: {output_path}")
    print(f"╚══════════════════════════════════════════════════╝\n")

    if not input_path.exists():
        raise FileNotFoundError(
            f"Cleaned CSV not found: {input_path}. "
            f"Run preprocess.py first."
        )

    # Load
    print(f"  Loading cleaned data...")
    df = pd.read_csv(input_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"  Loaded {len(df):,} rows, {df['container_id'].nunique()} container(s)\n")

    # Compute features
    df = compute_all_features(df)

    # Validate
    validate_features(df)

    # Save
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    size_kb = output_path.stat().st_size / 1024
    print(f"\n  ✅ Saved {len(df):,} rows to {output_path} ({size_kb:.1f} KB)")
    print(f"     Original columns: {len(df.columns) - len(FEATURE_COLUMNS)}")
    print(f"     Feature columns:  {len(FEATURE_COLUMNS)}")
    print(f"     Total columns:    {len(df.columns)}")


if __name__ == "__main__":
    main()
