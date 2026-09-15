"""
Pulse ML Pipeline — Data Preprocessor (Step 2)

Cleans and validates raw telemetry CSVs produced by Phase 2.
Ensures data quality and consistency before feature engineering.

Processing pipeline (9 steps):
  1. Load all CSV files  — glob data/raw/container_metrics_raw*.csv
  2. Validate columns    — check all 13 required columns present
  3. Parse timestamps    — convert to datetime64[ns, UTC]
  4. Sort chronologically
  5. Remove duplicates   — dedup on (timestamp, pipeline_id, container_id)
  6. Handle missing vals — forward-fill per group, then zero-fill
  7. Type casting        — float for metrics, int for counters
  8. Data quality report — print statistics and outlier flags
  9. Save cleaned CSV    — data/processed/metrics_cleaned.csv

Usage:
    python scripts/preprocess.py
    python scripts/preprocess.py --input data/raw/ --output data/processed/
"""

import argparse
from pathlib import Path

import pandas as pd
import numpy as np

# ── Column definitions ─────────────────────────────────────────────────
EXPECTED_COLUMNS = [
    "timestamp", "pipeline_id", "container_id", "container_name",
    "cpu_usage_pct", "memory_usage_mb", "memory_limit_mb",
    "disk_read_bytes", "disk_write_bytes",
    "network_rx_bytes", "network_tx_bytes",
    "tcp_connections", "packet_drops",
]

# v2 optional columns — kept if present, silently ignored if absent
V2_OPTIONAL_COLUMNS = [
    "memory_usage_pct", "pids_current",
    "agent_version", "host_hostname", "collection_duration_ms",
]

# Columns that must be non-negative floats
FLOAT_COLUMNS = [
    "cpu_usage_pct", "memory_usage_mb", "memory_limit_mb",
    "memory_usage_pct",
]

# Columns that must be non-negative integers
INT_COLUMNS = [
    "disk_read_bytes", "disk_write_bytes",
    "network_rx_bytes", "network_tx_bytes",
    "tcp_connections", "packet_drops", "pids_current",
]

NUMERIC_COLUMNS = FLOAT_COLUMNS + INT_COLUMNS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Preprocess raw telemetry CSVs for ML training"
    )
    parser.add_argument(
        "--input", type=str, default="data/raw/",
        help="Input directory containing raw CSVs (default: data/raw/)"
    )
    parser.add_argument(
        "--output", type=str, default="data/processed/",
        help="Output directory for cleaned CSV (default: data/processed/)"
    )
    return parser.parse_args()


def load_raw_data(input_dir: Path) -> pd.DataFrame:
    """Step 1: Load and concatenate all raw CSV files from input directory.

    Globs for container_metrics_raw*.csv to support multiple capture runs.
    Raises FileNotFoundError if no CSVs are found.
    """
    csv_files = sorted(input_dir.glob("container_metrics_raw*.csv"))
    if not csv_files:
        raise FileNotFoundError(
            f"No raw CSV files found in {input_dir}. "
            f"Run generate_synthetic_data.py or capture_telemetry.py first."
        )
    print(f"  [1/9] Loading {len(csv_files)} CSV file(s)...")
    frames = [pd.read_csv(f) for f in csv_files]
    df = pd.concat(frames, ignore_index=True)
    print(f"        Loaded {len(df):,} rows from {len(csv_files)} file(s)")
    return df


def validate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Step 2: Validate required columns are present.

    Missing required columns raise a ValueError.
    Optional v2 columns are added with default 0.0 if absent.
    Unknown extra columns are dropped.
    """
    print(f"  [2/9] Validating columns...")
    missing = [c for c in EXPECTED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            f"Missing required columns: {missing}. "
            f"Check your CSV source."
        )

    # Add optional v2 columns if missing
    for col in V2_OPTIONAL_COLUMNS:
        if col not in df.columns:
            df[col] = 0.0

    # Keep only known columns
    keep_cols = EXPECTED_COLUMNS + [c for c in V2_OPTIONAL_COLUMNS if c in df.columns]
    df = df[keep_cols]
    print(f"        Columns validated: {len(df.columns)} columns kept")
    return df


def parse_timestamps(df: pd.DataFrame) -> pd.DataFrame:
    """Step 3: Parse timestamp strings to timezone-aware datetime.

    Converts to UTC, handling both ISO 8601 with/without timezone info.
    """
    print(f"  [3/9] Parsing timestamps...")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    print(f"        Timestamp range: {df['timestamp'].min()} → {df['timestamp'].max()}")
    return df


def sort_and_dedup(df: pd.DataFrame) -> pd.DataFrame:
    """Steps 4 & 5: Sort chronologically and remove exact duplicates.

    Deduplication key: (timestamp, pipeline_id, container_id) —
    handles the case where multiple capture sessions overlap in time.
    """
    print(f"  [4/9] Sorting chronologically...")
    df = df.sort_values("timestamp").reset_index(drop=True)

    print(f"  [5/9] Removing duplicates...")
    before = len(df)
    df = df.drop_duplicates(
        subset=["timestamp", "pipeline_id", "container_id"],
        keep="first",
    )
    after = len(df)
    removed = before - after
    if removed:
        print(f"        Removed {removed:,} duplicate rows")
    else:
        print(f"        No duplicates found")
    return df


def handle_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    """Step 6: Handle missing values with forward-fill per group, then zero-fill.

    Strategy:
      1. Forward-fill WITHIN each (pipeline_id, container_id) group.
         This preserves time-series continuity — a brief gap in collection
         uses the last known value rather than interpolating or dropping.
      2. Zero-fill any remaining NaN at the START of a group
         (when there's no previous value to forward-fill from).
      3. NEVER drop rows — every sample matters for rolling windows.
    """
    print(f"  [6/9] Handling missing values...")
    null_before = df[NUMERIC_COLUMNS].isnull().sum().sum()

    if null_before > 0:
        # Forward-fill within each container's time series
        numeric_cols = [c for c in NUMERIC_COLUMNS if c in df.columns]
        df[numeric_cols] = (
            df.groupby(["pipeline_id", "container_id"])[numeric_cols]
            .transform(lambda g: g.ffill())
        )
        # Zero-fill any remaining NaN (start of group with no prior value)
        df[numeric_cols] = df[numeric_cols].fillna(0.0)
        null_after = df[numeric_cols].isnull().sum().sum()
        print(f"        Filled {null_before:,} → {null_after} nulls")
    else:
        print(f"        No missing values found")
    return df


def cast_types(df: pd.DataFrame) -> pd.DataFrame:
    """Step 7: Cast columns to correct numeric types.

    Float columns: cpu_usage_pct, memory_usage_mb, memory_limit_mb, memory_usage_pct
    Int columns:   disk_*_bytes, network_*_bytes, tcp_connections, packet_drops, pids_current
    """
    print(f"  [7/9] Casting types...")
    for col in FLOAT_COLUMNS:
        if col in df.columns:
            df[col] = df[col].astype(float)

    for col in INT_COLUMNS:
        if col in df.columns:
            df[col] = df[col].fillna(0).astype(int)

    print(f"        Types cast successfully")
    return df


def print_quality_report(df: pd.DataFrame) -> None:
    """Step 8: Print a data quality report with statistics and outlier flags.

    Outliers are flagged using the IQR method but NOT removed.
    High-stress pre-crash samples ARE statistical outliers by design —
    removing them would destroy the training signal for IMPENDING_CRASH.
    """
    print(f"\n  [8/9] Data Quality Report")
    print(f"  {'─'*50}")
    print(f"  Total rows:       {len(df):,}")
    print(f"  Pipelines:        {df['pipeline_id'].nunique()}")
    print(f"  Containers:       {df['container_id'].nunique()}")
    print(f"  Time span:        {df['timestamp'].min()} → {df['timestamp'].max()}")
    print(f"  Null values:      {df.isnull().sum().sum()}")
    print()

    numeric_cols = [c for c in NUMERIC_COLUMNS if c in df.columns]
    print(f"  Feature Statistics:")
    print(df[numeric_cols].describe().round(2).to_string(
        max_cols=6,
        col_space=14,
    ))
    print()

    print(f"  Outlier Detection (IQR method — flagged only, not removed):")
    for col in ["cpu_usage_pct", "memory_usage_mb", "network_rx_bytes", "tcp_connections"]:
        if col not in df.columns:
            continue
        Q1 = df[col].quantile(0.25)
        Q3 = df[col].quantile(0.75)
        IQR = Q3 - Q1
        lower = Q1 - 1.5 * IQR
        upper = Q3 + 1.5 * IQR
        outlier_count = ((df[col] < lower) | (df[col] > upper)).sum()
        pct = 100 * outlier_count / len(df)
        if outlier_count > 0:
            print(f"    {col:25s}: {outlier_count:5,} outliers ({pct:.1f}%)")
    print(f"  {'─'*50}\n")


def save_cleaned(df: pd.DataFrame, output_dir: Path) -> Path:
    """Step 9: Save the cleaned DataFrame to metrics_cleaned.csv."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "metrics_cleaned.csv"
    df.to_csv(output_path, index=False)
    size_kb = output_path.stat().st_size / 1024
    print(f"  [9/9] Saved {len(df):,} rows to {output_path} ({size_kb:.1f} KB)")
    return output_path


def main():
    args = parse_args()
    input_dir  = Path(args.input)
    output_dir = Path(args.output)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse ML — Data Preprocessor")
    print(f"║  Input:  {input_dir}")
    print(f"║  Output: {output_dir}")
    print(f"╚══════════════════════════════════════════════════╝\n")

    df = load_raw_data(input_dir)
    df = validate_columns(df)
    df = parse_timestamps(df)
    df = sort_and_dedup(df)
    df = handle_missing_values(df)
    df = cast_types(df)
    print_quality_report(df)
    output_path = save_cleaned(df, output_dir)

    print(f"\n  ✅ Preprocessing complete → {output_path}")


if __name__ == "__main__":
    main()
