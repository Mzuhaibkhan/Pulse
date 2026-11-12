"""
Pulse ML Pipeline — Redis Telemetry Capture

Subscribes to the pulse:telemetry:* Redis Pub/Sub pattern and writes
every received metric payload to a CSV file.

Run this alongside stress_test.sh or simulate_crash.sh to capture
real telemetry for ML training.

Usage:
    python scripts/capture_telemetry.py --duration 300 --output data/raw/
    python scripts/capture_telemetry.py --duration 0  # run indefinitely
"""

import argparse
import csv
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import redis
from dotenv import load_dotenv

load_dotenv()

# CSV column schema — matches the flat structure of a MetricPayload
CSV_COLUMNS = [
    "timestamp",
    "pipeline_id",
    "container_id",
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
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture Redis telemetry to CSV for ML training"
    )
    parser.add_argument(
        "--duration", type=int, default=300,
        help="Capture duration in seconds. 0 = run until SIGINT (default: 300)"
    )
    parser.add_argument(
        "--output", type=str, default="data/raw/",
        help="Output directory (default: data/raw/)"
    )
    parser.add_argument(
        "--redis-host", type=str,
        default=os.getenv("REDIS_HOST", "localhost"),
        help="Redis host (default: localhost or REDIS_HOST env var)"
    )
    parser.add_argument(
        "--redis-port", type=int,
        default=int(os.getenv("REDIS_PORT", 6379)),
        help="Redis port (default: 6379)"
    )
    return parser.parse_args()


def flatten_payload(raw: dict) -> dict:
    """Flatten nested JSON MetricPayload to a single-level dict for CSV.

    Input:  {"pipeline_id": "...", "metrics": {"cpu_usage_pct": 45.2, ...}}
    Output: {"pipeline_id": "...", "cpu_usage_pct": 45.2, ...}

    v2 backward compatibility: optional fields default to 0 if missing.
    """
    metrics = raw.get("metrics", {})
    return {
        "timestamp":        raw.get("timestamp", ""),
        "pipeline_id":      raw.get("pipeline_id", ""),
        "container_id":     raw.get("container_id", ""),
        "container_name":   raw.get("container_name", ""),
        "cpu_usage_pct":    metrics.get("cpu_usage_pct", 0.0),
        "memory_usage_mb":  metrics.get("memory_usage_mb", 0.0),
        "memory_limit_mb":  metrics.get("memory_limit_mb", 0.0),
        # v2 fields — default to 0 for backward compatibility
        "memory_usage_pct": metrics.get("memory_usage_pct", 0.0),
        "disk_read_bytes":  metrics.get("disk_read_bytes", 0),
        "disk_write_bytes": metrics.get("disk_write_bytes", 0),
        "network_rx_bytes": metrics.get("network_rx_bytes", 0),
        "network_tx_bytes": metrics.get("network_tx_bytes", 0),
        "tcp_connections":  metrics.get("tcp_connections", 0),
        "packet_drops":     metrics.get("packet_drops", 0),
        "pids_current":     metrics.get("pids_current", 0),
    }


def main():
    args = parse_args()

    # Ensure output directory exists
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "container_metrics_raw.csv"

    # Track state for graceful shutdown
    running = True
    total_received = 0
    total_errors = 0
    start_time = time.time()

    def shutdown(signum, frame):
        nonlocal running
        running = False
        print(
            f"\n[SHUTDOWN] Received signal {signum}. "
            f"Stopping after {total_received} messages..."
        )

    signal.signal(signal.SIGINT,  shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse Telemetry Capture")
    print(f"║  Redis: {args.redis_host}:{args.redis_port}")
    print(f"║  Duration: {'unlimited' if args.duration == 0 else f'{args.duration}s'}")
    print(f"║  Output: {output_file}")
    print(f"╚══════════════════════════════════════════════════╝")

    # Connect to Redis
    try:
        r = redis.Redis(
            host=args.redis_host,
            port=args.redis_port,
            # Redis AUTH (infra Phase 2). Read from the environment only — never
            # a CLI flag, which would leak into shell history and `ps`.
            password=os.getenv("REDIS_PASSWORD") or None,
            decode_responses=True,
            socket_connect_timeout=5,
        )
        r.ping()
        print(f"[OK] Connected to Redis at {args.redis_host}:{args.redis_port}")
    except redis.ConnectionError as e:
        print(f"[ERROR] Cannot connect to Redis: {e}")
        sys.exit(1)

    # Subscribe to all telemetry channels
    pubsub = r.pubsub()
    pubsub.psubscribe("pulse:telemetry:*")
    print(f"[OK] Subscribed to pulse:telemetry:*")

    # Open CSV (append mode so multiple runs accumulate data)
    file_exists = output_file.exists()
    with open(output_file, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        if not file_exists:
            writer.writeheader()

        print(f"[INFO] Capturing... Press Ctrl+C to stop.\n")

        for message in pubsub.listen():
            if not running:
                break

            # Duration limit check
            if args.duration > 0 and (time.time() - start_time) >= args.duration:
                print(f"\n[INFO] Duration limit ({args.duration}s) reached.")
                break

            # Only process actual messages (ignore subscribe confirmations)
            if message["type"] != "pmessage":
                continue

            try:
                raw_data = json.loads(message["data"])
                row = flatten_payload(raw_data)
                writer.writerow(row)
                f.flush()  # Flush after every write — no data loss on crash
                total_received += 1

                if total_received % 100 == 0:
                    elapsed = time.time() - start_time
                    rate = total_received / elapsed if elapsed > 0 else 0
                    print(
                        f"  [PROGRESS] {total_received} messages captured "
                        f"({rate:.1f}/s, {elapsed:.0f}s elapsed)"
                    )

            except json.JSONDecodeError as e:
                total_errors += 1
                print(f"  [WARN] Invalid JSON: {e}")
            except Exception as e:
                total_errors += 1
                print(f"  [WARN] Failed to process message: {e}")

    # Shutdown summary
    elapsed = time.time() - start_time
    size_kb = output_file.stat().st_size / 1024 if output_file.exists() else 0
    print(f"\n╔══════════════════════════════════════════════════╗")
    print(f"║  Capture Complete")
    print(f"║  Messages captured: {total_received}")
    print(f"║  Errors: {total_errors}")
    print(f"║  Duration: {elapsed:.0f}s")
    print(f"║  Output: {output_file} ({size_kb:.1f} KB)")
    print(f"╚══════════════════════════════════════════════════╝")


if __name__ == "__main__":
    main()
