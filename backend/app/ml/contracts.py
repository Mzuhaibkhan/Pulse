"""Shared ML contracts for offline training and live inference.

This module is deliberately dependency-free. Importing it must not initialize
backend settings or require database/Redis configuration.
"""

from dataclasses import dataclass
from typing import Final


FEATURE_SCHEMA_VERSION: Final = 2

# Temporal policy shared by offline and live feature engineering.
WINDOW_POLICY: Final = "past_only_elapsed_time"
WARMUP_MIN_HISTORY_SECONDS: Final = 60.0
GAP_POLICY: Final = "segment_and_reset_history"
TELEMETRY_GAP_RESET_SECONDS: Final = 10.0
COUNTER_RESET_POLICY: Final = "zero_first_post_reset_rate"

WINDOW_30S_SECONDS: Final = 30.0
WINDOW_1M_SECONDS: Final = 60.0
WINDOW_5M_SECONDS: Final = 300.0

# Prediction semantics retained from the existing three-state classifier.
HEALTHY_CLASS_ID: Final = 0
TRANSIENT_SPIKE_CLASS_ID: Final = 1
IMPENDING_CRASH_CLASS_ID: Final = 2
CLASS_LABELS: Final = {
    HEALTHY_CLASS_ID: "HEALTHY",
    TRANSIENT_SPIKE_CLASS_ID: "TRANSIENT_SPIKE",
    IMPENDING_CRASH_CLASS_ID: "IMPENDING_CRASH",
}
PREDICTION_HORIZON_SECONDS: Final = 180.0
DEFAULT_CONFIDENCE_THRESHOLD: Final = 0.70


@dataclass(frozen=True)
class FeatureSpec:
    """Definition of one model input feature.

    ``window_seconds == 0`` denotes an instantaneous/current value. All other
    windows are trailing, elapsed-time windows ending at the observation time.
    """

    name: str
    unit: str
    window_seconds: float
    description: str


# Order is part of the model contract. Do not reorder without a schema version.
FEATURE_SPECS: Final = (
    FeatureSpec("cpu_current", "percent", 0.0, "Current container CPU usage"),
    FeatureSpec("cpu_1m_avg", "percent", WINDOW_1M_SECONDS, "Mean CPU over one minute"),
    FeatureSpec("cpu_5m_avg", "percent", WINDOW_5M_SECONDS, "Mean CPU over five minutes"),
    FeatureSpec("cpu_1m_std", "percentage_points", WINDOW_1M_SECONDS, "CPU volatility over one minute"),
    FeatureSpec("cpu_1m_max", "percent", WINDOW_1M_SECONDS, "Peak CPU over one minute"),
    FeatureSpec("cpu_trend_1m_pct_per_min", "percentage_points_per_minute", WINDOW_1M_SECONDS, "CPU slope over one minute"),
    FeatureSpec("memory_utilization_pct", "percent", 0.0, "Current memory usage relative to limit"),
    FeatureSpec("memory_limit_known", "boolean_as_float", 0.0, "Whether a usable memory limit exists"),
    FeatureSpec("mem_30s_delta_mb", "MB", WINDOW_30S_SECONDS, "Memory change over thirty seconds"),
    FeatureSpec("mem_30s_delta_pct", "percentage_points", WINDOW_30S_SECONDS, "Memory utilization change over thirty seconds"),
    FeatureSpec("mem_5m_slope_mb_per_min", "MB_per_minute", WINDOW_5M_SECONDS, "Memory slope over five minutes"),
    FeatureSpec("net_rx_rate_1m_avg_bps", "bytes_per_second", WINDOW_1M_SECONDS, "Mean network receive rate over one minute"),
    FeatureSpec("net_rx_rate_1m_std_bps", "bytes_per_second", WINDOW_1M_SECONDS, "Network receive-rate volatility over one minute"),
    FeatureSpec("net_tx_rate_1m_avg_bps", "bytes_per_second", WINDOW_1M_SECONDS, "Mean network transmit rate over one minute"),
    FeatureSpec("packet_drop_rate_1m", "events_per_second", WINDOW_1M_SECONDS, "Mean packet-drop rate over one minute"),
    FeatureSpec("disk_io_rate_1m_bps", "bytes_per_second", WINDOW_1M_SECONDS, "Combined disk read/write rate over one minute"),
    FeatureSpec("pids_delta_5m", "processes", WINDOW_5M_SECONDS, "Process-count change over five minutes"),
)
FEATURE_ORDER: Final = tuple(spec.name for spec in FEATURE_SPECS)

# Raw cumulative counters that require delta/time conversion before use.
COUNTER_FIELDS: Final = (
    "disk_read_bytes",
    "disk_write_bytes",
    "network_rx_bytes",
    "network_tx_bytes",
    "packet_drops",
)

# Provenance required to keep runs, containers, and restarts isolated.
RUN_PROVENANCE_FIELDS: Final = (
    "run_id",
    "scenario_id",
    "pipeline_id",
    "container_id",
    "instance_id",
)
EVENT_FIELDS: Final = (
    "event_id",
    "run_id",
    "pipeline_id",
    "container_id",
    "instance_id",
    "event_time",
    "event_type",
    "source",
)
CRASH_EVENT_TYPE: Final = "crash"

# These fields must never be selected as model inputs.
NON_FEATURE_FIELDS: Final = (
    "timestamp",
    "pipeline_id",
    "container_id",
    "container_name",
    "run_id",
    "scenario_id",
    "instance_id",
    "event_id",
    "event_time",
    "event_type",
    "source",
    "latent_state",
    "system_state",
    "is_gap",
    "is_crash",
)
