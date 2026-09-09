"""
Pulse Control Engine — Feature Engineering Pipeline

Transforms raw 3-second metric snapshots into ML-ready feature vectors
using Pandas rolling-window computations.

CRITICAL DESIGN PRINCIPLE: PIPELINE ISOLATION
  All features are computed per (pipeline_id, container_id) pair.
  Feature state from Pipeline A's web server NEVER contaminates
  Pipeline B's database container.

Features computed:
  1. cpu_1m_avg     — Rolling mean of cpu_usage_pct over 1 minute (20 samples)
                      Smooths transient CPU noise for trend detection.
  2. cpu_5m_avg     — Rolling mean of cpu_usage_pct over 5 minutes (100 samples)
                      Detects sustained load vs short spikes.
  3. mem_30s_delta  — Memory change over 30 seconds (10 samples)
                      Positive and growing → memory leak signature.
  4. net_rx_1m_std  — Rolling std of network_rx_bytes over 1 minute
                      High std = traffic bursts; used for spike detection.
  5. cpu_mem_ratio  — Instantaneous cpu_usage_pct / memory_usage_pct
                      Detects CPU/memory imbalance (high CPU + low memory
                      = compute-bound; high both = at-risk).

Memory efficiency:
  Uses deque-based ring buffers (not persistent DataFrames).
  Each buffer holds at most MAX_BUFFER_SIZE samples.
  DataFrame is created only at compute time and immediately discarded.
"""

import pandas as pd
import numpy as np
from collections import defaultdict, deque
from typing import Optional, Dict, Tuple
import logging
from app.api.schemas import MetricPayload, FeatureVector
from app.config import settings

logger = logging.getLogger("pulse.ingestion.feature_engine")

# Type alias for the composite isolation key
IsolationKey = Tuple[str, str]  # (pipeline_id, container_id)


class FeatureEngine:
    """Computes rolling-window features from raw telemetry metrics."""

    # ── Buffer / Window Configuration ──────────────────────────────
    MAX_BUFFER_SIZE = 120   # 120 samples × 3 sec = 6 minutes of history
    WINDOW_1M       = 20    # 20 samples  × 3 sec = 1 minute
    WINDOW_5M       = 100   # 100 samples × 3 sec = 5 minutes
    WINDOW_30S      = 10    # 10 samples  × 3 sec = 30 seconds
    MIN_SAMPLES     = 12    # minimum samples before producing features
                            # 12 × 3 sec = 36-second warm-up

    def __init__(self):
        # Isolated ring buffers: one deque per (pipeline_id, container_id)
        # defaultdict creates a new deque automatically for new containers
        self._buffers: Dict[IsolationKey, deque] = defaultdict(
            lambda: deque(maxlen=self.MAX_BUFFER_SIZE)
        )
        self._container_names: Dict[IsolationKey, str] = {}
        self._total_computed: int = 0
        self._total_warmup_skips: int = 0

    def ingest(self, payload: MetricPayload) -> Optional[FeatureVector]:
        """Ingest a raw metric payload and compute features.

        Steps:
          1. Identify the isolation key: (pipeline_id, container_id)
          2. Append to the appropriate ring buffer
          3. If buffer has enough samples (>= MIN_SAMPLES), compute features
          4. Return FeatureVector or None if insufficient data (warm-up period)

        Args:
            payload: Validated MetricPayload from Redis subscriber

        Returns:
            FeatureVector if sufficient history exists, None during warm-up.
        """
        key: IsolationKey = (payload.pipeline_id, payload.container_id)
        self._container_names[key] = payload.container_name

        # Append snapshot to this container's ring buffer
        self._buffers[key].append({
            "timestamp":        payload.timestamp,
            "cpu_usage_pct":    payload.metrics.cpu_usage_pct,
            "memory_usage_mb":  payload.metrics.memory_usage_mb,
            "memory_limit_mb":  payload.metrics.memory_limit_mb,
            "memory_usage_pct": payload.metrics.memory_usage_pct,
            "network_rx_bytes": payload.metrics.network_rx_bytes,
            "pids_current":     payload.metrics.pids_current,
        })

        buffer = self._buffers[key]

        # Warm-up guard — rolling windows need history to be meaningful
        if len(buffer) < self.MIN_SAMPLES:
            self._total_warmup_skips += 1
            logger.debug(
                f"Warm-up: {payload.pipeline_id}/{payload.container_name} "
                f"has {len(buffer)}/{self.MIN_SAMPLES} samples"
            )
            return None

        # Materialise deque → DataFrame for rolling computations.
        # The DataFrame is a temporary object, discarded after this call.
        df = pd.DataFrame(list(buffer))

        try:
            # ── Feature 1: cpu_1m_avg ──────────────────────────────
            # Rolling mean over the last 1 minute of CPU samples.
            # min() handles early samples before the full window is available.
            window_1m   = min(self.WINDOW_1M, len(df))
            cpu_1m_avg  = float(
                df["cpu_usage_pct"].rolling(window=window_1m).mean().iloc[-1]
            )

            # ── Feature 2: cpu_5m_avg ──────────────────────────────
            # Rolling mean over 5 minutes — detects sustained load trends.
            window_5m   = min(self.WINDOW_5M, len(df))
            cpu_5m_avg  = float(
                df["cpu_usage_pct"].rolling(window=window_5m).mean().iloc[-1]
            )

            # ── Feature 3: mem_30s_delta ───────────────────────────
            # Absolute memory change over 30 seconds.
            # Positive and growing = memory leak signature.
            window_30s      = min(self.WINDOW_30S, len(df))
            mem_30s_delta   = float(
                df["memory_usage_mb"].iloc[-1]
                - df["memory_usage_mb"].iloc[-window_30s]
            )

            # ── Feature 4: net_rx_1m_std ───────────────────────────
            # Standard deviation of network RX bytes over 1 minute.
            # High std = traffic bursts = network spike pattern.
            net_rx_1m_std = float(
                df["network_rx_bytes"]
                .rolling(window=window_1m)
                .std()
                .iloc[-1]
            )
            # std() returns NaN when window has only 1 sample — treat as 0
            if pd.isna(net_rx_1m_std):
                net_rx_1m_std = 0.0

            # ── Feature 5: cpu_mem_ratio ───────────────────────────
            # Instantaneous CPU% / memory% ratio.
            # Detects CPU/memory imbalance (both high = at-risk state).
            # Guard against division by zero when memory limit is 0.
            memory_pct = (
                payload.metrics.memory_usage_mb
                / payload.metrics.memory_limit_mb
                * 100.0
                if payload.metrics.memory_limit_mb > 0
                else 0.0
            )
            cpu_mem_ratio = (
                payload.metrics.cpu_usage_pct / memory_pct
                if memory_pct > 0
                else 0.0
            )

            self._total_computed += 1

            return FeatureVector(
                pipeline_id=    payload.pipeline_id,
                container_id=   payload.container_id,
                container_name= payload.container_name,
                timestamp=      payload.timestamp,
                # Rounded to 4 decimal places — sufficient precision for RF
                cpu_1m_avg=     round(cpu_1m_avg,     4),
                cpu_5m_avg=     round(cpu_5m_avg,     4),
                mem_30s_delta=  round(mem_30s_delta,  4),
                net_rx_1m_std=  round(net_rx_1m_std,  4),
                cpu_mem_ratio=  round(cpu_mem_ratio,  4),
                # Pass-through raw values for dashboard display
                raw_cpu=        payload.metrics.cpu_usage_pct,
                raw_memory_mb=  payload.metrics.memory_usage_mb,
                raw_memory_pct= payload.metrics.memory_usage_pct,
                raw_pids=       payload.metrics.pids_current,
            )

        except Exception as e:
            logger.error(
                f"Feature computation failed for "
                f"{payload.pipeline_id}/{payload.container_name}: {e}"
            )
            return None

    # ── Inspection / Management ────────────────────────────────────

    def get_buffer_status(self) -> Dict[str, int]:
        """Return buffer fill levels for all tracked containers.

        Used by the health endpoint to show warm-up progress.
        Format: {"pipeline_id:container_id": N, ...}
        """
        return {
            f"{pid}:{cid}": len(buf)
            for (pid, cid), buf in self._buffers.items()
        }

    def get_stats(self) -> Dict:
        """Return feature engine statistics for health monitoring."""
        return {
            "total_computed":      self._total_computed,
            "total_warmup_skips":  self._total_warmup_skips,
            "tracked_containers":  len(self._buffers),
        }

    def clear(self, key: IsolationKey = None) -> None:
        """Clear buffer(s).

        Args:
            key: (pipeline_id, container_id) to clear. If None, clears all.
        """
        if key:
            self._buffers.pop(key, None)
            self._container_names.pop(key, None)
        else:
            self._buffers.clear()
            self._container_names.clear()


# Singleton instance
feature_engine = FeatureEngine()
