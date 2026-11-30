"""Replay parity test: offline (training) vs live (inference) v2 features.

Feeds the exact same recorded synthetic run through both feature engines and
asserts every eligible feature vector matches within ``atol=1e-4``. Also
verifies the two paths agree on WHICH rows are eligible (warm-up + gap rules),
so training-time features faithfully reproduce runtime behaviour.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

# Make the offline ml/scripts modules importable.
_ML_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "ml", "scripts")
if _ML_SCRIPTS not in sys.path:
    sys.path.insert(0, os.path.abspath(_ML_SCRIPTS))

pytest.importorskip("pandas")

import feature_engineer as offline_fe  # noqa: E402
from generate_synthetic_data import generate_run  # noqa: E402

from app.api.schemas import MetricData, MetricPayload  # noqa: E402
from app.ingestion.feature_engine import FeatureEngine  # noqa: E402
from app.ml import feature_math  # noqa: E402
from app.ml.contracts import (  # noqa: E402
    TELEMETRY_GAP_RESET_SECONDS,
    WARMUP_MIN_HISTORY_SECONDS,
)

ATOL = 1e-4
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _clean_single_run(df: pd.DataFrame) -> pd.DataFrame:
    """Deduplicate and sort one run's rows chronologically (preprocess-lite)."""
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.drop_duplicates(subset=["timestamp"]).reset_index(drop=True)
    return df.sort_values("timestamp").reset_index(drop=True)


def _eligible_mask(df: pd.DataFrame) -> np.ndarray:
    """Rows that have >= 2 samples and >= 60s of history within their segment."""
    ts = df["timestamp"].astype("int64").to_numpy(dtype=np.float64) / 1e9
    n = len(ts)
    segment_first = np.empty(n, dtype=np.float64)
    segment_start_index = np.empty(n, dtype=np.int64)

    seg_first = ts[0]
    seg_start = 0
    for i in range(n):
        if i > 0 and (ts[i] - ts[i - 1]) > TELEMETRY_GAP_RESET_SECONDS:
            seg_first = ts[i]
            seg_start = i
        segment_first[i] = seg_first
        segment_start_index[i] = seg_start

    samples_in_segment = np.arange(n) - segment_start_index + 1
    elapsed = ts - segment_first
    return (samples_in_segment >= 2) & (elapsed >= WARMUP_MIN_HISTORY_SECONDS)


def _row_to_payload(row: pd.Series) -> MetricPayload:
    """Build a live MetricPayload mirroring one recorded offline row."""
    return MetricPayload(
        pipeline_id=str(row["pipeline_id"]),
        container_id=str(row["container_id"]),
        container_name=str(row.get("container_name", "c")),
        timestamp=row["timestamp"].to_pydatetime(),
        agent_version="2.0.0",
        host_hostname="test-host",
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


def _run_parity_for_scenario(scenario_id: str, seed: int) -> None:
    df, _crash = generate_run(scenario_id, 1, seed, START, variant="standard")
    cleaned = _clean_single_run(df)
    assert len(cleaned) > 40, f"{scenario_id}: run too short to test parity"

    # ── Offline path ──
    offline = offline_fe.compute_features_for_group(cleaned)
    eligible = _eligible_mask(offline)
    assert eligible.sum() > 0, f"{scenario_id}: no eligible offline rows"

    # ── Live path ──
    engine = FeatureEngine()
    live_vectors: dict[int, object] = {}
    for pos, row in offline.iterrows():
        fv = engine.ingest(_row_to_payload(row))
        if fv is not None:
            live_vectors[pos] = fv

    # Eligibility must match exactly — same warm-up and gap semantics.
    live_eligible = set(live_vectors.keys())
    offline_eligible = set(np.where(eligible)[0].tolist())
    assert live_eligible == offline_eligible, (
        f"{scenario_id}: eligibility mismatch "
        f"(live_only={sorted(live_eligible - offline_eligible)}, "
        f"offline_only={sorted(offline_eligible - live_eligible)})"
    )

    # ── Per-feature parity for every eligible row ──
    for name in feature_math.FEATURE_NAMES:
        offline_vals = offline.loc[sorted(offline_eligible), name].to_numpy(dtype=np.float64)
        live_vals = np.array(
            [getattr(live_vectors[pos], name) for pos in sorted(offline_eligible)],
            dtype=np.float64,
        )
        np.testing.assert_allclose(
            live_vals,
            offline_vals,
            atol=ATOL,
            rtol=0.0,
            err_msg=f"{scenario_id}: feature '{name}' offline/live mismatch",
        )


@pytest.mark.parametrize(
    "scenario_id,seed",
    [
        ("steady_healthy", 42),
        ("cpu_saturation_crash", 7),
        ("low_cpu_memory_leak_crash", 13),
        ("noisy_gapped_counter_reset_mixed", 21),
    ],
)
def test_offline_and_live_features_match(scenario_id: str, seed: int) -> None:
    _run_parity_for_scenario(scenario_id, seed)
