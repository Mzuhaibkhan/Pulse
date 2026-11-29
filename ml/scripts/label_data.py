"""Apply honest, run-scoped predictive labels to featured telemetry.

Synthetic release labels use generator-provided crash events. Threshold and gap
heuristics are not used to invent crash outcomes. Legacy timestamp files remain
supported only for old, single-group datasets that have no run provenance.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

import pandas as pd

if __package__:
    from .common import (
        CLASS_LABELS,
        CRASH_EVENT_TYPE,
        EVENT_FIELDS,
        PREDICTION_HORIZON_SECONDS,
        TELEMETRY_GAP_RESET_SECONDS,
        WARMUP_MIN_HISTORY_SECONDS,
    )
else:  # Support direct execution from ml/scripts/.
    from common import (  # noqa: E402
        CLASS_LABELS,
        CRASH_EVENT_TYPE,
        EVENT_FIELDS,
        PREDICTION_HORIZON_SECONDS,
        TELEMETRY_GAP_RESET_SECONDS,
        WARMUP_MIN_HISTORY_SECONDS,
    )


PREDICTION_WINDOW = timedelta(seconds=PREDICTION_HORIZON_SECONDS)
PREDICTION_WINDOW_MINUTES = int(PREDICTION_HORIZON_SECONDS // 60)
TRANSIENT_CPU_THRESHOLD = 90.0
LABEL_NAMES = dict(CLASS_LABELS)

SCOPED_EVENT_KEYS = ("run_id", "pipeline_id", "container_id", "instance_id")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply run-scoped 3-state predictive labels to featured telemetry"
    )
    parser.add_argument(
        "--input",
        type=str,
        default="data/processed/metrics_featured.csv",
        help="Path to featured CSV (default: data/processed/metrics_featured.csv)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="data/labeled/metrics_labeled.csv",
        help="Path for labeled CSV output (default: data/labeled/metrics_labeled.csv)",
    )
    parser.add_argument(
        "--events-file",
        type=str,
        default="data/raw/events.csv",
        help="Path to container-scoped events CSV (default: data/raw/events.csv)",
    )
    parser.add_argument(
        "--crash-file",
        type=str,
        default="data/raw/crash_timestamps.txt",
        help="Legacy crash timestamp file for old single-group datasets",
    )
    return parser.parse_args(argv)


def load_events(path: Path) -> pd.DataFrame:
    """Load and validate the container-scoped event contract."""
    empty = pd.DataFrame(columns=EVENT_FIELDS)
    if not path.exists():
        return empty

    events = pd.read_csv(path, dtype=str)
    missing = [column for column in EVENT_FIELDS if column not in events.columns]
    if missing:
        raise ValueError(f"Event file {path} is missing required columns: {missing}")

    events = events.loc[:, EVENT_FIELDS]
    if events[list(EVENT_FIELDS)].isna().any().any():
        raise ValueError(f"Event file {path} contains missing required event values")

    events["event_time"] = pd.to_datetime(events["event_time"], utc=True, errors="raise")
    print(f"  [Events] Loaded {len(events):,} event(s) from {path}")
    return events


def load_crash_timestamps(path: Path) -> list[pd.Timestamp]:
    """Read legacy crash timestamps without inventing additional crash events."""
    timestamps: list[pd.Timestamp] = []
    if not path.exists():
        print(f"  [Legacy] No crash timestamp file found at {path}")
        return timestamps

    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            value = line.strip()
            if not value:
                continue
            try:
                timestamp = pd.Timestamp(value)
                if timestamp.tzinfo is None:
                    timestamp = timestamp.tz_localize("UTC")
                else:
                    timestamp = timestamp.tz_convert("UTC")
                timestamps.append(timestamp)
            except (TypeError, ValueError):
                print(f"  [WARN] Cannot parse timestamp on line {line_number}: {value!r}")

    print(f"  [Legacy] Loaded {len(timestamps):,} crash timestamp(s) from {path}")
    return timestamps


def _group_columns(df: pd.DataFrame) -> list[str]:
    columns = ["pipeline_id", "container_id"]
    for column in ("run_id", "instance_id"):
        if column in df.columns:
            columns.append(column)
    return columns


def _prepare_scoped_events(df: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    missing_df_columns = [
        column for column in SCOPED_EVENT_KEYS if column not in df.columns
    ]
    if missing_df_columns:
        raise ValueError(
            f"Scoped event labeling requires provenance columns: {missing_df_columns}"
        )

    missing_event_columns = [column for column in EVENT_FIELDS if column not in events.columns]
    if missing_event_columns:
        raise ValueError(f"Scoped events are missing required columns: {missing_event_columns}")

    crash_events = events.loc[
        events["event_type"] == CRASH_EVENT_TYPE, list(EVENT_FIELDS)
    ].copy()
    if crash_events.empty:
        return crash_events
    if crash_events[list(EVENT_FIELDS)].isna().any().any():
        raise ValueError("Scoped crash events contain missing required values")

    crash_events["event_time"] = pd.to_datetime(
        crash_events["event_time"], utc=True, errors="raise"
    )
    known_keys = set(df.loc[:, SCOPED_EVENT_KEYS].itertuples(index=False, name=None))
    event_keys = set(crash_events.loc[:, SCOPED_EVENT_KEYS].itertuples(index=False, name=None))
    unknown = event_keys - known_keys
    if unknown:
        raise ValueError(
            f"{len(unknown)} crash event(s) do not match any run/pipeline/container/instance"
        )

    return crash_events.drop_duplicates([*SCOPED_EVENT_KEYS, "event_time"])


def _segment_starts(group: pd.DataFrame) -> pd.Series:
    """Return the first timestamp of each gap-delimited history segment."""
    gaps = group["timestamp"].diff().dt.total_seconds() > TELEMETRY_GAP_RESET_SECONDS
    starts = group["timestamp"].where(gaps)
    return starts.ffill().fillna(group["timestamp"].iloc[0])


def apply_labels(
    df: pd.DataFrame,
    crash_timestamps: pd.DataFrame | list[pd.Timestamp],
) -> pd.DataFrame:
    """Apply crash/transient labels, warm-up filtering, and right-censoring.

    A DataFrame of events enables fully scoped synthetic labeling. A timestamp
    list is accepted only for backward compatibility and must describe a single
    pipeline/container/run/instance group; global timestamps are never applied
    across multiple groups.
    """
    labeled = df.copy().reset_index(drop=True)
    labeled["timestamp"] = pd.to_datetime(labeled["timestamp"], utc=True, errors="raise")
    if "cpu_usage_pct" not in labeled.columns:
        raise ValueError("Labeling requires cpu_usage_pct")

    group_columns = _group_columns(labeled)
    scoped = isinstance(crash_timestamps, pd.DataFrame)
    event_map: dict[tuple[object, ...], list[pd.Timestamp]] = {}

    if scoped:
        crash_events = _prepare_scoped_events(labeled, crash_timestamps)
        for event in crash_events.itertuples(index=False):
            key = tuple(getattr(event, column) for column in SCOPED_EVENT_KEYS)
            event_map.setdefault(key, []).append(event.event_time)
    else:
        if crash_timestamps and labeled.groupby(group_columns, dropna=False).ngroups != 1:
            raise ValueError(
                "Legacy crash timestamps cannot be safely applied to multiple groups; "
                "provide events.csv with run/pipeline/container/instance scope"
            )

    eligible = pd.Series(False, index=labeled.index)
    states = pd.Series(0, index=labeled.index, dtype=int)

    for _, group in labeled.groupby(group_columns, dropna=False, sort=False):
        group = group.sort_values("timestamp")
        timestamps = group["timestamp"]
        history_seconds = (timestamps - _segment_starts(group)).dt.total_seconds()
        group_eligible = history_seconds >= WARMUP_MIN_HISTORY_SECONDS

        if scoped:
            group_key = tuple(group[column].iloc[0] for column in SCOPED_EVENT_KEYS)
            group_crashes = event_map.get(group_key, [])
        else:
            group_crashes = list(crash_timestamps)

        if group_crashes:
            first_crash = min(group_crashes)
            group_eligible &= timestamps < first_crash
            for crash_time in group_crashes:
                crash_mask = (timestamps >= crash_time - PREDICTION_WINDOW) & (
                    timestamps < crash_time
                )
                states.loc[group.index[crash_mask]] = 2
        else:
            censor_cutoff = timestamps.max() - PREDICTION_WINDOW
            group_eligible &= timestamps < censor_cutoff

        eligible.loc[group.index] = group_eligible

    transient_mask = (
        eligible
        & (states != 2)
        & (labeled["cpu_usage_pct"] > TRANSIENT_CPU_THRESHOLD)
    )
    states.loc[transient_mask] = 1
    labeled["system_state"] = states

    return (
        labeled.loc[eligible]
        .sort_values([*group_columns, "timestamp"])
        .reset_index(drop=True)
    )


def print_label_report(df: pd.DataFrame) -> None:
    """Print class distribution with ASCII bar chart."""
    total = len(df)
    distribution = df["system_state"].value_counts().sort_index()

    print(f"\n  Label Distribution (total: {total:,} samples)")
    print(f"  {'-' * 55}")

    for state in (0, 1, 2):
        count = int(distribution.get(state, 0))
        percentage = 100 * count / total if total else 0.0
        bar = "#" * int(30 * percentage / 100)
        name = LABEL_NAMES[state]
        print(f"  State {state} ({name:17s}): {count:6,} ({percentage:5.1f}%)  {bar}")

    missing = [LABEL_NAMES[state] for state in (0, 1, 2) if distribution.get(state, 0) == 0]
    if missing:
        print(f"\n  WARNING: Missing classes: {missing}")
    else:
        print("\n  All 3 classes have samples.")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    input_path = Path(args.input)
    output_path = Path(args.output)
    events_path = Path(args.events_file)
    legacy_path = Path(args.crash_file)

    print("Pulse ML - Predictive Labeling")
    print(f"  Input:  {input_path}")
    print(f"  Output: {output_path}")
    print(f"  Events: {events_path}\n")

    if not input_path.exists():
        raise FileNotFoundError(
            f"Featured CSV not found: {input_path}. Run feature_engineer.py first."
        )

    df = pd.read_csv(input_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    print(f"  Loaded {len(df):,} rows, {df['container_id'].nunique()} container(s)\n")

    if events_path.exists():
        events = load_events(events_path)
        labeled = apply_labels(df, events)
    else:
        if any(column in df.columns for column in ("run_id", "instance_id")):
            raise FileNotFoundError(
                f"Run-scoped data requires {events_path}; legacy timestamps are unsafe "
                "because they do not identify a run/container/instance"
            )
        labeled = apply_labels(df, load_crash_timestamps(legacy_path))

    print_label_report(labeled)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    labeled.to_csv(output_path, index=False)
    size_kb = output_path.stat().st_size / 1024
    print(f"\n  Saved {len(labeled):,} labeled rows -> {output_path} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
