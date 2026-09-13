"""
Pulse ML Pipeline — Synthetic Training Data Generator

Generates realistic container telemetry data WITHOUT requiring live
infrastructure. This is the primary data source during development
and serves as a fallback when Layer 1 agents are not running.

3 patterns generated:
  1. HEALTHY       (50% of samples) — Normal steady-state operation
  2. TRANSIENT_SPIKE (25% of samples) — Healthy baseline with random bursts
  3. PRE-CRASH     (25% of samples) — 60% normal → 20% escalation → 20% critical

Outputs:
  data/raw/container_metrics_raw.csv  — Combined dataset sorted by timestamp
  data/raw/crash_timestamps.txt       — One UTC timestamp per simulated crash

Usage:
    python scripts/generate_synthetic_data.py --samples 5000 --output data/raw/
"""

import argparse
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

# Reproducibility
np.random.seed(42)
random.seed(42)

# Simulated container identities
CONTAINERS = [
    ("prod-payments",  "a1b2c3d4e5f6", "payments-web-1"),
    ("prod-payments",  "b2c3d4e5f6a1", "payments-api-2"),
    ("staging-checkout", "c3d4e5f6a1b2", "checkout-web-1"),
    ("dev-local",      "d4e5f6a1b2c3", "dev-proxy"),
]

# 3-second intervals (matching the C++ agent collection interval)
INTERVAL_SECONDS = 3


def _timestamps(n: int, start: datetime) -> list:
    """Generate n timestamps spaced 3 seconds apart from start."""
    return [start + timedelta(seconds=i * INTERVAL_SECONDS) for i in range(n)]


def generate_healthy_data(
    n: int, start: datetime, pipeline_id: str, container_id: str, container_name: str
) -> pd.DataFrame:
    """Generate normal steady-state container metrics.

    Characteristics:
      CPU:     Normal(35, 12), clipped [1, 85]     — moderate, stable
      Memory:  Normal(256, 40), clipped [50, 450]  — stable consumption
      Network: Uniform [5000, 200000]              — steady traffic
      TCP:     Uniform [20, 100]                   — normal connections
      Packets: Mostly 0, occasional 1              — healthy network
    """
    timestamps = _timestamps(n, start)
    memory_mb = np.random.normal(256, 40, n).clip(50, 450)
    memory_limit_mb = 512.0

    return pd.DataFrame({
        "timestamp":        [t.isoformat() for t in timestamps],
        "pipeline_id":      pipeline_id,
        "container_id":     container_id,
        "container_name":   container_name,
        "cpu_usage_pct":    np.random.normal(35, 12, n).clip(1, 85),
        "memory_usage_mb":  memory_mb,
        "memory_limit_mb":  memory_limit_mb,
        "memory_usage_pct": (memory_mb / memory_limit_mb * 100).clip(0, 100),
        "disk_read_bytes":  np.random.randint(0, 10_000, n),
        "disk_write_bytes": np.random.randint(0, 5_000, n),
        "network_rx_bytes": np.random.randint(5_000, 200_000, n),
        "network_tx_bytes": np.random.randint(1_000, 50_000, n),
        "tcp_connections":  np.random.randint(20, 100, n),
        "packet_drops":     np.random.choice([0, 1], n, p=[0.97, 0.03]),
        "pids_current":     np.random.randint(5, 20, n),
    })


def generate_spike_data(
    n: int, start: datetime, pipeline_id: str, container_id: str, container_name: str
) -> pd.DataFrame:
    """Generate healthy baseline with random CPU/network burst spikes.

    Starts with healthy baseline, then injects 2-3 spike events.
    Each spike: 10-30 samples with elevated CPU and network traffic.
    The model should learn this as TRANSIENT_SPIKE — high but recoverable.
    """
    # Start with healthy baseline
    df = generate_healthy_data(n, start, pipeline_id, container_id, container_name)

    # Inject 2-3 random spikes
    num_spikes = random.randint(2, 3)
    for _ in range(num_spikes):
        spike_start = random.randint(0, max(0, n - 30))
        spike_len   = random.randint(10, min(30, n - spike_start))
        spike_end   = spike_start + spike_len

        df.loc[spike_start:spike_end, "cpu_usage_pct"] = np.random.uniform(85, 98, spike_len + 1)
        df.loc[spike_start:spike_end, "network_rx_bytes"] = np.random.randint(
            500_000, 2_000_000, spike_len + 1
        )

    return df


def generate_crash_data(
    n: int, start: datetime, pipeline_id: str, container_id: str, container_name: str
) -> tuple:
    """Generate a 3-phase pre-crash trajectory.

    Phase 1 (60% of n): Normal healthy data — model learns to distinguish this
                         from the danger zone even though metrics look similar
    Phase 2 (20% of n): Gradual escalation — THE key pattern for IMPENDING_CRASH
      CPU:    50 → 90 (linear + noise)
      Memory: 300 → 800 (linear + noise)
    Phase 3 (20% of n): Critical zone — imminent crash
      CPU:    92 → 99 (linear + noise)
      Memory: 800 → 1000 (linear + noise)
      TCP:    150 → 350 (linear)
      Packets: 0 → 15 (linear)

    Returns:
        Tuple of (DataFrame, crash_timestamp)
        The crash_timestamp is 3 minutes after Phase 3 begins — ground truth.
    """
    n1 = int(n * 0.60)  # healthy phase
    n2 = int(n * 0.20)  # escalation phase
    n3 = n - n1 - n2    # critical phase

    memory_limit_mb = 512.0
    ts = _timestamps(n, start)

    rows = []

    # ── Phase 1: Normal ──
    for i in range(n1):
        mem = np.random.normal(256, 40)
        rows.append({
            "timestamp":        ts[i].isoformat(),
            "cpu_usage_pct":    float(np.random.normal(35, 12).clip(1, 85)),
            "memory_usage_mb":  float(np.clip(mem, 50, 450)),
            "memory_limit_mb":  memory_limit_mb,
            "memory_usage_pct": float(np.clip(mem / memory_limit_mb * 100, 0, 100)),
            "disk_read_bytes":  int(np.random.randint(0, 10_000)),
            "disk_write_bytes": int(np.random.randint(0, 5_000)),
            "network_rx_bytes": int(np.random.randint(5_000, 200_000)),
            "network_tx_bytes": int(np.random.randint(1_000, 50_000)),
            "tcp_connections":  int(np.random.randint(20, 100)),
            "packet_drops":     int(np.random.choice([0, 1], p=[0.97, 0.03])),
            "pids_current":     int(np.random.randint(5, 20)),
        })

    # ── Phase 2: Gradual escalation ──
    for i in range(n2):
        progress = i / max(n2 - 1, 1)
        cpu = 50 + 40 * progress + np.random.normal(0, 5)
        mem = 300 + 500 * progress + np.random.normal(0, 20)
        rows.append({
            "timestamp":        ts[n1 + i].isoformat(),
            "cpu_usage_pct":    float(np.clip(cpu, 0, 100)),
            "memory_usage_mb":  float(np.clip(mem, 0, 1000)),
            "memory_limit_mb":  memory_limit_mb,
            "memory_usage_pct": float(np.clip(mem / memory_limit_mb * 100, 0, 100)),
            "disk_read_bytes":  int(np.random.randint(5_000, 50_000)),
            "disk_write_bytes": int(np.random.randint(2_000, 20_000)),
            "network_rx_bytes": int(100_000 + 900_000 * progress),
            "network_tx_bytes": int(np.random.randint(5_000, 100_000)),
            "tcp_connections":  int(np.random.randint(80, 200)),
            "packet_drops":     int(np.random.randint(0, 5)),
            "pids_current":     int(np.random.randint(15, 40)),
        })

    # ── Phase 3: Critical zone ──
    phase3_start = ts[n1 + n2]
    for i in range(n3):
        progress = i / max(n3 - 1, 1)
        cpu = 92 + 7 * progress + np.random.normal(0, 2)
        mem = 800 + 200 * progress + np.random.normal(0, 15)
        rows.append({
            "timestamp":        ts[n1 + n2 + i].isoformat(),
            "cpu_usage_pct":    float(np.clip(cpu, 0, 100)),
            "memory_usage_mb":  float(np.clip(mem, 0, 1100)),
            "memory_limit_mb":  memory_limit_mb,
            "memory_usage_pct": float(np.clip(mem / memory_limit_mb * 100, 0, 100)),
            "disk_read_bytes":  int(np.random.randint(10_000, 100_000)),
            "disk_write_bytes": int(np.random.randint(5_000, 50_000)),
            "network_rx_bytes": int(np.random.randint(500_000, 2_000_000)),
            "network_tx_bytes": int(np.random.randint(10_000, 200_000)),
            "tcp_connections":  int(150 + 200 * progress),
            "packet_drops":     int(15 * progress),
            "pids_current":     int(np.random.randint(40, 80)),
        })

    df = pd.DataFrame(rows)
    df["pipeline_id"]    = pipeline_id
    df["container_id"]   = container_id
    df["container_name"] = container_name

    # Crash happens 3 minutes (60 samples × 3s) after Phase 3 starts
    crash_time = phase3_start + timedelta(minutes=3)
    return df, crash_time


def main():
    parser = argparse.ArgumentParser(
        description="Generate synthetic container telemetry for ML training"
    )
    parser.add_argument(
        "--samples", type=int, default=5000,
        help="Total number of metric samples to generate (default: 5000)"
    )
    parser.add_argument(
        "--output", type=str, default="data/raw/",
        help="Output directory (default: data/raw/)"
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse Synthetic Data Generator")
    print(f"║  Total samples: {args.samples}")
    print(f"║  Output: {output_dir}")
    print(f"╚══════════════════════════════════════════════════╝\n")

    all_frames = []
    crash_timestamps = []

    # Distribute samples across pattern types:
    #   50% HEALTHY, 25% TRANSIENT_SPIKE, 25% PRE-CRASH
    n_per_container = args.samples // len(CONTAINERS)
    n_healthy   = int(n_per_container * 0.50)
    n_spike     = int(n_per_container * 0.25)
    n_crash     = n_per_container - n_healthy - n_spike

    # Base start time — work backwards so timestamps are recent
    base_time = datetime.now(timezone.utc) - timedelta(
        seconds=n_per_container * INTERVAL_SECONDS
    )

    for pipeline_id, container_id, container_name in CONTAINERS:
        print(f"  Generating data for {container_name} ({pipeline_id})...")

        # HEALTHY block
        t_start = base_time
        healthy_df = generate_healthy_data(
            n_healthy, t_start, pipeline_id, container_id, container_name
        )
        all_frames.append(healthy_df)

        # TRANSIENT_SPIKE block
        t_start = t_start + timedelta(seconds=n_healthy * INTERVAL_SECONDS)
        spike_df = generate_spike_data(
            n_spike, t_start, pipeline_id, container_id, container_name
        )
        all_frames.append(spike_df)

        # PRE-CRASH block
        t_start = t_start + timedelta(seconds=n_spike * INTERVAL_SECONDS)
        crash_df, crash_ts = generate_crash_data(
            n_crash, t_start, pipeline_id, container_id, container_name
        )
        all_frames.append(crash_df)
        crash_timestamps.append(crash_ts)

        print(f"    Healthy: {n_healthy}, Spikes: {n_spike}, Pre-crash: {n_crash}")

    # Combine and sort by timestamp
    df = pd.concat(all_frames, ignore_index=True)
    df = df.sort_values("timestamp").reset_index(drop=True)

    # Save metrics CSV
    metrics_path = output_dir / "container_metrics_raw.csv"
    df.to_csv(metrics_path, index=False)
    print(f"\n  ✅ Saved {len(df)} rows to {metrics_path}")

    # Save crash timestamps
    crash_path = output_dir / "crash_timestamps.txt"
    with open(crash_path, "w") as f:
        for ts in crash_timestamps:
            f.write(ts.strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
    print(f"  ✅ Saved {len(crash_timestamps)} crash timestamps to {crash_path}")

    # Summary
    print(f"\n  Dataset Summary:")
    print(f"    Total rows:    {len(df)}")
    print(f"    Columns:       {list(df.columns)}")
    print(f"    Containers:    {df['container_id'].nunique()}")
    print(f"    Time range:    {df['timestamp'].iloc[0]} → {df['timestamp'].iloc[-1]}")
    print(f"    Crash events:  {len(crash_timestamps)}")
    for ts in crash_timestamps:
        print(f"      💥 {ts.isoformat()}")


if __name__ == "__main__":
    main()
