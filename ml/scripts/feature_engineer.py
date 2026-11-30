"""
Pulse ML Pipeline — Feature Engineering (Step 3, v2 — time-aware)

Transforms cleaned raw metrics into the 17 time-aware features defined by
``ml.contracts.FEATURE_ORDER`` using the SAME math module the live engine uses
(``app.ml.feature_math``). This guarantees a recorded run produces identical
feature vectors offline and live (verified by the replay parity test).

Key v2 rules (mirrors the live engine exactly):
  * Windows are computed from ELAPSED TIME, not row count.
  * Grouping uses full run provenance (pipeline_id, container_id, run_id,
    instance_id) so runs/restarts never share history.
  * History is segmented on telemetry gaps longer than TELEMETRY_GAP_RESET_SECONDS.
  * Cumulative counters become per-second rates with reset handling.
  * Unknown memory limits are exposed via ``memory_limit_known`` (no silent zero).

Usage:
    python scripts/feature_engineer.py
    python scripts/feature_engineer.py \
        --input data/processed/metrics_cleaned.csv \
        --output data/processed/metrics_featured.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from tqdm import tqdm

# Ensure the backend package root is importable (also used to reach contracts).
if __package__:
    from .common import TELEMETRY_GAP_RESET_SECONDS  # noqa: F401
else:  # Support direct execution from ml/scripts/.
    from common import TELEMETRY_GAP_RESET_SECONDS  # noqa: E402

# common.py inserts the backend root onto sys.path, so feature_math is reachable.
from app.ml import feature_math  # noqa: E402
from app.ml.feature_math import compute_features  # noqa: E402

# Raw metric columns assembled into the shared buffer layout.
RAW_METRIC_COLUMNS: tuple[str, ...] = tuple(feature_math.BUFFER_COLUMNS[1:])

FEATURE_COLUMNS: list[str] = list(feature_math.FEATURE_NAMES)

# v1 aliases kept for downstream consumers until Part 7/8 migrates them.
LEGACY_ALIAS_COLUMNS: list[str] = [
    "cpu_1m_avg",   # shared name (also a v2 feature)
    "cpu_5m_avg",   # shared name (also a v2 feature)
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
]

# Provenance columns used for grouping, most specific first.
_POSSIBLE_GROUP_COLUMNS: tuple[str, ...] = (
    "pipeline_id",
    "container_id",
    "run_id",
    "instance_id",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute 17 time-aware v2 features per container run"
    )
    parser.add_argument(
        "--input", type=str,
        default="data/processed/metrics_cleaned.csv",
        help="Path to cleaned CSV (default: data/processed/metrics_cleaned.csv)",
    )
    parser.add_argument(
        "--output", type=str,
        default="data/processed/metrics_featured.csv",
        help="Path for featured CSV (default: data/processed/metrics_featured.csv)",
    )
    return parser.parse_args()


def _group_columns(df: pd.DataFrame) -> list[str]:
    """Return the provenance columns available for scope isolation."""
    present = [c for c in _POSSIBLE_GROUP_COLUMNS if c in df.columns]
    return present or ["pipeline_id", "container_id"]


def _build_segment_array(segment: pd.DataFrame) -> np.ndarray:
    """Assemble a chronological (n x 11) block in the shared buffer layout."""
    epoch = segment["timestamp"].astype("int64").to_numpy(dtype=np.float64) / 1e9
    cols = [epoch]
    for name in RAW_METRIC_COLUMNS:
        if name in segment.columns:
            cols.append(pd.to_numeric(segment[name], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64))
        else:
            cols.append(np.zeros(len(segment), dtype=np.float64))
    return np.column_stack(cols)


def _features_for_segment(arr: np.ndarray) -> list[dict[str, float]]:
    """Compute the 17 v2 features for every row within one gap-bounded segment.

    Uses only the current and past rows and slices each window by elapsed time,
    exactly as the live ring buffer does. Rows without enough history produce an
    all-zero feature dict.
    """
    ts = arr[:, feature_math.IDX_TS]
    results: list[dict[str, float]] = []
    n = arr.shape[0]
    for i in range(n):
        current_ts = ts[i]
        # Only past + current rows, trimmed to the widest (5m) window.
        lo = np.searchsorted(ts, current_ts - feature_math.WINDOW_5M_SECONDS, side="left")
        block = arr[lo : i + 1]
        feats = compute_features(block, current_ts)
        if not feats:
            feats = {name: 0.0 for name in feature_math.FEATURE_NAMES}
        results.append(feats)
    return results


def compute_features_for_group(group: pd.DataFrame) -> pd.DataFrame:
    """Compute all v2 features for a single fully-scoped container group.

    The group is sorted chronologically and split into segments on telemetry
    gaps longer than the reset threshold, so no window crosses a gap boundary.
    """
    g = group.sort_values("timestamp").copy()
    g = g.reset_index(drop=True)
    n = len(g)

    # Empty result columns.
    for col in FEATURE_COLUMNS:
        g[col] = 0.0

    if n == 0:
        return g

    ts = g["timestamp"].astype("int64").to_numpy(dtype=np.float64) / 1e9
    gaps = np.diff(ts)
    segment_id = np.zeros(n, dtype=int)
    segment_id[1:] = np.cumsum(gaps > TELEMETRY_GAP_RESET_SECONDS)

    all_feats: list[dict[str, float] | None] = [None] * n
    for seg in np.unique(segment_id):
        mask = np.where(segment_id == seg)[0]
        arr = _build_segment_array(g.iloc[mask])
        seg_feats = _features_for_segment(arr)
        for local_i, global_i in enumerate(mask):
            all_feats[global_i] = seg_feats[local_i]

    for i, feats in enumerate(all_feats):
        if feats is None:
            continue
        for name, value in feats.items():
            g.at[i, name] = value

    # ── v1 aliases (backward compatibility) ─────────────────────────────
    # cpu_1m_avg and cpu_5m_avg are already populated (shared v2 names).
    mem_util = g["memory_utilization_pct"].to_numpy(dtype=np.float64)
    cpu_cur = g["cpu_current"].to_numpy(dtype=np.float64)
    g["mem_30s_delta"] = g["mem_30s_delta_mb"].to_numpy(dtype=np.float64)
    g["net_rx_1m_std"] = g["net_rx_rate_1m_std_bps"].to_numpy(dtype=np.float64)
    g["cpu_mem_ratio"] = np.where(
        mem_util > 0, cpu_cur / np.where(mem_util == 0, 1.0, mem_util), 0.0
    )

    return g


def compute_all_features(df: pd.DataFrame) -> pd.DataFrame:
    """Apply v2 feature computation to all scoped container groups."""
    group_cols = _group_columns(df)
    groups = df.groupby(group_cols, sort=False)
    n_groups = groups.ngroups
    print(f"  Computing v2 features for {n_groups} scoped group(s)...")

    result_frames = []
    with tqdm(total=n_groups, unit="group", ncols=70) as pbar:
        for _key, group in groups:
            result_frames.append(compute_features_for_group(group))
            pbar.update(1)

    combined = pd.concat(result_frames, ignore_index=True)
    return combined.sort_values("timestamp").reset_index(drop=True)


def validate_features(df: pd.DataFrame) -> None:
    """Validate that all 17 v2 feature columns are present and NaN/Inf-free."""
    print("\n  Feature Validation:")
    all_ok = True
    for col in FEATURE_COLUMNS:
        if col not in df.columns:
            print(f"    Missing: {col}")
            all_ok = False
            continue
        null_count = int(df[col].isnull().sum())
        inf_count = int(np.isinf(df[col]).sum())
        if null_count > 0 or inf_count > 0:
            print(f"    WARNING {col}: {null_count} NaN, {inf_count} Inf values")
            all_ok = False
        else:
            print(
                f"    OK {col}: "
                f"min={df[col].min():.4f}, max={df[col].max():.4f}, "
                f"mean={df[col].mean():.4f}"
            )

    if all_ok:
        print("\n  All 17 v2 features valid. Zero NaN/Inf values.")
    else:
        print("\n  Feature validation found issues.")


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)

    print("  Pulse ML - Feature Engineering (v2 time-aware)")
    print(f"  Input:  {input_path}")
    print(f"  Output: {output_path}\n")

    if not input_path.exists():
        raise FileNotFoundError(
            f"Cleaned CSV not found: {input_path}. Run preprocess.py first."
        )

    print("  Loading cleaned data...")
    df = pd.read_csv(input_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"  Loaded {len(df):,} rows\n")

    df = compute_all_features(df)
    validate_features(df)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    size_kb = output_path.stat().st_size / 1024
    print(f"\n  Saved {len(df):,} rows to {output_path} ({size_kb:.1f} KB)")
    print(f"  Feature columns: {len(FEATURE_COLUMNS)} v2 + {len(LEGACY_ALIAS_COLUMNS)} legacy aliases")


if __name__ == "__main__":
    main()
