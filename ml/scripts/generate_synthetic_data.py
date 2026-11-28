"""Generate deterministic, run-isolated synthetic container telemetry.

The benchmark contains ten scenario families, independent runs, cumulative
counters, realistic data-quality artifacts, and container-scoped crash events.
It is synthetic-only data and must not be presented as production accuracy
evidence.

Outputs:
    container_metrics_raw.csv
    events.csv
    crash_timestamps.txt  (legacy compatibility only)

Usage:
    python scripts/generate_synthetic_data.py --output data/raw/
    python scripts/generate_synthetic_data.py --runs-per-scenario 2 \\
        --oos-runs-per-scenario 1 --output data/raw/
"""

from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from .common import (
        CRASH_EVENT_TYPE,
        EVENT_FIELDS,
        RUN_PROVENANCE_FIELDS,
    )
else:  # Support direct execution from ml/scripts/.
    from common import (  # noqa: E402
        CRASH_EVENT_TYPE,
        EVENT_FIELDS,
        RUN_PROVENANCE_FIELDS,
    )


SCENARIO_FAMILIES = (
    "steady_healthy",
    "periodic_load",
    "transient_cpu_spike",
    "transient_network_burst",
    "sustained_cpu_no_crash",
    "low_cpu_memory_leak_crash",
    "cpu_plus_memory_crash",
    "cpu_saturation_crash",
    "near_limit_plateau_no_crash",
    "noisy_gapped_counter_reset_mixed",
)
CRASH_SCENARIOS = frozenset(
    {
        "low_cpu_memory_leak_crash",
        "cpu_plus_memory_crash",
        "cpu_saturation_crash",
    }
)

DEFAULT_RUNS_PER_SCENARIO = 60
DEFAULT_OOS_RUNS_PER_SCENARIO = 12
DEFAULT_SEED = 42
DEFAULT_START_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)
RUN_SLOT_SECONDS = 3600

PIPELINE_IDS = (
    "prod-payments",
    "prod-checkout",
    "staging-search",
    "dev-local",
)

METRIC_COLUMNS = (
    "timestamp",
    *RUN_PROVENANCE_FIELDS,
    "container_name",
    "cpu_usage_pct",
    "memory_usage_mb",
    "memory_limit_mb",
    "memory_usage_pct",
    "disk_read_bytes",
    "disk_write_bytes",
    "network_rx_bytes",
    "network_tx_bytes",
    "tcp_connections",
    "packet_drops",
    "pids_current",
)


def _utc_start(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _run_rng(master_seed: int, scenario_id: str, variant: str, run_index: int) -> np.random.Generator:
    """Derive an independent RNG without relying on Python hash randomization."""
    seed_sequence = np.random.SeedSequence(
        [
            master_seed,
            SCENARIO_FAMILIES.index(scenario_id),
            1 if variant == "oos" else 0,
            run_index,
        ]
    )
    return np.random.default_rng(seed_sequence)


def _episode_mask(
    elapsed: np.ndarray,
    rng: np.random.Generator,
    *,
    min_episodes: int,
    max_episodes: int,
    min_duration: int,
    max_duration: int,
) -> np.ndarray:
    """Return a boolean mask covering short, non-crashing episodes."""
    mask = np.zeros(len(elapsed), dtype=bool)
    if len(elapsed) < 3:
        return mask

    episode_count = int(rng.integers(min_episodes, max_episodes + 1))
    total_duration = float(elapsed[-1])
    for _ in range(episode_count):
        duration = float(rng.integers(min_duration, max_duration + 1))
        latest_start = max(0.0, total_duration - duration)
        start = float(rng.uniform(total_duration * 0.1, latest_start))
        mask |= (elapsed >= start) & (elapsed < start + duration)
    return mask


def _reset_indices(rng: np.random.Generator, row_count: int, count: int) -> np.ndarray:
    if row_count < 8:
        return np.array([], dtype=int)
    lower = max(1, row_count // 4)
    upper = max(lower + 1, (3 * row_count) // 4)
    count = min(count, upper - lower)
    if count <= 0:
        return np.array([], dtype=int)
    return np.sort(rng.choice(np.arange(lower, upper), size=count, replace=False))


def _cumulative_counter(
    increments: np.ndarray,
    initial_value: int,
    reset_indices: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """Accumulate non-negative deltas and apply explicit counter resets."""
    values = initial_value + np.cumsum(increments, dtype=np.int64)
    for index in reset_indices:
        previous = int(values[index - 1])
        reset_value = int(rng.integers(0, max(1, previous // 10 + 1)))
        values[index:] = reset_value + np.cumsum(increments[index:], dtype=np.int64)
    return values


def _scenario_signals(
    scenario_id: str,
    elapsed: np.ndarray,
    rng: np.random.Generator,
    *,
    cpu_cores: int,
    cpu_baseline: float,
    memory_baseline: float,
    memory_limit_mb: float,
    tcp_baseline: int,
    pids_baseline: int,
) -> tuple[
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
]:
    """Build scenario-specific CPU, memory, network, connection, and PID signals."""
    row_count = len(elapsed)
    total_duration = float(elapsed[-1])
    cpu_capacity = cpu_cores * 100.0
    cpu = np.full(row_count, cpu_baseline, dtype=float)
    memory = np.full(row_count, memory_baseline, dtype=float)
    rx_multiplier = np.ones(row_count, dtype=float)
    tx_multiplier = np.ones(row_count, dtype=float)
    packet_rate = np.full(row_count, float(rng.uniform(0.005, 0.03)), dtype=float)
    tcp = np.full(row_count, float(tcp_baseline), dtype=float)
    pids = np.full(row_count, float(pids_baseline), dtype=float)

    if scenario_id == "periodic_load":
        period = float(rng.uniform(120.0, 360.0))
        amplitude = float(rng.uniform(0.15, 0.45) * cpu_capacity)
        wave = 0.5 + 0.5 * np.sin(2.0 * np.pi * elapsed / period)
        cpu += amplitude * wave
        rx_multiplier += 0.35 * wave
        tcp += 20.0 * wave

    elif scenario_id == "transient_cpu_spike":
        spikes = _episode_mask(
            elapsed,
            rng,
            min_episodes=1,
            max_episodes=3,
            min_duration=30,
            max_duration=120,
        )
        cpu += spikes * float(rng.uniform(0.55, 0.95) * cpu_capacity)
        pids += spikes * float(rng.integers(5, 20))
        tcp += spikes * float(rng.integers(10, 50))

    elif scenario_id == "transient_network_burst":
        bursts = _episode_mask(
            elapsed,
            rng,
            min_episodes=1,
            max_episodes=3,
            min_duration=30,
            max_duration=120,
        )
        burst_scale = float(rng.uniform(2.0, 5.0))
        rx_multiplier += bursts * burst_scale
        tx_multiplier += bursts * float(rng.uniform(1.5, 3.5))
        packet_rate += bursts * float(rng.uniform(0.1, 0.8))
        tcp += bursts * float(rng.integers(20, 80))

    elif scenario_id == "sustained_cpu_no_crash":
        plateau_start = int(row_count * 0.25)
        plateau = float(rng.uniform(0.70, 0.95) * cpu_capacity)
        cpu[plateau_start:] = plateau
        memory += np.linspace(0.0, memory_limit_mb * 0.08, row_count)

    elif scenario_id == "low_cpu_memory_leak_crash":
        lead_seconds = float(rng.uniform(420.0, 660.0))
        progress = np.clip((elapsed - (total_duration - lead_seconds)) / lead_seconds, 0.0, 1.0)
        target_memory = memory_limit_mb * float(rng.uniform(0.94, 1.00))
        memory = memory_baseline + (target_memory - memory_baseline) * progress**1.25
        pids += progress * float(rng.integers(10, 40))
        packet_rate += progress * float(rng.uniform(0.02, 0.10))

    elif scenario_id == "cpu_plus_memory_crash":
        lead_seconds = float(rng.uniform(360.0, 540.0))
        progress = np.clip((elapsed - (total_duration - lead_seconds)) / lead_seconds, 0.0, 1.0)
        target_cpu = cpu_capacity * float(rng.uniform(0.90, 1.05))
        target_memory = memory_limit_mb * float(rng.uniform(0.90, 0.99))
        cpu = cpu_baseline + (target_cpu - cpu_baseline) * progress
        memory = memory_baseline + (target_memory - memory_baseline) * progress**1.1
        rx_multiplier += progress * float(rng.uniform(1.0, 3.0))
        packet_rate += progress * float(rng.uniform(0.05, 0.20))
        tcp += progress * float(rng.integers(80, 180))

    elif scenario_id == "cpu_saturation_crash":
        lead_seconds = float(rng.uniform(300.0, 480.0))
        progress = np.clip((elapsed - (total_duration - lead_seconds)) / lead_seconds, 0.0, 1.0)
        target_cpu = cpu_capacity * float(rng.uniform(0.98, 1.15))
        cpu = cpu_baseline + (target_cpu - cpu_baseline) * progress**0.85
        memory += progress * memory_limit_mb * float(rng.uniform(0.20, 0.40))
        pids += progress * float(rng.integers(30, 90))
        packet_rate += progress * float(rng.uniform(0.10, 0.40))

    elif scenario_id == "near_limit_plateau_no_crash":
        rise_end = max(1.0, total_duration * float(rng.uniform(0.35, 0.55)))
        progress = np.clip(elapsed / rise_end, 0.0, 1.0)
        target_memory = memory_limit_mb * float(rng.uniform(0.88, 0.98))
        memory = memory_baseline + (target_memory - memory_baseline) * progress
        cpu += progress * float(rng.uniform(0.10, 0.30) * cpu_capacity)

    elif scenario_id == "noisy_gapped_counter_reset_mixed":
        spikes = _episode_mask(
            elapsed,
            rng,
            min_episodes=3,
            max_episodes=6,
            min_duration=15,
            max_duration=75,
        )
        cpu += spikes * float(rng.uniform(0.40, 0.90) * cpu_capacity)
        memory += np.cumsum(rng.normal(0.0, 2.0, row_count))
        rx_multiplier *= rng.lognormal(0.0, 0.35, row_count)
        tx_multiplier *= rng.lognormal(0.0, 0.40, row_count)
        packet_rate += rng.uniform(0.0, 0.15, row_count)

    return cpu, memory, rx_multiplier, tx_multiplier, packet_rate, tcp, pids


def generate_run(
    scenario_id: str,
    run_index: int,
    master_seed: int,
    start_time: datetime,
    *,
    variant: str = "standard",
) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Generate one independent scenario run and its optional crash event time.

    ``variant`` is ``standard`` or ``oos``. OOS runs use shifted cadence,
    hardware, limits, baselines, noise, and missingness while retaining the
    same scenario semantics.
    """
    if scenario_id not in SCENARIO_FAMILIES:
        raise ValueError(f"Unknown scenario_id: {scenario_id}")
    if variant not in {"standard", "oos"}:
        raise ValueError(f"Unknown variant: {variant}")
    if master_seed < 0:
        raise ValueError("master_seed must be non-negative")
    if run_index < 1:
        raise ValueError("run_index must be at least 1")

    rng = _run_rng(master_seed, scenario_id, variant, run_index)
    structural_shift = variant == "oos"
    run_id = f"{variant}-{scenario_id}-{run_index:04d}"
    instance_id = f"{run_id}-instance-1"
    container_id = hashlib.sha256(f"{master_seed}:{run_id}".encode()).hexdigest()[:16]
    pipeline_id = PIPELINE_IDS[
        (SCENARIO_FAMILIES.index(scenario_id) + run_index + int(structural_shift))
        % len(PIPELINE_IDS)
    ]
    container_name = f"{scenario_id.replace('_', '-')}-{run_index:04d}"

    if structural_shift:
        base_interval = float(rng.choice([2, 3, 5, 7]))
        target_duration = int(rng.integers(1200, 2401))
        cpu_cores = int(rng.choice([2, 4, 8], p=[0.20, 0.50, 0.30]))
        cpu_baseline = float(rng.uniform(3.0, 35.0) * cpu_cores)
        memory_limit_mb = float(rng.choice([128, 256, 4096, 8192]))
        noise_scale = float(rng.uniform(2.0, 5.0))
        missing_rate = float(rng.uniform(0.05, 0.12))
    else:
        base_interval = float(rng.choice([1, 2, 3, 5]))
        target_duration = int(rng.integers(900, 1801))
        cpu_cores = int(rng.choice([1, 2, 4], p=[0.50, 0.35, 0.15]))
        cpu_baseline = float(rng.uniform(4.0, 25.0) * cpu_cores)
        memory_limit_mb = float(rng.choice([256, 512, 768, 1024, 1536, 2048]))
        noise_scale = float(rng.uniform(0.5, 2.5))
        missing_rate = float(rng.uniform(0.0, 0.04))

    row_count = max(90, int(target_duration / base_interval))
    intervals = np.rint(base_interval * rng.uniform(0.85, 1.15, row_count - 1))
    intervals = np.clip(intervals, 1, None).astype(int)

    if scenario_id == "noisy_gapped_counter_reset_mixed":
        gap_indices = _reset_indices(rng, row_count, int(rng.integers(1, 4)))
        intervals[gap_indices] = rng.integers(12, 46, len(gap_indices))

    elapsed = np.concatenate(([0], np.cumsum(intervals, dtype=np.int64)))
    start_time = _utc_start(start_time)
    timestamps = [start_time + timedelta(seconds=int(seconds)) for seconds in elapsed]

    limit_known = scenario_id in CRASH_SCENARIOS or scenario_id == "near_limit_plateau_no_crash"
    if not limit_known:
        limit_known = rng.random() > (0.15 if structural_shift else 0.05)
    if limit_known:
        memory_baseline = memory_limit_mb * float(rng.uniform(0.15, 0.45))
    else:
        memory_limit_mb = 0.0
        memory_baseline = float(rng.uniform(128.0, 1024.0))

    network_baseline_bps = float(rng.uniform(5_000.0, 200_000.0))
    tcp_baseline = int(rng.integers(20, 100))
    pids_baseline = int(rng.integers(5, 20))

    (
        cpu,
        memory,
        rx_multiplier,
        tx_multiplier,
        packet_rate,
        tcp,
        pids,
    ) = _scenario_signals(
        scenario_id,
        elapsed,
        rng,
        cpu_cores=cpu_cores,
        cpu_baseline=cpu_baseline,
        memory_baseline=memory_baseline,
        memory_limit_mb=memory_limit_mb,
        tcp_baseline=tcp_baseline,
        pids_baseline=pids_baseline,
    )

    cpu += rng.normal(0.0, max(1.0, noise_scale * 4.0), row_count)
    cpu = np.clip(cpu, 0.0, cpu_cores * 120.0)
    memory += rng.normal(0.0, max(1.0, noise_scale * 6.0), row_count)
    memory = np.clip(memory, 0.0, None)
    if limit_known:
        memory = np.minimum(memory, memory_limit_mb * 1.05)
        memory_usage_pct = np.clip(memory / memory_limit_mb * 100.0, 0.0, 100.0)
    else:
        memory_usage_pct = np.zeros(row_count, dtype=float)

    tcp = np.clip(np.rint(tcp + rng.normal(0.0, noise_scale * 2.0, row_count)), 0, None)
    pids = np.clip(np.rint(pids + rng.normal(0.0, noise_scale, row_count)), 0, None)

    sample_durations = np.concatenate(([base_interval], intervals)).astype(float)
    rx_rate = network_baseline_bps * rx_multiplier * rng.lognormal(-0.05, 0.25, row_count)
    tx_rate = network_baseline_bps * 0.35 * tx_multiplier * rng.lognormal(-0.05, 0.30, row_count)
    disk_read_rate = network_baseline_bps * 0.20 * rng.lognormal(-0.10, 0.35, row_count)
    disk_write_rate = network_baseline_bps * 0.10 * rng.lognormal(-0.10, 0.40, row_count)

    rx_increments = np.rint(rx_rate * sample_durations).astype(np.int64)
    tx_increments = np.rint(tx_rate * sample_durations).astype(np.int64)
    disk_read_increments = np.rint(disk_read_rate * sample_durations).astype(np.int64)
    disk_write_increments = np.rint(disk_write_rate * sample_durations).astype(np.int64)
    packet_increments = rng.poisson(packet_rate * sample_durations).astype(np.int64)

    if scenario_id == "noisy_gapped_counter_reset_mixed":
        reset_count = int(rng.integers(2, 5))
    elif rng.random() < (0.30 if structural_shift else 0.12):
        reset_count = 1
    else:
        reset_count = 0
    resets = _reset_indices(rng, row_count, reset_count)

    counters = {
        "disk_read_bytes": _cumulative_counter(
            disk_read_increments, int(rng.integers(100_000, 10_000_000)), resets, rng
        ),
        "disk_write_bytes": _cumulative_counter(
            disk_write_increments, int(rng.integers(50_000, 5_000_000)), resets, rng
        ),
        "network_rx_bytes": _cumulative_counter(
            rx_increments, int(rng.integers(1_000_000, 100_000_000)), resets, rng
        ),
        "network_tx_bytes": _cumulative_counter(
            tx_increments, int(rng.integers(500_000, 50_000_000)), resets, rng
        ),
        "packet_drops": _cumulative_counter(
            packet_increments, int(rng.integers(0, 100)), resets, rng
        ),
    }

    df = pd.DataFrame(
        {
            "timestamp": [_isoformat(timestamp) for timestamp in timestamps],
            "run_id": run_id,
            "scenario_id": scenario_id,
            "pipeline_id": pipeline_id,
            "container_id": container_id,
            "instance_id": instance_id,
            "container_name": container_name,
            "cpu_usage_pct": np.round(cpu, 3),
            "memory_usage_mb": np.round(memory, 3),
            "memory_limit_mb": memory_limit_mb,
            "memory_usage_pct": np.round(memory_usage_pct, 3),
            "disk_read_bytes": counters["disk_read_bytes"],
            "disk_write_bytes": counters["disk_write_bytes"],
            "network_rx_bytes": counters["network_rx_bytes"],
            "network_tx_bytes": counters["network_tx_bytes"],
            "tcp_connections": tcp.astype(np.int64),
            "packet_drops": counters["packet_drops"],
            "pids_current": pids.astype(np.int64),
        },
        columns=METRIC_COLUMNS,
    )

    keep = rng.random(row_count) >= missing_rate
    keep[0] = True
    keep[-1] = True
    df = df.loc[keep].copy()

    duplicate_count = int(rng.integers(0, max(1, min(4, len(df) // 100 + 1))))
    if duplicate_count:
        duplicate_indices = rng.choice(len(df), size=duplicate_count, replace=False)
        df = pd.concat([df, df.iloc[duplicate_indices]], ignore_index=True)

    # Deliberately disorder rows so downstream cleaning cannot rely on input order.
    df = df.iloc[rng.permutation(len(df))].reset_index(drop=True)
    crash_time = pd.Timestamp(df["timestamp"].max()) if scenario_id in CRASH_SCENARIOS else None
    return df, crash_time


def generate_benchmark(
    *,
    master_seed: int = DEFAULT_SEED,
    runs_per_scenario: int = DEFAULT_RUNS_PER_SCENARIO,
    oos_runs_per_scenario: int = DEFAULT_OOS_RUNS_PER_SCENARIO,
    start_time: datetime = DEFAULT_START_TIME,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate 600 standard plus 120 shifted OOS runs by default."""
    if master_seed < 0:
        raise ValueError("master_seed must be non-negative")
    if runs_per_scenario < 0 or oos_runs_per_scenario < 0:
        raise ValueError("Run counts must be non-negative")
    if runs_per_scenario == 0 and oos_runs_per_scenario == 0:
        raise ValueError("At least one run must be generated")

    frames: list[pd.DataFrame] = []
    events: list[dict[str, str]] = []
    slot = 0

    for variant, run_count in (
        ("standard", runs_per_scenario),
        ("oos", oos_runs_per_scenario),
    ):
        for scenario_id in SCENARIO_FAMILIES:
            for run_index in range(1, run_count + 1):
                run_start = _utc_start(start_time) + timedelta(seconds=slot * RUN_SLOT_SECONDS)
                frame, crash_time = generate_run(
                    scenario_id,
                    run_index,
                    master_seed,
                    run_start,
                    variant=variant,
                )
                frames.append(frame)
                if crash_time is not None:
                    run_id = frame["run_id"].iloc[0]
                    events.append(
                        {
                            "event_id": f"crash-{run_id}",
                            "run_id": run_id,
                            "pipeline_id": frame["pipeline_id"].iloc[0],
                            "container_id": frame["container_id"].iloc[0],
                            "instance_id": frame["instance_id"].iloc[0],
                            "event_time": _isoformat(crash_time.to_pydatetime()),
                            "event_type": CRASH_EVENT_TYPE,
                            "source": "synthetic_oos" if variant == "oos" else "synthetic",
                        }
                    )
                slot += 1

    metrics = pd.concat(frames, ignore_index=True)
    event_frame = pd.DataFrame(events, columns=EVENT_FIELDS)
    return metrics, event_frame


def write_benchmark(
    metrics: pd.DataFrame,
    events: pd.DataFrame,
    output_dir: Path | str,
) -> dict[str, Path]:
    """Write metrics, container-scoped events, and legacy crash timestamps."""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    metrics_path = output_path / "container_metrics_raw.csv"
    events_path = output_path / "events.csv"
    crash_path = output_path / "crash_timestamps.txt"

    metrics.to_csv(metrics_path, index=False, lineterminator="\n")
    events.to_csv(events_path, index=False, lineterminator="\n")

    crash_events = events.loc[events["event_type"] == CRASH_EVENT_TYPE].sort_values(
        ["event_time", "event_id"]
    )
    with crash_path.open("w", encoding="utf-8", newline="\n") as handle:
        for event_time in crash_events["event_time"]:
            handle.write(pd.Timestamp(event_time).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")

    return {
        "metrics": metrics_path,
        "events": events_path,
        "legacy_crashes": crash_path,
    }


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be non-negative")
    return parsed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a deterministic run-based synthetic ML benchmark"
    )
    parser.add_argument(
        "--samples",
        type=_positive_int,
        default=None,
        help="Legacy compatibility option; benchmark size is controlled by run counts",
    )
    parser.add_argument(
        "--runs-per-scenario",
        type=_positive_int,
        default=DEFAULT_RUNS_PER_SCENARIO,
        help=f"Standard runs per scenario family (default: {DEFAULT_RUNS_PER_SCENARIO})",
    )
    parser.add_argument(
        "--oos-runs-per-scenario",
        type=_positive_int,
        default=DEFAULT_OOS_RUNS_PER_SCENARIO,
        help=f"Shifted OOS runs per scenario family (default: {DEFAULT_OOS_RUNS_PER_SCENARIO})",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Master RNG seed")
    parser.add_argument(
        "--start-time",
        default=_isoformat(DEFAULT_START_TIME),
        help="UTC start time for the first run (default: 2026-01-01T00:00:00Z)",
    )
    parser.add_argument("--output", default="data/raw/", help="Output directory")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.seed < 0:
        raise ValueError("--seed must be non-negative")
    if args.runs_per_scenario == 0 and args.oos_runs_per_scenario == 0:
        raise ValueError("At least one run count must be greater than zero")

    start_time = datetime.fromisoformat(args.start_time.replace("Z", "+00:00"))
    metrics, events = generate_benchmark(
        master_seed=args.seed,
        runs_per_scenario=args.runs_per_scenario,
        oos_runs_per_scenario=args.oos_runs_per_scenario,
        start_time=start_time,
    )
    paths = write_benchmark(metrics, events, args.output)

    if args.samples is not None:
        print("Note: --samples is retained for compatibility and does not limit run-based output.")

    run_summary = metrics[["run_id", "scenario_id"]].drop_duplicates()
    print("Pulse synthetic benchmark")
    print(f"  Rows: {len(metrics):,}")
    print(f"  Runs: {len(run_summary):,}")
    print(f"  Standard runs: {run_summary['run_id'].str.startswith('standard-').sum():,}")
    print(f"  OOS runs: {run_summary['run_id'].str.startswith('oos-').sum():,}")
    print(f"  Crash events: {len(events):,}")
    print(f"  Scenario families: {metrics['scenario_id'].nunique()}")
    for name, path in paths.items():
        print(f"  {name}: {path}")


if __name__ == "__main__":
    main()
