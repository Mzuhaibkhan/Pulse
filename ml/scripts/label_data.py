"""
Pulse ML Pipeline — Predictive Labeling (Step 4)

Applies 3-state classification labels to the feature-engineered dataset.

Labeling strategy:
  State 0 — HEALTHY:          Default for all samples not labeled 1 or 2
  State 1 — TRANSIENT_SPIKE:  cpu_usage_pct > 90% AND not in a crash danger zone
  State 2 — IMPENDING_CRASH:  Any sample within 3 minutes BEFORE a crash event

Key insight: We label the 3 minutes BEFORE a crash as state 2, not the crash
itself. This teaches the model to recognize PRECURSORS to failure, enabling
proactive remediation before the container actually dies.

Crash detection sources (hybrid):
  1. Manual file  — data/raw/crash_timestamps.txt (highest priority, ground truth)
  2. Auto: CPU+Mem — cpu >= 98% AND memory >= 95% sustained for 5+ samples
  3. Auto: Gap    — time gap > 30s between consecutive samples (agent died)

Usage:
    python scripts/label_data.py
    python scripts/label_data.py \\
        --input  data/processed/metrics_featured.csv \\
        --output data/labeled/metrics_labeled.csv \\
        --crash-file data/raw/crash_timestamps.txt
"""

import argparse
from datetime import timedelta
from pathlib import Path
from typing import List

import pandas as pd

# ── Labeling constants ─────────────────────────────────────────────────
PREDICTION_WINDOW_MINUTES = 3          # Mark 3 min before crash as IMPENDING
TRANSIENT_CPU_THRESHOLD   = 90.0       # CPU% above this → TRANSIENT_SPIKE
AUTO_CRASH_CPU_THRESHOLD  = 98.0       # CPU% threshold for auto-detection
AUTO_CRASH_MEM_THRESHOLD  = 95.0       # Mem% threshold for auto-detection
AUTO_CRASH_MIN_SAMPLES    = 5          # Min sustained samples to call it a crash
TELEMETRY_GAP_SECONDS     = 30         # Gap > 30s signals agent death / crash

LABEL_NAMES = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply 3-state predictive labels to feature-engineered telemetry"
    )
    parser.add_argument(
        "--input", type=str,
        default="data/processed/metrics_featured.csv",
        help="Path to featured CSV (default: data/processed/metrics_featured.csv)"
    )
    parser.add_argument(
        "--output", type=str,
        default="data/labeled/metrics_labeled.csv",
        help="Path for labeled CSV output (default: data/labeled/metrics_labeled.csv)"
    )
    parser.add_argument(
        "--crash-file", type=str,
        default="data/raw/crash_timestamps.txt",
        help="Path to crash timestamps file (default: data/raw/crash_timestamps.txt)"
    )
    return parser.parse_args()


def load_crash_timestamps(path: Path) -> List[pd.Timestamp]:
    """Read manually recorded crash timestamps from a text file.

    Each line must be an ISO 8601 UTC timestamp, e.g.:
        2026-08-15T01:15:03Z

    Lines that are blank or cannot be parsed are skipped with a warning.

    Args:
        path: Path to crash_timestamps.txt

    Returns:
        List of timezone-aware pd.Timestamp objects in UTC.
    """
    timestamps = []
    if not path.exists():
        print(f"  [INFO] No crash timestamp file found at {path}. "
              f"Using auto-detection only.")
        return timestamps

    with open(path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                ts = pd.Timestamp(line).tz_localize("UTC") if pd.Timestamp(line).tzinfo is None \
                     else pd.Timestamp(line).tz_convert("UTC")
                timestamps.append(ts)
            except Exception:
                print(f"  [WARN] Cannot parse timestamp on line {lineno}: {line!r}")

    print(f"  [Manual] Loaded {len(timestamps)} crash timestamp(s) from {path}")
    return timestamps


def auto_detect_crashes(df: pd.DataFrame) -> List[pd.Timestamp]:
    """Auto-detect crash events using two heuristics.

    Method 1 — CPU + Memory threshold:
        When cpu_usage_pct >= 98% AND memory_usage_pct >= 95% for at least
        AUTO_CRASH_MIN_SAMPLES consecutive samples within any single container,
        the END of that run is flagged as a crash event.

    Method 2 — Telemetry gap:
        A gap > 30 seconds between consecutive samples for the same container
        suggests the agent was killed (OOM). The timestamp just before the
        gap is flagged as a crash event.

    Args:
        df: Feature-engineered DataFrame with timestamp, pipeline_id,
            container_id, cpu_usage_pct, memory_usage_pct columns.

    Returns:
        List of timezone-aware pd.Timestamp crash events.
    """
    crash_times = []

    for (pipeline_id, container_id), group in df.groupby(["pipeline_id", "container_id"]):
        group = group.sort_values("timestamp").reset_index(drop=True)

        # ── Method 1: CPU + Memory sustained threshold ──────────────
        # Compute memory_usage_pct if not already present
        if "memory_usage_pct" in group.columns:
            mem_pct = group["memory_usage_pct"]
        elif "memory_limit_mb" in group.columns and group["memory_limit_mb"].max() > 0:
            mem_pct = group["memory_usage_mb"] / group["memory_limit_mb"] * 100
        else:
            mem_pct = pd.Series(0.0, index=group.index)

        critical = (
            (group["cpu_usage_pct"] >= AUTO_CRASH_CPU_THRESHOLD) &
            (mem_pct >= AUTO_CRASH_MEM_THRESHOLD)
        )

        # Find runs of consecutive critical samples
        run_length = 0
        for i, is_critical in enumerate(critical):
            if is_critical:
                run_length += 1
                if run_length == AUTO_CRASH_MIN_SAMPLES:
                    # The end of this sustained run is the crash event
                    crash_ts = group["timestamp"].iloc[i]
                    crash_times.append(crash_ts)
                    print(f"    [Auto-CPU/Mem] Crash detected for "
                          f"{container_id[:12]} at {crash_ts}")
            else:
                run_length = 0

        # ── Method 2: Telemetry gap detection ───────────────────────
        if len(group) < 2:
            continue

        time_diffs = group["timestamp"].diff().dt.total_seconds().fillna(0)
        gaps = time_diffs[time_diffs > TELEMETRY_GAP_SECONDS]

        for gap_idx in gaps.index:
            # The crash happened just before the gap
            crash_ts = group["timestamp"].iloc[gap_idx - 1]
            crash_times.append(crash_ts)
            gap_secs = time_diffs.iloc[gap_idx]
            print(f"    [Auto-Gap]     Gap of {gap_secs:.0f}s detected for "
                  f"{container_id[:12]} at {crash_ts}")

    return crash_times


def deduplicate_crashes(timestamps: List[pd.Timestamp]) -> List[pd.Timestamp]:
    """Remove crash timestamps that are within 60 seconds of each other.

    When both manual and auto-detected methods find the same crash,
    we keep only the earliest one to avoid double-labeling.

    Args:
        timestamps: Raw list of crash timestamps (may have duplicates).

    Returns:
        Deduplicated, sorted list of crash timestamps.
    """
    if not timestamps:
        return []

    sorted_ts = sorted(timestamps)
    deduped = [sorted_ts[0]]

    for ts in sorted_ts[1:]:
        if (ts - deduped[-1]).total_seconds() > 60:
            deduped.append(ts)

    removed = len(sorted_ts) - len(deduped)
    if removed:
        print(f"  [Dedup] Removed {removed} duplicate crash event(s) within 60s window")

    return deduped


def apply_labels(
    df: pd.DataFrame,
    crash_timestamps: List[pd.Timestamp],
) -> pd.DataFrame:
    """Apply the 3-state labels to the full DataFrame.

    Algorithm:
      1. Initialize all rows as HEALTHY (0)
      2. For each crash timestamp:
         Mark [crash_time - 3 min, crash_time) as IMPENDING_CRASH (2)
      3. For remaining rows where system_state != 2:
         If cpu_usage_pct > 90% → TRANSIENT_SPIKE (1)

    Args:
        df: Feature-engineered DataFrame sorted by timestamp.
        crash_timestamps: Deduplicated list of crash event times.

    Returns:
        DataFrame with new integer column 'system_state'.
    """
    df = df.copy()
    df["system_state"] = 0  # Default: HEALTHY

    # ── Step 2: Mark IMPENDING_CRASH windows ──
    prediction_window = timedelta(minutes=PREDICTION_WINDOW_MINUTES)
    for crash_ts in crash_timestamps:
        window_start = crash_ts - prediction_window
        mask = (df["timestamp"] >= window_start) & (df["timestamp"] < crash_ts)
        labeled_count = mask.sum()
        df.loc[mask, "system_state"] = 2
        print(f"    Crash at {crash_ts} → labeled {labeled_count} samples "
              f"in [{window_start} → {crash_ts})")

    # ── Step 3: Mark TRANSIENT_SPIKE (only where not already IMPENDING_CRASH) ──
    spike_mask = (
        (df["cpu_usage_pct"] > TRANSIENT_CPU_THRESHOLD) &
        (df["system_state"] != 2)
    )
    df.loc[spike_mask, "system_state"] = 1

    return df


def print_label_report(df: pd.DataFrame) -> None:
    """Print class distribution with ASCII bar chart."""
    total = len(df)
    dist = df["system_state"].value_counts().sort_index()

    print(f"\n  Label Distribution (total: {total:,} samples)")
    print(f"  {'─'*55}")

    bar_width = 30
    for state in [0, 1, 2]:
        count = dist.get(state, 0)
        pct   = 100 * count / total if total > 0 else 0
        bar   = "█" * int(bar_width * pct / 100)
        name  = LABEL_NAMES[state]
        print(f"  State {state} ({name:17s}): {count:6,} ({pct:5.1f}%)  {bar}")

    # Validate all 3 classes are represented
    missing = [LABEL_NAMES[s] for s in [0, 1, 2] if dist.get(s, 0) == 0]
    if missing:
        print(f"\n  ⚠️  WARNING: Missing classes: {missing}")
        print(f"     The model cannot learn these classes.")
        print(f"     Generate more data or adjust thresholds.")
    else:
        print(f"\n  ✅ All 3 classes have samples — dataset is ready for training.")


def main():
    args = parse_args()
    input_path  = Path(args.input)
    output_path = Path(args.output)
    crash_path  = Path(args.crash_file)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse ML — Predictive Labeling")
    print(f"║  Input:      {input_path}")
    print(f"║  Output:     {output_path}")
    print(f"║  Crash file: {crash_path}")
    print(f"╚══════════════════════════════════════════════════╝\n")

    if not input_path.exists():
        raise FileNotFoundError(
            f"Featured CSV not found: {input_path}. "
            f"Run feature_engineer.py first."
        )

    # Load featured data
    print(f"  Loading featured data...")
    df = pd.read_csv(input_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"  Loaded {len(df):,} rows, {df['container_id'].nunique()} container(s)\n")

    # Collect crash timestamps
    print(f"  Collecting crash timestamps...")
    manual_crashes = load_crash_timestamps(crash_path)
    print(f"\n  Auto-detecting crashes from telemetry patterns...")
    auto_crashes = auto_detect_crashes(df)
    print(f"  [Auto] Detected {len(auto_crashes)} crash event(s)")

    all_crashes = deduplicate_crashes(manual_crashes + auto_crashes)
    print(f"\n  Total crash events after dedup: {len(all_crashes)}")

    # Apply labels
    print(f"\n  Applying labels (prediction window: {PREDICTION_WINDOW_MINUTES} min)...")
    df = apply_labels(df, all_crashes)

    # Report
    print_label_report(df)

    # Save
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    size_kb = output_path.stat().st_size / 1024
    print(f"\n  ✅ Saved {len(df):,} labeled rows → {output_path} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
