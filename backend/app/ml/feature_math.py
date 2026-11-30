"""Shared, dependency-light v2 feature mathematics.

This module is the single source of truth for the 17 time-aware features that
make up ``ml.contracts.FEATURE_ORDER``. It is imported by BOTH the offline
training pipeline (``ml/scripts/feature_engineer.py``) and the live inference
engine (``app/ingestion/feature_engine.py``) so that the two paths are
bit-for-bit identical and a replayed run produces matching feature vectors.

Design contract:
  * Windows are computed from ELAPSED TIME, never row count.
  * Every window is trailing and uses only the current and past observations.
  * Cumulative counters are converted to per-second rates; a counter reset
    (negative delta) yields a rate of ``0.0`` for that interval
    (``ml.contracts.COUNTER_RESET_POLICY == "zero_first_post_reset_rate"``).
  * No silent zero-defaults for an unknown memory limit — the boolean-as-float
    ``memory_limit_known`` feature carries that signal explicitly.

Only NumPy is required. Importing this module must not initialise settings,
databases, or Redis.
"""

from __future__ import annotations

import numpy as np

# ── Ring-buffer / window column layout (positional — shared by both paths) ──
IDX_TS = 0
IDX_CPU = 1
IDX_MEM_MB = 2
IDX_MEM_LIMIT = 3
IDX_MEM_PCT = 4
IDX_NET_RX = 5
IDX_NET_TX = 6
IDX_DISK_RD = 7
IDX_DISK_WR = 8
IDX_PKT_DROP = 9
IDX_PIDS = 10

# Ordered column names. Index must match the IDX_* constants above.
BUFFER_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "cpu_usage_pct",
    "memory_usage_mb",
    "memory_limit_mb",
    "memory_usage_pct",
    "network_rx_bytes",
    "network_tx_bytes",
    "disk_read_bytes",
    "disk_write_bytes",
    "packet_drops",
    "pids_current",
)

N_BUFFER_COLUMNS: int = len(BUFFER_COLUMNS)

# Window lengths in seconds (kept local so this module stays dependency-light,
# but mirrored from ml.contracts).
WINDOW_30S_SECONDS = 30.0
WINDOW_1M_SECONDS = 60.0
WINDOW_5M_SECONDS = 300.0

FEATURE_NAMES: tuple[str, ...] = (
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


# ── Window slicing ─────────────────────────────────────────────────────────

def slice_time_window(
    data: np.ndarray,
    current_ts: float,
    window_seconds: float,
) -> np.ndarray:
    """Return rows whose timestamp falls in ``(current_ts - W, current_ts]``.

    ``data`` must be sorted chronologically (oldest first). The selection is
    inclusive of the trailing boundary and uses elapsed time, so it is robust
    to irregular sampling cadence.
    """
    if data.size == 0:
        return data
    ts = data[:, IDX_TS]
    mask = (ts <= current_ts) & ((current_ts - ts) <= window_seconds)
    return data[mask]


# ── Primitive aggregations ─────────────────────────────────────────────────

def _mean(values: np.ndarray) -> float:
    return float(np.mean(values)) if values.size else 0.0


def _std(values: np.ndarray) -> float:
    return float(np.std(values, ddof=1)) if values.size > 1 else 0.0


def _max(values: np.ndarray) -> float:
    return float(np.max(values)) if values.size else 0.0


def _delta(data: np.ndarray, col: int) -> float:
    """Newest-minus-oldest of a column within a (already sliced) window."""
    if data.shape[0] == 0:
        return 0.0
    return float(data[-1, col] - data[0, col])


def _delta_series(values: np.ndarray) -> float:
    if values.size == 0:
        return 0.0
    return float(values[-1] - values[0])


def _slope_per_minute(data: np.ndarray, values: np.ndarray) -> float:
    """Least-squares slope of ``values`` against time, expressed per minute.

    ``data`` provides the timestamps; ``values`` is the aligned target series.
    Returns 0.0 when fewer than two points or when all timestamps coincide.
    """
    if data.shape[0] < 2 or values.size < 2:
        return 0.0
    ts = data[:, IDX_TS]
    x = (ts - ts[0]) / 60.0  # minutes relative to window start
    y = values
    n = x.size
    denom = n * np.sum(x * x) - np.sum(x) ** 2
    if np.isclose(denom, 0.0):
        return 0.0
    return float((n * np.sum(x * y) - np.sum(x) * np.sum(y)) / denom)


def _utilization(data: np.ndarray) -> np.ndarray:
    """Memory utilization percent per row, using each row's own limit.

    Rows with a non-positive limit yield 0.0; ``memory_limit_known`` is the
    dedicated signal for "no usable limit", so utilization must not fabricate a
    limit-derived value.
    """
    limit = data[:, IDX_MEM_LIMIT]
    mem = data[:, IDX_MEM_MB]
    safe = np.where(limit > 0, limit, 1.0)
    return np.where(limit > 0, mem / safe * 100.0, 0.0)


def counter_rates(ts: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Per-second instantaneous rates from a cumulative counter series.

    A negative delta (counter reset) or a zero/non-positive time step yields a
    rate of ``0.0`` for that interval, matching
    ``COUNTER_RESET_POLICY == "zero_first_post_reset_rate"``.
    """
    if ts.size < 2:
        return np.empty(0, dtype=np.float64)
    dt = np.diff(ts)
    dv = np.diff(values)
    rates = np.zeros(dt.shape[0], dtype=np.float64)
    valid = (dt > 0) & (dv >= 0)
    rates[valid] = dv[valid] / dt[valid]
    return rates


def _rate_mean(data: np.ndarray, col: int) -> float:
    rates = counter_rates(data[:, IDX_TS], data[:, col])
    return _mean(rates)


def _rate_std(data: np.ndarray, col: int) -> float:
    rates = counter_rates(data[:, IDX_TS], data[:, col])
    return _std(rates)


def _combined_disk_rate(data: np.ndarray) -> float:
    combined = data[:, IDX_DISK_RD] + data[:, IDX_DISK_WR]
    rates = counter_rates(data[:, IDX_TS], combined)
    return _mean(rates)


# ── Feature assembly ───────────────────────────────────────────────────────

def compute_features(data: np.ndarray, current_ts: float) -> dict[str, float]:
    """Compute all 17 v2 features from a chronological history block.

    Args:
        data: 2-D float64 array laid out per ``BUFFER_COLUMNS``. Must be sorted
            chronologically and its final row is the current observation.
        current_ts: Epoch-seconds timestamp of the current observation. It is
            used as the trailing edge of every window.

    Returns:
        Mapping of ``FEATURE_NAMES`` to their float values. Returns an empty
        dict when fewer than two observations are available (warm-up).
    """
    if data.shape[0] < 2:
        return {}

    w30 = slice_time_window(data, current_ts, WINDOW_30S_SECONDS)
    w1m = slice_time_window(data, current_ts, WINDOW_1M_SECONDS)
    w5m = slice_time_window(data, current_ts, WINDOW_5M_SECONDS)

    current = data[-1]
    cur_limit = float(current[IDX_MEM_LIMIT])
    util_all = _utilization(data)
    cur_util = float(util_all[-1])

    # Utilization restricted to the 30s window for the percent delta.
    util_w30 = _utilization(w30) if w30.shape[0] else np.empty(0)

    feats: dict[str, float] = {
        "cpu_current": float(current[IDX_CPU]),
        "cpu_1m_avg": _mean(w1m[:, IDX_CPU]),
        "cpu_5m_avg": _mean(w5m[:, IDX_CPU]),
        "cpu_1m_std": _std(w1m[:, IDX_CPU]),
        "cpu_1m_max": _max(w1m[:, IDX_CPU]),
        "cpu_trend_1m_pct_per_min": _slope_per_minute(w1m, w1m[:, IDX_CPU]),
        "memory_utilization_pct": cur_util,
        "memory_limit_known": 1.0 if cur_limit > 0 else 0.0,
        "mem_30s_delta_mb": _delta(w30, IDX_MEM_MB),
        "mem_30s_delta_pct": _delta_series(util_w30),
        "mem_5m_slope_mb_per_min": _slope_per_minute(w5m, w5m[:, IDX_MEM_MB]),
        "net_rx_rate_1m_avg_bps": _rate_mean(w1m, IDX_NET_RX),
        "net_rx_rate_1m_std_bps": _rate_std(w1m, IDX_NET_RX),
        "net_tx_rate_1m_avg_bps": _rate_mean(w1m, IDX_NET_TX),
        "packet_drop_rate_1m": _rate_mean(w1m, IDX_PKT_DROP),
        "disk_io_rate_1m_bps": _combined_disk_rate(w1m),
        "pids_delta_5m": _delta(w5m, IDX_PIDS),
    }
    return feats


def derive_legacy_aliases(feats: dict[str, float]) -> dict[str, float]:
    """Populate the five v1 field names as aliases of v2 values.

    ``cpu_1m_avg`` and ``cpu_5m_avg`` are unchanged (same name, same value).
    The remaining three are transitional aliases removed in Part 7/8 once the
    classifier and Timescale storage are migrated to the v2 field names.
    """
    cpu_current = feats["cpu_current"]
    mem_util = feats["memory_utilization_pct"]
    return {
        "mem_30s_delta": feats["mem_30s_delta_mb"],
        "net_rx_1m_std": feats["net_rx_rate_1m_std_bps"],
        "cpu_mem_ratio": (cpu_current / mem_util) if mem_util > 0 else 0.0,
    }


__all__ = [
    "BUFFER_COLUMNS",
    "N_BUFFER_COLUMNS",
    "FEATURE_NAMES",
    "IDX_TS",
    "IDX_CPU",
    "IDX_MEM_MB",
    "IDX_MEM_LIMIT",
    "IDX_MEM_PCT",
    "IDX_NET_RX",
    "IDX_NET_TX",
    "IDX_DISK_RD",
    "IDX_DISK_WR",
    "IDX_PKT_DROP",
    "IDX_PIDS",
    "slice_time_window",
    "counter_rates",
    "compute_features",
    "derive_legacy_aliases",
]
