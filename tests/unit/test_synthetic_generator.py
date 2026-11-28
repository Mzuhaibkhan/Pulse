"""Focused tests for the run-based synthetic ML benchmark."""

from pathlib import Path

import pytest

from app.ml.contracts import COUNTER_FIELDS, EVENT_FIELDS, RUN_PROVENANCE_FIELDS

pd = pytest.importorskip("pandas")

from ml.scripts import generate_synthetic_data as generator  # noqa: E402


@pytest.fixture(scope="module")
def benchmark():
    return generator.generate_benchmark(
        master_seed=123,
        runs_per_scenario=2,
        oos_runs_per_scenario=1,
    )


def test_run_provenance_is_complete_and_isolated(benchmark):
    metrics, events = benchmark

    assert set(metrics["scenario_id"]) == set(generator.SCENARIO_FAMILIES)
    assert len(generator.SCENARIO_FAMILIES) == 10
    assert metrics["run_id"].nunique() == 30
    assert not metrics[list(RUN_PROVENANCE_FIELDS)].isna().any().any()

    identity_columns = ["scenario_id", "pipeline_id", "container_id", "instance_id"]
    identities = metrics.groupby("run_id")[identity_columns].nunique(dropna=False)
    assert (identities == 1).all().all()

    run_identities = metrics.groupby("run_id")[["container_id", "instance_id"]].first()
    assert run_identities["container_id"].is_unique
    assert run_identities["instance_id"].is_unique

    standard_runs = metrics.loc[metrics["run_id"].str.startswith("standard-"), "run_id"].nunique()
    oos_runs = metrics.loc[metrics["run_id"].str.startswith("oos-"), "run_id"].nunique()
    assert standard_runs == 20
    assert oos_runs == 10
    assert set(events["run_id"]).issubset(set(metrics["run_id"]))


def test_crash_events_align_with_the_matching_run_and_instance(benchmark):
    metrics, events = benchmark

    assert tuple(events.columns) == EVENT_FIELDS
    assert events["event_id"].is_unique
    assert set(events["event_type"]) == {generator.CRASH_EVENT_TYPE}

    crash_runs = set(
        metrics.loc[metrics["scenario_id"].isin(generator.CRASH_SCENARIOS), "run_id"]
    )
    assert set(events["run_id"]) == crash_runs
    assert len(events) == len(crash_runs)

    for event in events.itertuples(index=False):
        run = metrics.loc[metrics["run_id"] == event.run_id]
        assert event.pipeline_id == run["pipeline_id"].iloc[0]
        assert event.container_id == run["container_id"].iloc[0]
        assert event.instance_id == run["instance_id"].iloc[0]
        assert pd.Timestamp(event.event_time) == pd.to_datetime(run["timestamp"], utc=True).max()


def test_events_and_legacy_crash_file_are_written_consistently(benchmark, tmp_path: Path):
    metrics, events = benchmark
    paths = generator.write_benchmark(metrics, events, tmp_path)

    written_events = pd.read_csv(paths["events"], dtype=str)
    pd.testing.assert_frame_equal(written_events, events.astype(str), check_dtype=False)

    legacy_times = [
        pd.Timestamp(line)
        for line in paths["legacy_crashes"].read_text(encoding="utf-8").splitlines()
    ]
    expected_times = sorted(pd.Timestamp(value) for value in events["event_time"])
    assert legacy_times == expected_times
    assert paths["metrics"].name == "container_metrics_raw.csv"


def test_generation_is_deterministic_and_seed_sensitive(tmp_path: Path):
    first_metrics, first_events = generator.generate_benchmark(
        master_seed=17,
        runs_per_scenario=1,
        oos_runs_per_scenario=1,
    )
    second_metrics, second_events = generator.generate_benchmark(
        master_seed=17,
        runs_per_scenario=1,
        oos_runs_per_scenario=1,
    )
    different_metrics, _ = generator.generate_benchmark(
        master_seed=18,
        runs_per_scenario=1,
        oos_runs_per_scenario=1,
    )

    pd.testing.assert_frame_equal(first_metrics, second_metrics)
    pd.testing.assert_frame_equal(first_events, second_events)
    assert not first_metrics.equals(different_metrics)

    first_paths = generator.write_benchmark(first_metrics, first_events, tmp_path / "first")
    second_paths = generator.write_benchmark(second_metrics, second_events, tmp_path / "second")
    for name in first_paths:
        assert first_paths[name].read_bytes() == second_paths[name].read_bytes()


def test_individual_run_rng_is_independent_of_call_order():
    start = generator.DEFAULT_START_TIME
    first, first_crash = generator.generate_run("steady_healthy", 1, 55, start)

    generator.generate_run("cpu_saturation_crash", 1, 55, start)
    repeated, repeated_crash = generator.generate_run("steady_healthy", 1, 55, start)

    pd.testing.assert_frame_equal(first, repeated)
    assert first_crash is None
    assert repeated_crash is None


def test_mixed_run_has_gaps_duplicates_disorder_and_counter_resets():
    metrics, crash_time = generator.generate_run(
        "noisy_gapped_counter_reset_mixed",
        1,
        91,
        generator.DEFAULT_START_TIME,
    )
    assert crash_time is None
    assert metrics.duplicated(["run_id", "timestamp"]).any()
    assert not metrics["timestamp"].is_monotonic_increasing

    timestamps = pd.to_datetime(metrics["timestamp"], utc=True).drop_duplicates().sort_values()
    assert (timestamps.diff().dt.total_seconds().dropna() > 10).any()

    for field in COUNTER_FIELDS:
        deltas = metrics.assign(_timestamp=pd.to_datetime(metrics["timestamp"], utc=True))
        deltas = deltas.drop_duplicates("_timestamp").sort_values("_timestamp")[field].diff().dropna()
        assert (deltas < 0).any(), f"{field} never reset"
        assert (deltas >= 0).mean() > 0.90, f"{field} is not predominantly cumulative"


def test_legacy_samples_option_remains_accepted():
    args = generator.parse_args(
        [
            "--samples",
            "5000",
            "--runs-per-scenario",
            "2",
            "--oos-runs-per-scenario",
            "1",
        ]
    )
    assert args.samples == 5000
    assert args.runs_per_scenario == 2
    assert args.oos_runs_per_scenario == 1
