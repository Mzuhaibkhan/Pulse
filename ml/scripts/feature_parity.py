"""Build the offline/live v2 feature replay report used by release gates."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Keep direct execution working without requiring PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.api.schemas import MetricData, MetricPayload  # noqa: E402
from app.ingestion.feature_engine import FeatureEngine  # noqa: E402
from app.ml.contracts import (  # noqa: E402
    FEATURE_ORDER,
    TELEMETRY_GAP_RESET_SECONDS,
    WARMUP_MIN_HISTORY_SECONDS,
)

if __package__:
    from .feature_engineer import compute_features_for_group
else:  # Support direct execution from ml/scripts/.
    from feature_engineer import compute_features_for_group  # noqa: E402


def _payload(row: pd.Series) -> MetricPayload:
    return MetricPayload(
        pipeline_id=str(row["pipeline_id"]),
        container_id=str(row["container_id"]),
        container_name=str(row.get("container_name", "container")),
        timestamp=pd.Timestamp(row["timestamp"]).to_pydatetime(),
        agent_version="2.0.0",
        host_hostname="parity-replay",
        collection_duration_ms=1,
        metrics=MetricData(
            cpu_usage_pct=float(row["cpu_usage_pct"]),
            memory_usage_mb=float(row["memory_usage_mb"]),
            memory_limit_mb=float(row["memory_limit_mb"]),
            memory_usage_pct=float(row.get("memory_usage_pct", 0.0)),
            disk_read_bytes=int(row["disk_read_bytes"]),
            disk_write_bytes=int(row["disk_write_bytes"]),
            network_rx_bytes=int(row["network_rx_bytes"]),
            network_tx_bytes=int(row["network_tx_bytes"]),
            tcp_connections=int(row.get("tcp_connections", 0)),
            packet_drops=int(row["packet_drops"]),
            pids_current=int(row.get("pids_current", 0)),
        ),
    )


def build_parity_report(data_path: Path) -> dict[str, object]:
    """Replay one run per scenario through both feature implementations."""
    frame = pd.read_csv(data_path)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    if "scenario_id" in frame.columns:
        run_ids = frame.groupby("scenario_id", sort=True)["run_id"].first().tolist()
    else:
        run_ids = frame["run_id"].drop_duplicates().head(1).tolist()

    max_error = 0.0
    rows_compared = 0
    eligibility_mismatches = 0
    all_finite = True
    scenarios = 0
    for run_id in run_ids:
        run = frame[frame["run_id"] == run_id].sort_values("timestamp")
        run = run.drop_duplicates(subset=["timestamp"]).reset_index(drop=True)
        offline = compute_features_for_group(run)
        offline_by_time = offline.set_index("timestamp")
        engine = FeatureEngine()
        live_times: set[pd.Timestamp] = set()
        for row in run.itertuples(index=False):
            vector = engine.ingest(_payload(pd.Series(row._asdict())))
            if vector is None:
                continue
            timestamp = pd.Timestamp(row.timestamp)
            live_times.add(timestamp)
            expected = offline_by_time.loc[timestamp, list(FEATURE_ORDER)].to_numpy(dtype=float)
            actual = np.asarray([getattr(vector, name) for name in FEATURE_ORDER], dtype=float)
            all_finite = all_finite and bool(np.isfinite(expected).all() and np.isfinite(actual).all())
            max_error = max(max_error, float(np.max(np.abs(expected - actual))))
            rows_compared += 1

        # Offline vectors are eligible once they have two samples and 60s of
        # history in the current gap segment. Reconstruct that eligibility from
        # the shared output rather than assuming every row is comparable.
        seconds = run["timestamp"].astype("int64").to_numpy(dtype=np.float64) / 1e9
        gaps = np.diff(seconds) > TELEMETRY_GAP_RESET_SECONDS
        segment_starts = np.maximum.accumulate(np.where(np.r_[True, gaps], np.arange(len(run)), 0))
        eligible = (np.arange(len(run)) - segment_starts + 1 >= 2) & (
            seconds - seconds[segment_starts] >= WARMUP_MIN_HISTORY_SECONDS
        )
        offline_times = set(run.loc[eligible, "timestamp"])
        eligibility_mismatches += len(live_times.symmetric_difference(offline_times))
        scenarios += 1

    passed = (
        scenarios > 0
        and rows_compared > 0
        and all_finite
        and eligibility_mismatches == 0
        and max_error <= 1e-4
    )
    return {
        "passed": passed,
        "all_finite": all_finite,
        "max_abs_error": max_error,
        "rows_compared": rows_compared,
        "eligibility_mismatches": eligibility_mismatches,
        "scenarios": scenarios,
        "atol": 1e-4,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay offline and live v2 features")
    parser.add_argument("--input", default="data/processed/metrics_featured.csv")
    parser.add_argument("--output", default="reports/feature_parity.json")
    args = parser.parse_args()
    report = build_parity_report(Path(args.input))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
