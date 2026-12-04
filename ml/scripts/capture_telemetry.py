"""Capture Redis Streams telemetry into a unique raw CSV for offline ML use.

This uses the independent ``pulse-ml-capture`` consumer group, so capture never
steals messages from the backend's ``pulse-backend`` group. Live capture is an
optional data-collection path and is not required by the synthetic benchmark or
its release gates. Live event labels must still be collected separately.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import redis
from dotenv import load_dotenv

load_dotenv()

STREAM_PATTERN = "pulse:telemetry:*"
CONSUMER_GROUP = "pulse-ml-capture"
CONSUMER_NAME = "ml-capture"
BLOCK_MS = 1000
READ_COUNT = 100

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
    parser = argparse.ArgumentParser(description="Capture Redis Streams telemetry to a unique CSV")
    parser.add_argument("--duration", type=int, default=300, help="Seconds; 0 runs until SIGINT")
    parser.add_argument("--output", default="data/raw/", help="Output directory")
    parser.add_argument("--redis-host", default=os.getenv("REDIS_HOST", "localhost"))
    parser.add_argument("--redis-port", type=int, default=int(os.getenv("REDIS_PORT", "6379")))
    parser.add_argument("--redis-db", type=int, default=int(os.getenv("REDIS_DB", "0")))
    return parser.parse_args()


def flatten_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Flatten one container payload while preserving its source timestamp."""
    metrics = raw.get("metrics") or {}
    return {
        "timestamp": raw.get("timestamp", ""),
        "pipeline_id": raw.get("pipeline_id", ""),
        "container_id": raw.get("container_id", ""),
        "container_name": raw.get("container_name", ""),
        "cpu_usage_pct": metrics.get("cpu_usage_pct", 0.0),
        "memory_usage_mb": metrics.get("memory_usage_mb", 0.0),
        "memory_limit_mb": metrics.get("memory_limit_mb", 0.0),
        "memory_usage_pct": metrics.get("memory_usage_pct", 0.0),
        "disk_read_bytes": metrics.get("disk_read_bytes", 0),
        "disk_write_bytes": metrics.get("disk_write_bytes", 0),
        "network_rx_bytes": metrics.get("network_rx_bytes", 0),
        "network_tx_bytes": metrics.get("network_tx_bytes", 0),
        "tcp_connections": metrics.get("tcp_connections", 0),
        "packet_drops": metrics.get("packet_drops", 0),
        "pids_current": metrics.get("pids_current", 0),
    }


def unpack_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return flat rows for legacy single-container and batch payloads.

    Batch envelopes carry a scrape timestamp. A container-specific timestamp,
    when supplied, takes precedence; otherwise the envelope timestamp is kept
    for every container rather than replaced with the local capture time.
    """
    containers = payload.get("containers")
    if not isinstance(containers, list):
        return [flatten_payload(payload)]

    envelope = {key: value for key, value in payload.items() if key != "containers"}
    rows = []
    for entry in containers:
        if not isinstance(entry, dict):
            raise ValueError("Batch container entries must be JSON objects")
        row = {**envelope, **entry}
        if not row.get("timestamp"):
            row["timestamp"] = envelope.get("timestamp", "")
        if not row.get("pipeline_id"):
            row["pipeline_id"] = envelope.get("pipeline_id", "")
        rows.append(flatten_payload(row))
    return rows


def ensure_group(client: redis.Redis, stream: str) -> None:
    """Create the ML group at stream start so buffered history is replayable."""
    try:
        client.xgroup_create(
            name=stream, groupname=CONSUMER_GROUP, id="0", mkstream=True,
        )
    except redis.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def discover_streams(client: redis.Redis) -> dict[str, str]:
    streams = {"pulse:telemetry:dev-local": ">", "pulse:telemetry:prod-payments": ">"}
    for key in client.scan_iter(match=STREAM_PATTERN, count=100):
        name = key.decode() if isinstance(key, bytes) else str(key)
        streams[name] = ">"
    for stream in streams:
        ensure_group(client, stream)
    return streams


def process_entries(
    client: redis.Redis,
    stream: str,
    entries: list[tuple[Any, dict[Any, Any]]],
    writer: csv.DictWriter,
    handle: Any,
) -> tuple[int, int]:
    """Write rows before ACKing; malformed messages are ACKed to avoid poison loops."""
    written = 0
    errors = 0
    for message_id, fields in entries:
        payload = fields.get("payload") or fields.get(b"payload")
        try:
            if payload is None:
                raise ValueError("Stream message has no payload field")
            raw = json.loads(payload)
            if not isinstance(raw, dict):
                raise ValueError("Stream payload must be a JSON object")
            rows = unpack_payload(raw)
            if not rows:
                raise ValueError("Batch payload contains no containers")
            writer.writerows(rows)
            handle.flush()
            written += len(rows)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            errors += 1
            print(f"[WARN] {stream}/{message_id}: {exc}")
        client.xack(stream, CONSUMER_GROUP, message_id)
    return written, errors


def capture(args: argparse.Namespace) -> Path:
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    output_file = output_dir / f"container_metrics_{stamp}_{uuid.uuid4().hex[:8]}.csv"

    client = redis.Redis(
        host=args.redis_host,
        port=args.redis_port,
        db=args.redis_db,
        password=os.getenv("REDIS_PASSWORD") or None,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=2,
    )
    client.ping()
    streams = discover_streams(client)
    print(f"Connected to Redis Streams; consumer group={CONSUMER_GROUP}")
    print(f"Output: {output_file}")

    running = True

    def shutdown(signum: int, frame: Any) -> None:
        nonlocal running
        running = False
        print(f"\n[SHUTDOWN] Signal {signum}; flushing captured rows")

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    total_rows = 0
    total_errors = 0
    started = time.monotonic()
    with output_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        handle.flush()
        while running:
            if args.duration > 0:
                remaining = args.duration - (time.monotonic() - started)
                if remaining <= 0:
                    break
                block_ms = max(1, min(BLOCK_MS, int(remaining * 1000)))
            else:
                block_ms = BLOCK_MS

            # Drain this consumer's pending entries after a restart first.
            pending_streams = {name: "0" for name in streams}
            pending = client.xreadgroup(
                CONSUMER_GROUP, CONSUMER_NAME, pending_streams, count=READ_COUNT,
            )
            if pending:
                for stream, messages in pending:
                    rows, errors = process_entries(client, stream, messages, writer, handle)
                    total_rows += rows
                    total_errors += errors
                continue

            entries = client.xreadgroup(
                CONSUMER_GROUP, CONSUMER_NAME, streams, count=READ_COUNT, block=block_ms,
            )
            if not entries:
                streams = discover_streams(client)
                continue
            for stream, messages in entries:
                rows, errors = process_entries(client, stream, messages, writer, handle)
                total_rows += rows
                total_errors += errors
            streams = discover_streams(client)
            if total_rows and total_rows % 1000 < READ_COUNT:
                print(f"[PROGRESS] {total_rows} rows, {total_errors} errors")

    print(f"Capture complete: {total_rows} rows, {total_errors} errors -> {output_file}")
    return output_file


def main() -> int:
    args = parse_args()
    if args.duration < 0:
        raise SystemExit("--duration must be non-negative")
    try:
        capture(args)
    except redis.RedisError as exc:
        print(f"[ERROR] Redis capture failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
