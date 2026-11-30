"""
Pulse Control Engine — Feature Engineering Pipeline (v2 — time-aware)

Transforms raw metric snapshots into the 17 time-aware ML features defined by
``app.ml.contracts.FEATURE_ORDER`` using a NumPy ring buffer and the shared,
dependency-light math in ``app.ml.feature_math``.

WHAT CHANGED IN v2 (Part 4):
  * Windows are computed from ELAPSED TIME, not row count. Irregular sampling
    cadence no longer skews the smoothing horizon.
  * Cumulative counters (network/disk/packet-drops) are converted to per-second
    rates with explicit reset handling.
  * A 60-second warm-up and a 10-second gap-reset rule mirror the offline
    trainer exactly, so a replayed run yields identical feature vectors.
  * An unknown memory limit is exposed via ``memory_limit_known`` instead of
    being silently coerced to zero.

The buffer keeps the last 301 samples — five minutes at the fastest supported
one-second cadence, inclusive of both window endpoints (a 300-second trailing
window needs 301 one-second-spaced samples).

CRITICAL DESIGN PRINCIPLE — PIPELINE ISOLATION:
  All features are computed per (pipeline_id, container_id) pair. Feature state
  from Pipeline A's web server NEVER contaminates Pipeline B's database
  container.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

import numpy as np

from app.api.schemas import FeatureVector, MetricPayload
from app.ml import feature_math
from app.ml.feature_math import N_BUFFER_COLUMNS, compute_features, derive_legacy_aliases

logger = logging.getLogger("pulse.ingestion.feature_engine")

# Type alias for the composite isolation key
IsolationKey = Tuple[str, str]  # (pipeline_id, container_id)

# ── Temporal policy (mirrors app.ml.contracts) ────────────────────────────────
WARMUP_SECONDS = 60.0   # min elapsed history before producing features
GAP_SECONDS = 10.0      # a larger silence resets the container's history


def _to_epoch(ts: datetime | str) -> float:
    """Convert a payload timestamp (ISO string or datetime) to epoch seconds.

    Naive timestamps are assumed to be UTC so offline and live agree regardless
    of the host's local timezone.
    """
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    text = ts.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# ── NumPy Ring Buffer ─────────────────────────────────────────────────────────

class NumpyRingBuffer:
    """Fixed-size ring buffer backed by a pre-allocated float64 array.

    Zero-allocation on insert — overwrites the oldest slot when full. Each row
    stores the timestamp plus every raw metric required by the v2 features.

    Column layout is owned by ``app.ml.feature_math.BUFFER_COLUMNS``.
    """

    def __init__(self, max_size: int = 301) -> None:
        self.max_size = max_size
        self.data = np.zeros((max_size, N_BUFFER_COLUMNS), dtype=np.float64)
        self.cursor: int = 0   # next write position (wraps around)
        self.count: int = 0    # total samples written (saturates at max_size)

    def append(self, row: np.ndarray) -> None:
        """O(1) insert of a single pre-assembled row (length N_BUFFER_COLUMNS)."""
        self.data[self.cursor] = row
        self.cursor = (self.cursor + 1) % self.max_size
        if self.count < self.max_size:
            self.count += 1

    def chronological(self) -> np.ndarray:
        """Return the valid buffer in chronological order (oldest first)."""
        if self.count < self.max_size:
            return self.data[: self.count]
        # Full: the write cursor points at the oldest slot.
        return np.concatenate([self.data[self.cursor:], self.data[: self.cursor]])

    def last_ts(self) -> Optional[float]:
        if self.count == 0:
            return None
        last_cursor = (self.cursor - 1) % self.max_size
        return float(self.data[last_cursor, feature_math.IDX_TS])

    def first_ts(self) -> Optional[float]:
        if self.count == 0:
            return None
        chrono = self.chronological()
        return float(chrono[0, feature_math.IDX_TS])

    def reset(self) -> None:
        """Drop all history (used on telemetry gap / container restart)."""
        self.cursor = 0
        self.count = 0

    def __len__(self) -> int:
        return self.count


# ── Feature Engine ─────────────────────────────────────────────────────────────

class FeatureEngine:
    """Computes elapsed-time rolling features from raw telemetry metrics.

    Uses ``NumpyRingBuffer`` for zero-allocation history and delegates all
    feature math to ``app.ml.feature_math`` — the same module the offline
    trainer uses — guaranteeing offline/live parity.
    """

    MAX_BUFFER_SIZE = 301   # 301 samples x 1s = 5 min window, inclusive endpoints

    def __init__(self) -> None:
        self._buffers: Dict[IsolationKey, NumpyRingBuffer] = {}
        self._container_names: Dict[IsolationKey, str] = {}
        self._total_computed: int = 0
        self._total_warmup_skips: int = 0

    def ingest(self, payload: MetricPayload) -> Optional[FeatureVector]:
        """Ingest a raw metric payload and compute the v2 feature vector.

        Returns ``None`` during warm-up, on a fresh gap segment, or if the
        feature computation fails.
        """
        key: IsolationKey = (payload.pipeline_id, payload.container_id)
        self._container_names[key] = payload.container_name

        try:
            current_ts = _to_epoch(payload.timestamp)
        except (ValueError, TypeError) as exc:
            logger.error(
                f"Unparseable timestamp for {payload.pipeline_id}/"
                f"{payload.container_name}: {payload.timestamp!r} ({exc})"
            )
            return None

        buf = self._buffers.get(key)
        if buf is None:
            buf = NumpyRingBuffer(max_size=self.MAX_BUFFER_SIZE)
            self._buffers[key] = buf

        # ── Gap / out-of-order guard: reset history on a telemetry break ──
        prev_ts = buf.last_ts()
        if prev_ts is not None and (
            current_ts < prev_ts or (current_ts - prev_ts) > GAP_SECONDS
        ):
            buf.reset()

        m = payload.metrics
        buf.append(
            np.array(
                [
                    current_ts,
                    m.cpu_usage_pct,
                    m.memory_usage_mb,
                    m.memory_limit_mb,
                    m.memory_usage_pct,
                    float(m.network_rx_bytes),
                    float(m.network_tx_bytes),
                    float(m.disk_read_bytes),
                    float(m.disk_write_bytes),
                    float(m.packet_drops),
                    float(m.pids_current),
                ],
                dtype=np.float64,
            )
        )

        # ── Warm-up guard: need >= 2 samples and >= 60s of history ──
        first_ts = buf.first_ts()
        if buf.count < 2 or first_ts is None or (current_ts - first_ts) < WARMUP_SECONDS:
            self._total_warmup_skips += 1
            logger.debug(
                f"Warm-up: {payload.pipeline_id}/{payload.container_name} "
                f"history={0.0 if first_ts is None else current_ts - first_ts:.1f}s "
                f"(need {WARMUP_SECONDS:.0f}s)"
            )
            return None

        try:
            feats = compute_features(buf.chronological(), current_ts)
            if not feats:
                self._total_warmup_skips += 1
                return None
            aliases = derive_legacy_aliases(feats)

            # Round v2 features to 4 decimals — sufficient precision for the RF
            # and stable across the offline/live boundary.
            rounded = {name: round(feats[name], 4) for name in feats}

            self._total_computed += 1

            return FeatureVector(
                pipeline_id=payload.pipeline_id,
                container_id=payload.container_id,
                container_name=payload.container_name,
                timestamp=payload.timestamp,
                # v2 canonical features
                cpu_current=rounded["cpu_current"],
                cpu_1m_avg=rounded["cpu_1m_avg"],
                cpu_5m_avg=rounded["cpu_5m_avg"],
                cpu_1m_std=rounded["cpu_1m_std"],
                cpu_1m_max=rounded["cpu_1m_max"],
                cpu_trend_1m_pct_per_min=rounded["cpu_trend_1m_pct_per_min"],
                memory_utilization_pct=rounded["memory_utilization_pct"],
                memory_limit_known=rounded["memory_limit_known"],
                mem_30s_delta_mb=rounded["mem_30s_delta_mb"],
                mem_30s_delta_pct=rounded["mem_30s_delta_pct"],
                mem_5m_slope_mb_per_min=rounded["mem_5m_slope_mb_per_min"],
                net_rx_rate_1m_avg_bps=rounded["net_rx_rate_1m_avg_bps"],
                net_rx_rate_1m_std_bps=rounded["net_rx_rate_1m_std_bps"],
                net_tx_rate_1m_avg_bps=rounded["net_tx_rate_1m_avg_bps"],
                packet_drop_rate_1m=rounded["packet_drop_rate_1m"],
                disk_io_rate_1m_bps=rounded["disk_io_rate_1m_bps"],
                pids_delta_5m=rounded["pids_delta_5m"],
                # v1 backward-compat aliases (removed in Part 7/8)
                mem_30s_delta=round(aliases["mem_30s_delta"], 4),
                net_rx_1m_std=round(aliases["net_rx_1m_std"], 4),
                cpu_mem_ratio=round(aliases["cpu_mem_ratio"], 4),
                # Pass-through raw values for dashboard display
                raw_cpu=m.cpu_usage_pct,
                raw_memory_mb=m.memory_usage_mb,
                raw_memory_pct=m.memory_usage_pct,
                raw_pids=m.pids_current,
            )

        except Exception as exc:  # noqa: BLE001 — engine must never crash ingestion
            logger.error(
                f"Feature computation failed for "
                f"{payload.pipeline_id}/{payload.container_name}: {exc}"
            )
            return None

    # ── Inspection / Management ────────────────────────────────────────

    def get_buffer_status(self) -> Dict[str, int]:
        """Return buffer fill levels for all tracked containers."""
        return {
            f"{pid}:{cid}": len(buf)
            for (pid, cid), buf in self._buffers.items()
        }

    def get_stats(self) -> Dict:
        """Return feature engine statistics for health monitoring."""
        return {
            "total_computed": self._total_computed,
            "total_warmup_skips": self._total_warmup_skips,
            "tracked_containers": len(self._buffers),
            "buffer_backend": "numpy-time-aware-v2",
        }

    def clear(self, key: IsolationKey | None = None) -> None:
        """Clear buffer(s) for a container, or all containers if key is None."""
        if key:
            self._buffers.pop(key, None)
            self._container_names.pop(key, None)
        else:
            self._buffers.clear()
            self._container_names.clear()


# Singleton instance
feature_engine = FeatureEngine()
