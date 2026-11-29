"""Focused tests for run-scoped labels, warm-up, and right-censoring."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

import pytest

from app.ml.contracts import CRASH_EVENT_TYPE, EVENT_FIELDS, RUN_PROVENANCE_FIELDS

if TYPE_CHECKING:
    import pandas as pd
else:
    pd = pytest.importorskip("pandas")

from ml.scripts import generate_synthetic_data as generator  # noqa: E402
from ml.scripts import label_data, preprocess  # noqa: E402


START = pd.Timestamp("2026-01-01T00:00:00Z")
SCOPED_KEYS = ("run_id", "pipeline_id", "container_id", "instance_id")


def telemetry(
    offsets: Sequence[float],
    *,
    run_id: str = "run-a",
    pipeline_id: str = "pipeline-a",
    container_id: str = "container-a",
    instance_id: str = "instance-a",
    cpu: float = 20.0,
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "timestamp": START + pd.to_timedelta(offsets, unit="s"),
            "run_id": run_id,
            "scenario_id": "test-scenario",
            "pipeline_id": pipeline_id,
            "container_id": container_id,
            "instance_id": instance_id,
            "cpu_usage_pct": cpu,
        }
    )


def crash_event(group: pd.DataFrame, offset: float) -> dict[str, object]:
    first = group.iloc[0]
    return {
        "event_id": f"event-{first['run_id']}-{first['instance_id']}-{offset}",
        "run_id": first["run_id"],
        "pipeline_id": first["pipeline_id"],
        "container_id": first["container_id"],
        "instance_id": first["instance_id"],
        "event_time": (START + pd.Timedelta(seconds=offset)).isoformat(),
        "event_type": CRASH_EVENT_TYPE,
        "source": "synthetic-generator",
    }


def event_frame(*events: dict[str, object]) -> pd.DataFrame:
    return pd.DataFrame(list(events), columns=EVENT_FIELDS)


def offsets_from_start(frame: pd.DataFrame) -> list[float]:
    return (frame["timestamp"] - START).dt.total_seconds().tolist()


def test_crash_labels_match_the_full_run_pipeline_container_instance_scope():
    offsets = list(range(0, 601, 5))
    matching = telemetry(offsets, cpu=95.0)
    other_groups = [
        telemetry(offsets, run_id="run-b", cpu=95.0),
        telemetry(offsets, pipeline_id="pipeline-b", cpu=95.0),
        telemetry(offsets, container_id="container-b", cpu=95.0),
        telemetry(offsets, instance_id="instance-b", cpu=95.0),
    ]
    metrics = pd.concat([matching, *other_groups], ignore_index=True)

    labeled = label_data.apply_labels(metrics, event_frame(crash_event(matching, 300)))

    matching_mask = pd.Series(True, index=labeled.index)
    for column in SCOPED_KEYS:
        matching_mask &= labeled[column].eq(matching.iloc[0][column])
    matching_rows = labeled.loc[matching_mask]
    other_rows = labeled.loc[~matching_mask]
    assert offsets_from_start(matching_rows.loc[matching_rows["system_state"] == 2]) == list(
        range(120, 300, 5)
    )
    assert not (other_rows["system_state"] == 2).any()
    assert (other_rows["system_state"] == 1).any()


def test_crash_labels_take_priority_over_transient_cpu_labels():
    metrics = telemetry(list(range(0, 301, 5)), cpu=95.0)

    labeled = label_data.apply_labels(metrics, event_frame(crash_event(metrics, 300)))

    by_offset = dict(zip(offsets_from_start(labeled), labeled["system_state"]))
    assert by_offset[60.0] == 1
    assert by_offset[120.0] == 2
    assert by_offset[180.0] == 2
    assert by_offset[240.0] == 2
    assert 300.0 not in by_offset


def test_warmup_and_post_crash_rows_are_excluded_at_exact_boundaries():
    offsets = sorted(set(range(0, 306, 5)) | {59, 119, 299, 301})
    metrics = telemetry(offsets)

    labeled = label_data.apply_labels(metrics, event_frame(crash_event(metrics, 300)))

    expected = [offset for offset in offsets if 60 <= offset < 300]
    assert offsets_from_start(labeled) == expected
    assert 59.0 not in expected
    assert 60.0 in expected
    assert 300.0 not in expected
    assert labeled.loc[
        labeled["timestamp"] == START + pd.Timedelta(seconds=299), "system_state"
    ].iloc[0] == 2


def test_non_crash_runs_exclude_the_final_three_minutes():
    offsets = sorted(set(range(0, 601, 5)) | {419, 420})
    metrics = telemetry(offsets)

    labeled = label_data.apply_labels(metrics, event_frame())

    retained_offsets = offsets_from_start(labeled)
    assert retained_offsets[0] == 60.0
    assert retained_offsets[-1] == 419.0
    assert 420.0 not in retained_offsets
    assert (labeled["system_state"] == 0).all()


def test_gaps_greater_than_ten_seconds_reset_warmup_history():
    offsets = [*range(0, 121, 5), *range(131, 192, 10), 500]
    metrics = telemetry(offsets)

    labeled = label_data.apply_labels(metrics, event_frame())

    assert offsets_from_start(labeled) == [*range(60, 121, 5), 191.0]


def test_gaps_of_exactly_ten_seconds_do_not_reset_warmup_history():
    offsets = [*range(0, 121, 5), *range(130, 191, 10), 500]
    metrics = telemetry(offsets)

    labeled = label_data.apply_labels(metrics, event_frame())

    retained_offsets = offsets_from_start(labeled)
    assert retained_offsets[0] == 60.0
    assert 130.0 in retained_offsets


def test_restart_instances_do_not_share_warmup_history():
    first_instance = telemetry(
        list(range(0, 301, 5)),
        run_id="run-restart",
        instance_id="instance-1",
    )
    second_instance = telemetry(
        list(range(301, 601, 5)),
        run_id="run-restart",
        instance_id="instance-2",
    )
    metrics = pd.concat([first_instance, second_instance], ignore_index=True)

    labeled = label_data.apply_labels(metrics, event_frame())

    first_offsets = offsets_from_start(labeled.loc[labeled["instance_id"] == "instance-1"])
    second_offsets = offsets_from_start(labeled.loc[labeled["instance_id"] == "instance-2"])
    assert first_offsets == list(range(60, 120, 5))
    assert second_offsets == list(range(361, 416, 5))


def test_legacy_timestamps_are_rejected_for_multiple_groups():
    metrics = pd.concat(
        [telemetry([0, 60, 300]), telemetry([0, 60, 300], run_id="run-b")],
        ignore_index=True,
    )

    with pytest.raises(ValueError, match="multiple groups"):
        label_data.apply_labels(metrics, [START + pd.Timedelta(seconds=300)])


def test_legacy_timestamps_remain_supported_for_one_legacy_group():
    metrics = telemetry(list(range(0, 301, 5))).drop(
        columns=["run_id", "scenario_id", "instance_id"]
    )

    labeled = label_data.apply_labels(metrics, [START + pd.Timedelta(seconds=300)])

    assert offsets_from_start(labeled) == list(range(60, 300, 5))
    crash_rows = labeled.loc[labeled["system_state"] == 2]
    assert offsets_from_start(crash_rows) == list(range(120, 300, 5))


def test_unknown_scoped_crash_events_are_rejected():
    metrics = telemetry([0, 60, 120, 300])
    event = crash_event(metrics, 300)
    event["instance_id"] = "unknown-instance"

    with pytest.raises(ValueError, match="do not match"):
        label_data.apply_labels(metrics, event_frame(event))


def test_generated_benchmark_preserves_scope_through_preprocessing_and_labeling():
    metrics, events = generator.generate_benchmark(
        master_seed=73,
        runs_per_scenario=1,
        oos_runs_per_scenario=1,
    )
    cleaned = preprocess.validate_columns(metrics.copy())
    cleaned = preprocess.parse_timestamps(cleaned)
    cleaned = preprocess.sort_and_dedup(cleaned)
    cleaned = preprocess.handle_missing_values(cleaned)
    cleaned = preprocess.cast_types(cleaned)

    labeled = label_data.apply_labels(cleaned, events)

    assert set(RUN_PROVENANCE_FIELDS).issubset(labeled.columns)
    expected_crash_keys = set(events.loc[:, list(SCOPED_KEYS)].itertuples(index=False, name=None))
    actual_crash_keys = set(
        labeled.loc[
            labeled["system_state"] == 2, list(SCOPED_KEYS)
        ].itertuples(index=False, name=None)
    )
    assert actual_crash_keys == expected_crash_keys
    for event in events.itertuples(index=False):
        crash_rows = labeled.loc[labeled["run_id"] == event.run_id]
        assert not crash_rows.empty
        assert (crash_rows["timestamp"] < event.event_time).all()
