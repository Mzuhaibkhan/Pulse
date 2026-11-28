"""Contract tests for the Pulse ML training/inference boundary."""

from app.ml import contracts
from ml.scripts import common


EXPECTED_FEATURE_ORDER = (
    "cpu_current",
    "cpu_1m_avg",
    "cpu_5m_avg",
    "cpu_1m_std",
    "cpu_1m_max",
    "cpu_trend_1m_pct_per_min",
    "memory_utilization_pct",
    "memory_limit_known",
    "mem_30s_delta_mb",
    "mem_30s_delta_pct",
    "mem_5m_slope_mb_per_min",
    "net_rx_rate_1m_avg_bps",
    "net_rx_rate_1m_std_bps",
    "net_tx_rate_1m_avg_bps",
    "packet_drop_rate_1m",
    "disk_io_rate_1m_bps",
    "pids_delta_5m",
)

EXPECTED_FEATURE_POLICY = {
    "cpu_current": ("percent", 0.0),
    "cpu_1m_avg": ("percent", 60.0),
    "cpu_5m_avg": ("percent", 300.0),
    "cpu_1m_std": ("percentage_points", 60.0),
    "cpu_1m_max": ("percent", 60.0),
    "cpu_trend_1m_pct_per_min": ("percentage_points_per_minute", 60.0),
    "memory_utilization_pct": ("percent", 0.0),
    "memory_limit_known": ("boolean_as_float", 0.0),
    "mem_30s_delta_mb": ("MB", 30.0),
    "mem_30s_delta_pct": ("percentage_points", 30.0),
    "mem_5m_slope_mb_per_min": ("MB_per_minute", 300.0),
    "net_rx_rate_1m_avg_bps": ("bytes_per_second", 60.0),
    "net_rx_rate_1m_std_bps": ("bytes_per_second", 60.0),
    "net_tx_rate_1m_avg_bps": ("bytes_per_second", 60.0),
    "packet_drop_rate_1m": ("events_per_second", 60.0),
    "disk_io_rate_1m_bps": ("bytes_per_second", 60.0),
    "pids_delta_5m": ("processes", 300.0),
}


def test_feature_schema_version_is_v2():
    assert contracts.FEATURE_SCHEMA_VERSION == 2


def test_feature_order_is_explicit_and_stable():
    assert contracts.FEATURE_ORDER == EXPECTED_FEATURE_ORDER
    assert tuple(spec.name for spec in contracts.FEATURE_SPECS) == EXPECTED_FEATURE_ORDER


def test_feature_specs_are_unique_and_within_history_window():
    names = [spec.name for spec in contracts.FEATURE_SPECS]
    assert len(names) == len(set(names))
    assert all(spec.window_seconds <= contracts.WINDOW_5M_SECONDS for spec in contracts.FEATURE_SPECS)
    assert all(spec.window_seconds >= 0 for spec in contracts.FEATURE_SPECS)


def test_feature_units_and_windows_match_contract():
    actual = {
        spec.name: (spec.unit, spec.window_seconds)
        for spec in contracts.FEATURE_SPECS
    }
    assert actual == EXPECTED_FEATURE_POLICY


def test_temporal_feature_policy_is_explicit():
    assert contracts.WINDOW_POLICY == "past_only_elapsed_time"
    assert contracts.WARMUP_MIN_HISTORY_SECONDS == 60.0
    assert contracts.GAP_POLICY == "segment_and_reset_history"
    assert contracts.TELEMETRY_GAP_RESET_SECONDS == 10.0
    assert contracts.COUNTER_RESET_POLICY == "zero_first_post_reset_rate"


def test_class_ids_labels_and_prediction_horizon_are_stable():
    assert contracts.CLASS_LABELS == {
        0: "HEALTHY",
        1: "TRANSIENT_SPIKE",
        2: "IMPENDING_CRASH",
    }
    assert contracts.PREDICTION_HORIZON_SECONDS == 180.0
    assert contracts.DEFAULT_CONFIDENCE_THRESHOLD == 0.70


def test_run_and_event_provenance_fields_are_complete():
    assert contracts.RUN_PROVENANCE_FIELDS == (
        "run_id",
        "scenario_id",
        "pipeline_id",
        "container_id",
        "instance_id",
    )
    assert contracts.EVENT_FIELDS == (
        "event_id",
        "run_id",
        "pipeline_id",
        "container_id",
        "instance_id",
        "event_time",
        "event_type",
        "source",
    )
    assert contracts.CRASH_EVENT_TYPE == "crash"


def test_provenance_and_labels_are_excluded_from_features():
    assert set(contracts.FEATURE_ORDER).isdisjoint(contracts.NON_FEATURE_FIELDS)
    assert set(contracts.RUN_PROVENANCE_FIELDS).issubset(contracts.NON_FEATURE_FIELDS)
    assert {"timestamp", "latent_state", "system_state", "is_gap", "is_crash"}.issubset(
        contracts.NON_FEATURE_FIELDS
    )


def test_offline_bridge_reuses_backend_contract_objects():
    assert common.ml_contracts is contracts
    assert common.FEATURE_ORDER is contracts.FEATURE_ORDER
    assert common.FEATURE_SPECS is contracts.FEATURE_SPECS
    assert common.FEATURE_SCHEMA_VERSION == contracts.FEATURE_SCHEMA_VERSION
