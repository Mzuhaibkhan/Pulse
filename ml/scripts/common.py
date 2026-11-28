"""Import bridge for offline ML scripts.

Scripts under ``ml/scripts`` run with that directory on ``sys.path`` and do not
load the root pytest configuration. Add the backend package root explicitly so
both execution modes use the exact same contract objects.
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ml import contracts as ml_contracts  # noqa: E402


FEATURE_SCHEMA_VERSION = ml_contracts.FEATURE_SCHEMA_VERSION
FEATURE_SPECS = ml_contracts.FEATURE_SPECS
FEATURE_ORDER = ml_contracts.FEATURE_ORDER

WINDOW_POLICY = ml_contracts.WINDOW_POLICY
WARMUP_MIN_HISTORY_SECONDS = ml_contracts.WARMUP_MIN_HISTORY_SECONDS
GAP_POLICY = ml_contracts.GAP_POLICY
TELEMETRY_GAP_RESET_SECONDS = ml_contracts.TELEMETRY_GAP_RESET_SECONDS
COUNTER_RESET_POLICY = ml_contracts.COUNTER_RESET_POLICY

WINDOW_30S_SECONDS = ml_contracts.WINDOW_30S_SECONDS
WINDOW_1M_SECONDS = ml_contracts.WINDOW_1M_SECONDS
WINDOW_5M_SECONDS = ml_contracts.WINDOW_5M_SECONDS

HEALTHY_CLASS_ID = ml_contracts.HEALTHY_CLASS_ID
TRANSIENT_SPIKE_CLASS_ID = ml_contracts.TRANSIENT_SPIKE_CLASS_ID
IMPENDING_CRASH_CLASS_ID = ml_contracts.IMPENDING_CRASH_CLASS_ID
CLASS_LABELS = ml_contracts.CLASS_LABELS
PREDICTION_HORIZON_SECONDS = ml_contracts.PREDICTION_HORIZON_SECONDS
DEFAULT_CONFIDENCE_THRESHOLD = ml_contracts.DEFAULT_CONFIDENCE_THRESHOLD

COUNTER_FIELDS = ml_contracts.COUNTER_FIELDS
RUN_PROVENANCE_FIELDS = ml_contracts.RUN_PROVENANCE_FIELDS
EVENT_FIELDS = ml_contracts.EVENT_FIELDS
CRASH_EVENT_TYPE = ml_contracts.CRASH_EVENT_TYPE
NON_FEATURE_FIELDS = ml_contracts.NON_FEATURE_FIELDS


__all__ = [
    "FEATURE_SCHEMA_VERSION",
    "FEATURE_SPECS",
    "FEATURE_ORDER",
    "WINDOW_POLICY",
    "WARMUP_MIN_HISTORY_SECONDS",
    "GAP_POLICY",
    "TELEMETRY_GAP_RESET_SECONDS",
    "COUNTER_RESET_POLICY",
    "WINDOW_30S_SECONDS",
    "WINDOW_1M_SECONDS",
    "WINDOW_5M_SECONDS",
    "HEALTHY_CLASS_ID",
    "TRANSIENT_SPIKE_CLASS_ID",
    "IMPENDING_CRASH_CLASS_ID",
    "CLASS_LABELS",
    "PREDICTION_HORIZON_SECONDS",
    "DEFAULT_CONFIDENCE_THRESHOLD",
    "COUNTER_FIELDS",
    "RUN_PROVENANCE_FIELDS",
    "EVENT_FIELDS",
    "CRASH_EVENT_TYPE",
    "NON_FEATURE_FIELDS",
    "ml_contracts",
]
