"""Focused tests for provenance-preserving, segment-safe preprocessing."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

import pytest

from app.ml.contracts import RUN_PROVENANCE_FIELDS

if TYPE_CHECKING:
    import pandas as pd
else:
    pd = pytest.importorskip("pandas")

from ml.scripts import preprocess  # noqa: E402


START = pd.Timestamp("2026-01-01T00:00:00Z")


def raw_frame(offsets: Sequence[float], **columns: object) -> pd.DataFrame:
    values: dict[str, object] = {
        "timestamp": START + pd.to_timedelta(offsets, unit="s"),
        "pipeline_id": "pipeline-a",
        "container_id": "container-a",
        "container_name": "test-container",
        "cpu_usage_pct": 20.0,
        "memory_usage_mb": 100.0,
        "memory_limit_mb": 1024.0,
        "disk_read_bytes": 0,
        "disk_write_bytes": 0,
        "network_rx_bytes": 0,
        "network_tx_bytes": 0,
        "tcp_connections": 1,
        "packet_drops": 0,
        "run_id": "run-a",
        "scenario_id": "test-scenario",
        "instance_id": "instance-a",
    }
    for column, value in columns.items():
        values[column] = value if isinstance(value, list) else [value] * len(offsets)
    return pd.DataFrame(values)


def test_validate_columns_preserves_unique_provenance_columns():
    raw = raw_frame([0], unknown_column="discard")

    validated = preprocess.validate_columns(raw)

    assert validated.columns.is_unique
    assert set(RUN_PROVENANCE_FIELDS).issubset(validated.columns)
    assert validated.loc[0, "run_id"] == "run-a"
    assert validated.loc[0, "scenario_id"] == "test-scenario"
    assert validated.loc[0, "instance_id"] == "instance-a"
    assert "unknown_column" not in validated.columns


def test_validate_columns_does_not_fabricate_legacy_provenance():
    raw = raw_frame([0]).drop(columns=["run_id", "scenario_id", "instance_id"])

    validated = preprocess.validate_columns(raw)

    assert not {"run_id", "scenario_id", "instance_id"}.intersection(validated.columns)
    assert {"pipeline_id", "container_id"}.issubset(validated.columns)


def test_deduplication_keeps_overlapping_runs_and_restart_instances():
    first = raw_frame([0], run_id="run-a", instance_id="instance-1")
    restart = raw_frame([0], run_id="run-a", instance_id="instance-2")
    other_run = raw_frame([0], run_id="run-b", instance_id="instance-1")
    metrics = pd.concat([first, restart, other_run, first.copy()], ignore_index=True)

    deduplicated = preprocess.sort_and_dedup(metrics)

    assert len(deduplicated) == 3
    assert set(deduplicated["run_id"]) == {"run-a", "run-b"}
    assert set(deduplicated["instance_id"]) == {"instance-1", "instance-2"}


@pytest.mark.parametrize(("gap_seconds", "expected_after_gap"), [(10.0, 10.0), (11.0, 0.0)])
def test_missing_values_reset_only_after_gaps_over_ten_seconds(
    gap_seconds: float,
    expected_after_gap: float,
):
    metrics = raw_frame(
        [0, gap_seconds, gap_seconds + 1, gap_seconds + 2, gap_seconds + 3],
        cpu_usage_pct=[10.0, None, None, 30.0, None],
    )

    filled = preprocess.handle_missing_values(metrics)

    assert filled["cpu_usage_pct"].tolist() == [
        10.0,
        expected_after_gap,
        expected_after_gap,
        30.0,
        30.0,
    ]
    assert not {"_segment_group", "_segment"}.intersection(filled.columns)


def test_missing_values_do_not_cross_run_or_instance_boundaries():
    first_instance = raw_frame(
        [0, 5],
        run_id="run-a",
        instance_id="instance-1",
        cpu_usage_pct=[10.0, float("nan")],
    )
    restart = raw_frame(
        [6],
        run_id="run-a",
        instance_id="instance-2",
        cpu_usage_pct=[float("nan")],
    )
    other_run = raw_frame(
        [7],
        run_id="run-b",
        instance_id="instance-1",
        cpu_usage_pct=[float("nan")],
    )
    metrics = pd.concat([first_instance, restart, other_run], ignore_index=True)

    filled = preprocess.handle_missing_values(metrics)

    first_rows = filled.loc[
        (filled["run_id"] == "run-a") & (filled["instance_id"] == "instance-1")
    ]
    restart_row = filled.loc[
        (filled["run_id"] == "run-a") & (filled["instance_id"] == "instance-2")
    ]
    other_row = filled.loc[
        (filled["run_id"] == "run-b") & (filled["instance_id"] == "instance-1")
    ]
    assert first_rows["cpu_usage_pct"].tolist() == [10.0, 10.0]
    assert restart_row["cpu_usage_pct"].iloc[0] == 0.0
    assert other_row["cpu_usage_pct"].iloc[0] == 0.0
