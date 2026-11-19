"""
Pulse Control Engine — TimescaleDB Metric Writer

Handles storage of:
  1. Raw metrics (every 3 seconds per container) — BATCHED for performance
  2. Processed features + predictions — individual inserts (lower volume)

BATCH INSERT STRATEGY:
  Instead of one DB round-trip per metric (expensive at scale), we buffer
  up to BATCH_SIZE rows and flush them in a single INSERT statement.

  Flush triggers:
    - Buffer reaches BATCH_INSERT_SIZE rows
    - BATCH_INSERT_FLUSH_INTERVAL_SEC has elapsed since last flush
    - Manual flush on shutdown

  At 10 containers × 3-second interval = ~3.3 inserts/sec.
  With BATCH_SIZE=10, we do 1 DB round-trip every ~3 seconds
  instead of 3.3 individual round-trips.
"""

import asyncio
from datetime import datetime, timezone
from typing import List, Dict, Optional
from sqlalchemy import text
from app.storage.database import db
from app.storage.circuit_breaker import db_circuit_breaker   # Phase 5.2
from app.api.schemas import MetricPayload, FeatureVector, PredictionResult
from app.config import settings
import logging

logger = logging.getLogger("pulse.storage.timescale")


def _parse_timestamp(ts: datetime | str) -> datetime:
    """Ensure timestamp is a timezone-aware datetime instance for asyncpg."""
    if isinstance(ts, str):
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts)
    else:
        dt = ts
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class TimescaleWriter:
    """Writes metric data to TimescaleDB hypertables."""

    def __init__(self):
        # Batch insert buffer for raw_metrics rows
        self._raw_buffer: List[Dict] = []
        self._flush_lock = asyncio.Lock()
        self._flush_task: Optional[asyncio.Task] = None
        self._total_inserted: int = 0
        self._total_batches:  int = 0
        self._total_dropped:  int = 0   # Phase 5.2: rows dropped when circuit is OPEN

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_flush_timer(self) -> None:
        """Start the periodic flush background task.

        Called during FastAPI lifespan startup. Flushes the buffer
        every BATCH_INSERT_FLUSH_INTERVAL_SEC seconds even if the
        buffer hasn't reached BATCH_INSERT_SIZE.
        """
        self._flush_task = asyncio.create_task(self._periodic_flush())
        logger.info(
            f"Batch insert timer started: "
            f"size={settings.batch_insert_size}, "
            f"interval={settings.batch_insert_flush_interval_sec}s"
        )

    async def stop_flush_timer(self) -> None:
        """Cancel the flush timer and drain any remaining buffer.

        Called during FastAPI lifespan shutdown to prevent data loss.
        """
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
        # Final flush — drain whatever is left in the buffer
        await self._flush_buffer()
        logger.info(
            f"Batch insert timer stopped. "
            f"Total inserted: {self._total_inserted}, "
            f"Total batches: {self._total_batches}"
        )

    async def _periodic_flush(self) -> None:
        """Background coroutine — flushes the buffer on a fixed timer."""
        while True:
            await asyncio.sleep(settings.batch_insert_flush_interval_sec)
            await self._flush_buffer()

    # ── Write API ──────────────────────────────────────────────────

    async def buffer_raw_metric(self, payload: MetricPayload) -> None:
        """Add a raw metric to the batch buffer.

        If the buffer reaches BATCH_INSERT_SIZE, an immediate flush
        is triggered inline before returning.

        Args:
            payload: Validated MetricPayload from the Redis subscriber.
        """
        row = {
            "time":       _parse_timestamp(payload.timestamp),
            "pipeline_id":  payload.pipeline_id,
            "container_id": payload.container_id,
            "container_name": payload.container_name,
            "cpu":        payload.metrics.cpu_usage_pct,
            "mem":        payload.metrics.memory_usage_mb,
            "mem_limit":  payload.metrics.memory_limit_mb,
            "mem_pct":    payload.metrics.memory_usage_pct,
            "disk_r":     payload.metrics.disk_read_bytes,
            "disk_w":     payload.metrics.disk_write_bytes,
            "net_rx":     payload.metrics.network_rx_bytes,
            "net_tx":     payload.metrics.network_tx_bytes,
            "tcp":        payload.metrics.tcp_connections,
            "drops":      payload.metrics.packet_drops,
            "pids":       payload.metrics.pids_current,
            "agent_ver":  payload.agent_version,
            "hostname":   payload.host_hostname,
            "collect_ms": payload.collection_duration_ms,
        }

        async with self._flush_lock:
            self._raw_buffer.append(row)
            if len(self._raw_buffer) >= settings.batch_insert_size:
                await self._flush_buffer_locked()

    async def insert_processed_features(
        self, features: FeatureVector, prediction: PredictionResult
    ) -> None:
        """Insert engineered features + prediction result into processed_features.

        NOT batched — lower volume than raw metrics, and the prediction
        result is needed immediately for the control loop decision.
        """
        query = text("""
            INSERT INTO processed_features
                (time, pipeline_id, container_id, container_name,
                 cpu_1m_avg, cpu_5m_avg, mem_30s_delta,
                 net_rx_1m_std, cpu_mem_ratio,
                 prediction, confidence,
                 raw_cpu, raw_memory_mb, raw_memory_pct, raw_pids)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :cpu_1m, :cpu_5m, :mem_delta,
                 :net_std, :cpu_mem,
                 :pred, :conf,
                 :raw_cpu, :raw_mem, :raw_mem_pct, :raw_pids)
        """)
        try:
            async with db.get_session() as session:
                await session.execute(query, {
                    "time":         _parse_timestamp(features.timestamp),
                    "pipeline_id":  features.pipeline_id,
                    "container_id": features.container_id,
                    "container_name": features.container_name,
                    "cpu_1m":       features.cpu_1m_avg,
                    "cpu_5m":       features.cpu_5m_avg,
                    "mem_delta":    features.mem_30s_delta,
                    "net_std":      features.net_rx_1m_std,
                    "cpu_mem":      features.cpu_mem_ratio,
                    "pred":         prediction.state,
                    "conf":         prediction.confidence,
                    "raw_cpu":      features.raw_cpu,
                    "raw_mem":      features.raw_memory_mb,
                    "raw_mem_pct":  features.raw_memory_pct,
                    "raw_pids":     features.raw_pids,
                })
                await session.commit()
        except Exception as e:
            logger.error(f"Failed to insert processed features: {e}")

    # ── Query API ──────────────────────────────────────────────────

    async def query_recent_metrics(
        self, pipeline_id: str, container_id: str,
        limit: int = 100, offset: int = 0
    ) -> List[Dict]:
        """Query recent raw metrics for a specific container.

        Used by the REST API for dashboard history requests.
        Returns rows ordered by time DESC (newest first).
        """
        query = text("""
            SELECT time, pipeline_id, container_id, container_name,
                   cpu_usage_pct, memory_usage_mb, memory_limit_mb,
                   memory_usage_pct, disk_read_bytes, disk_write_bytes,
                   network_rx_bytes, network_tx_bytes,
                   tcp_connections, packet_drops, pids_current,
                   agent_version, host_hostname, collection_duration_ms
            FROM raw_metrics
            WHERE pipeline_id = :pipeline_id
              AND container_id = :container_id
            ORDER BY time DESC
            LIMIT :limit OFFSET :offset
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query, {
                    "pipeline_id":  pipeline_id,
                    "container_id": container_id,
                    "limit":        limit,
                    "offset":       offset,
                })
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query metrics: {e}")
            return []

    async def query_recent_predictions(
        self, pipeline_id: str | None = None, limit: int = 100
    ) -> List[Dict]:
        """Query recent ML predictions, optionally filtered by pipeline."""
        if pipeline_id:
            query = text("""
                SELECT * FROM processed_features
                WHERE pipeline_id = :pipeline_id
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"pipeline_id": pipeline_id, "limit": limit}
        else:
            query = text("""
                SELECT * FROM processed_features
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"limit": limit}

        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query predictions: {e}")
            return []

    def get_stats(self) -> Dict:
        """Return batch insert statistics for health monitoring."""
        return {
            "total_inserted":  self._total_inserted,
            "total_batches":   self._total_batches,
            "total_dropped":   self._total_dropped,   # Phase 5.2
            "buffer_size":     len(self._raw_buffer),
            "insert_backend":  "executemany",          # v2 marker (Phase 2.1)
            "circuit_breaker": db_circuit_breaker.get_stats(),  # Phase 5.2
        }

    async def query_metrics_aggregate(
        self,
        pipeline_id: str,
        container_id: str,
        view: str,
        hours: int = 24,
    ) -> List[Dict]:
        """Query a continuous aggregate view for downsampled metrics (Phase 2.4).

        Queries either metrics_1m or metrics_1h depending on the requested
        time range, returning pre-computed rollup buckets instead of raw rows.

        Args:
            pipeline_id:  Pipeline filter.
            container_id: Container filter.
            view:         'metrics_1m' or 'metrics_1h'
            hours:        Window size in hours (e.g. 24 = last 24 hours).

        Returns:
            List of dicts with columns:
              bucket, pipeline_id, container_id,
              avg_cpu, max_cpu, avg_memory, max_memory,
              sum_net_rx, sum_net_tx, sample_count
        """
        if view not in ("metrics_1m", "metrics_1h"):
            logger.warning(f"Invalid aggregate view requested: {view}")
            return []

        query = text(f"""
            SELECT
                bucket, pipeline_id, container_id,
                avg_cpu, max_cpu,
                avg_memory, max_memory,
                sum_net_rx, sum_net_tx,
                sample_count
            FROM {view}
            WHERE pipeline_id  = :pipeline_id
              AND container_id  = :container_id
              AND bucket        >= NOW() - INTERVAL ':hours hours'
            ORDER BY bucket ASC
        """)

        try:
            async with db.get_session() as session:
                result = await session.execute(query, {
                    "pipeline_id":  pipeline_id,
                    "container_id": container_id,
                    "hours":        hours,
                })
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query {view}: {e}")
            return []

    # ── Internal ───────────────────────────────────────────────────

    async def _flush_buffer(self) -> None:
        """Acquire lock and flush the buffer."""
        async with self._flush_lock:
            await self._flush_buffer_locked()

    async def _flush_buffer_locked(self) -> None:
        """Execute a parameterised batch INSERT for all buffered rows.

        MUST be called with self._flush_lock held.

        UPGRADE (Phase 2.1 — Project Afterburner):
          BEFORE: Dynamic SQL string concatenation per flush — O(batch_size)
                  string ops building `VALUES (:time_0,...), (:time_1,...)`.
          AFTER:  Single static INSERT template + list of row dicts passed to
                  session.execute() — SQLAlchemy uses executemany() under the
                  hood, which asyncpg pipelines as a single prepared statement
                  round-trip to PostgreSQL.
          Impact: Eliminates string concat overhead. DB sees one prepared-stmt
                  executemany per batch regardless of batch size. At 100
                  containers, this avoids building a 100-clause VALUES string
                  every second.

        Row dict keys (must match buffer_raw_metric() key names):
          time, pipeline_id, container_id, container_name,
          cpu, mem, mem_limit, mem_pct,
          disk_r, disk_w, net_rx, net_tx,
          tcp, drops, pids, agent_ver, hostname, collect_ms

        On DB error: rows are put back at the front of the buffer for retry
        on the next flush cycle. Buffer is trimmed to 5× BATCH_SIZE to prevent
        unbounded growth during sustained failures (Phase 5.2 circuit breaker
        will replace this with a hard backpressure gate).
        """
        if not self._raw_buffer:
            return

        # ── Phase 5.2: Circuit breaker gate ───────────────────────────────────
        # If the circuit is OPEN (DB has been failing for recovery_timeout secs),
        # drop the rows immediately instead of re-queuing them to the buffer.
        # This prevents the buffer from growing unboundedly during DB outages.
        if db_circuit_breaker.is_open:
            dropped = len(self._raw_buffer)
            self._total_dropped += dropped
            self._raw_buffer.clear()
            logger.warning(
                f"CircuitBreaker OPEN — dropped {dropped} rows from buffer. "
                f"Total dropped: {self._total_dropped}"
            )
            return

        rows = list(self._raw_buffer)
        self._raw_buffer.clear()

        # ── Single static INSERT statement ─────────────────────────────────
        query = text("""
            INSERT INTO raw_metrics
                (time, pipeline_id, container_id, container_name,
                 cpu_usage_pct, memory_usage_mb, memory_limit_mb, memory_usage_pct,
                 disk_read_bytes, disk_write_bytes,
                 network_rx_bytes, network_tx_bytes,
                 tcp_connections, packet_drops, pids_current,
                 agent_version, host_hostname, collection_duration_ms)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :cpu, :mem, :mem_limit, :mem_pct,
                 :disk_r, :disk_w, :net_rx, :net_tx,
                 :tcp, :drops, :pids,
                 :agent_ver, :hostname, :collect_ms)
        """)

        try:
            async with db.get_session() as session:
                await session.execute(query, rows)
                await session.commit()

            self._total_inserted += len(rows)
            self._total_batches += 1
            db_circuit_breaker.record_success()   # Phase 5.2: reset failure counter

            logger.debug(
                f"Batch insert: {len(rows)} rows flushed "
                f"(total: {self._total_inserted})"
            )

        except Exception as e:
            db_circuit_breaker.record_failure()   # Phase 5.2: may trip circuit to OPEN
            logger.error(f"Batch insert failed: {e}")

            if db_circuit_breaker.is_open:
                # Circuit just tripped — drop rows rather than re-queue
                self._total_dropped += len(rows)
                logger.warning(
                    f"Circuit tripped OPEN after failure — discarding {len(rows)} rows "
                    f"(total_dropped={self._total_dropped})"
                )
            else:
                # Circuit still CLOSED (below threshold) — re-queue for retry
                self._raw_buffer = rows + self._raw_buffer
                max_size = settings.batch_insert_size * 5
                if len(self._raw_buffer) > max_size:
                    dropped = len(self._raw_buffer) - max_size
                    self._raw_buffer = self._raw_buffer[-max_size:]
                    self._total_dropped += dropped
                    logger.warning(f"Buffer overflow: dropped {dropped} oldest rows")


# Singleton instance
timescale_writer = TimescaleWriter()
