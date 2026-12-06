"""
Pulse Control Engine — Control Loop Orchestrator

The central orchestration pipeline that runs on EVERY metric payload
received from the Redis subscriber.

Pipeline per metric:
  Stage 1: Store raw metric          → TimescaleDB batch buffer
  Stage 2: Feature engineering       → Pandas rolling windows
  Stage 3: ML prediction             → Random Forest predict_proba()
  Stage 4: Store processed features  → TimescaleDB individual insert
  Stage 5: Broadcast to dashboard    → WebSocket push
  Stage 6: Act on prediction         → Staleness guard → Registry → Claim → Execute → Audit

PER-STAGE ERROR ISOLATION (v2):
  Each stage is wrapped in its own try/except. A failure in storage
  should NOT prevent feature engineering. A failure in ML prediction
  should NOT prevent the WebSocket broadcast. This design ensures
  maximum pipeline liveness under partial failures.
"""

import logging
import time
from datetime import datetime, timezone

import structlog.contextvars

from app.api.schemas import (
    MetricPayload,
    ActionType,
    ActionEvent,
    ActionResult,
    FeatureVector,
    PredictionResult,
)
from app.config import settings
from app.ingestion.feature_engine import feature_engine
from app.ml.classifier import classifier
from app.observability.logging import new_correlation_id
from app.observability.metrics import (
    actions_total,
    metric_processing_seconds,
    predictions_total,
)
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.control.registry import pipeline_registry
from app.control.cooldown import cooldown_manager
from app.control.executor import action_executor

logger = logging.getLogger("pulse.control.loop")

# Late import to avoid circular dependency — ws_manager is created
# in gateway/websocket.py which may import schemas that loop.py also uses.
# We import lazily inside methods that need it.
_ws_manager = None


def _get_ws_manager():
    """Lazy import of WebSocket manager to break circular dependency."""
    global _ws_manager
    if _ws_manager is None:
        from app.gateway.websocket import ws_manager
        _ws_manager = ws_manager
    return _ws_manager


def _age_seconds(ts: datetime) -> float:
    """Age of a prediction timestamp in seconds (naive values are taken as UTC)."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds()


class ControlLoop:
    """Orchestrates the full metric → prediction → remediation pipeline."""

    def __init__(self):
        self._total_processed: int = 0
        self._total_predictions: int = 0
        self._total_actions: int = 0

    async def process_metric(self, payload: MetricPayload) -> None:
        """Process a single metric through the entire pipeline.

        CRITICAL: Each stage is wrapped in its own try/except.
        A failure in storage should NOT prevent feature engineering.
        A failure in ML prediction should NOT prevent WebSocket broadcast.

        Args:
            payload: Validated MetricPayload from the Redis subscriber.

        Every call runs under its own correlation_id, so the log lines of
        all six stages for one metric can be filtered as a single trace, and
        is timed end to end (pulse_metric_processing_seconds).
        """
        structlog.contextvars.bind_contextvars(correlation_id=new_correlation_id())
        started = time.perf_counter()
        try:
            await self._run_stages(payload)
        finally:
            metric_processing_seconds.observe(time.perf_counter() - started)
            structlog.contextvars.clear_contextvars()

    async def _run_stages(self, payload: MetricPayload) -> None:
        """The six pipeline stages, in order."""
        self._total_processed += 1

        # ── Stage 1: Store raw metric in TimescaleDB batch buffer ──
        try:
            await timescale_writer.buffer_raw_metric(payload)
        except Exception as e:
            logger.error(f"[Stage 1] Storage failed: {e}")
            # Continue — storage failure shouldn't stop predictions

        # ── Stage 2: Feature engineering ──
        features = None
        try:
            features = feature_engine.ingest(payload)
        except Exception as e:
            logger.error(f"[Stage 2] Feature engineering failed: {e}")

        if features is None:
            # Still in warm-up period or feature computation failed.
            # Broadcast raw metric to dashboard anyway.
            try:
                ws = _get_ws_manager()
                await ws.broadcast_metric(payload)
            except Exception as e:
                logger.debug(f"Raw metric broadcast failed: {e}")
            return

        # ── Stage 3: ML prediction (Phase 2.3 — non-blocking thread pool) ──
        prediction = None
        try:
            # predict_async() runs sklearn's predict_proba() in a thread pool
            # via asyncio.to_thread() — the event loop remains free to dispatch
            # WebSocket sends and DB commits while inference runs concurrently.
            prediction = await classifier.predict_async(features)
            self._total_predictions += 1
            predictions_total.labels(state=prediction.state_label).inc()
        except Exception as e:
            logger.error(f"[Stage 3] ML prediction failed: {e}")

        # ── Stage 4: Store processed features + prediction ──
        if prediction:
            try:
                await timescale_writer.insert_processed_features(
                    features, prediction
                )
            except Exception as e:
                logger.error(f"[Stage 4] Feature storage failed: {e}")

        # ── Stage 5: Broadcast to dashboard via WebSocket ──
        try:
            ws = _get_ws_manager()
            await ws.broadcast_metric(payload)
            if prediction:
                await ws.broadcast_prediction(prediction)
        except Exception as e:
            logger.error(f"[Stage 5] WebSocket broadcast failed: {e}")

        # ── Stage 6: Act on IMPENDING_CRASH predictions ──
        if prediction and classifier.should_alert(prediction):
            # Staleness guard: Redis Streams redeliver unacknowledged messages,
            # so a prediction can arrive for a crash that is already history.
            # Restarting a container over old telemetry would be an outage
            # with nothing to fix. Storage and broadcast above still ran.
            age = _age_seconds(prediction.timestamp)
            if age > settings.telemetry_staleness_seconds:
                logger.warning(
                    f"[Stage 6] Remediation skipped for stale telemetry: "
                    f"{prediction.pipeline_id}/{prediction.container_name} "
                    f"(age={age:.1f}s > {settings.telemetry_staleness_seconds}s)"
                )
            else:
                try:
                    await self._handle_impending_crash(prediction, features)
                except Exception as e:
                    logger.error(f"[Stage 6] Remediation failed: {e}")

    async def _handle_impending_crash(self, prediction, features) -> None:
        """Handle a high-confidence IMPENDING_CRASH prediction.

        Sub-steps:
          6a. Lookup pipeline context (Registry)
          6b. Claim the remediation slot (Redis SET NX EX)
          6c. Execute remediation (subprocess)
          6d. Log to audit trail (PostgreSQL)
          6e. Broadcast action event (WebSocket)

        The slot is claimed BEFORE the command runs, and a failed or timed-out
        restart keeps it. That is deliberate: a container that will not restart
        must not be retried on every scrape.
        """
        pipeline_id  = prediction.pipeline_id
        container_id = prediction.container_id

        logger.warning(
            f"IMPENDING_CRASH detected: "
            f"{pipeline_id}/{prediction.container_name} "
            f"(confidence={prediction.confidence:.3f})"
        )

        # 6a. Lookup pipeline context (in-memory, so it cannot race the claim)
        config = pipeline_registry.lookup(pipeline_id)
        if config is None:
            logger.error(
                f"Pipeline not found in registry: {pipeline_id}. "
                f"Cannot execute remediation."
            )
            event = self._build_action_event(
                prediction,
                features,
                result=ActionResult.FAILED,
                error_message=(
                    f"Pipeline '{pipeline_id}' is not registered — "
                    f"no Docker host to remediate on"
                ),
                cooldown_set=False,
                cooldown_ttl_sec=0,
            )
            await self._record_action(event)
            return

        # 6b. Claim the cooldown slot — atomic check-and-set
        cooldown_ttl = pipeline_registry.get_cooldown_ttl(pipeline_id)
        claimed = await cooldown_manager.try_claim(
            pipeline_id, container_id, cooldown_ttl
        )
        if not claimed:
            ttl = await cooldown_manager.get_remaining_ttl(
                pipeline_id, container_id
            )
            logger.info(
                f"Action SUPPRESSED (cooldown active, {ttl}s remaining): "
                f"{pipeline_id}/{prediction.container_name}"
            )
            event = self._build_action_event(
                prediction,
                features,
                result=ActionResult.SUPPRESSED,
                error_message=f"Cooldown active ({ttl}s remaining)",
                cooldown_set=False,
                cooldown_ttl_sec=0,
            )
            await self._record_action(event)
            return

        # 6c. Execute remediation
        success, message = await action_executor.execute(
            ActionType.RESTART, container_id, config
        )

        # 6d. Log to audit trail
        result = ActionResult.SUCCESS if success else ActionResult.FAILED
        self._total_actions += 1
        event = self._build_action_event(
            prediction,
            features,
            result=result,
            error_message=message if not success else None,
            cooldown_set=True,
            cooldown_ttl_sec=cooldown_ttl,
        )
        await self._record_action(event)

    @staticmethod
    def _build_action_event(
        prediction: PredictionResult,
        features: FeatureVector,
        *,
        result: ActionResult,
        error_message: str | None,
        cooldown_set: bool,
        cooldown_ttl_sec: int,
    ) -> ActionEvent:
        """Assemble the audit record for an executed, failed or suppressed action."""
        return ActionEvent(
            pipeline_id=prediction.pipeline_id,
            container_id=prediction.container_id,
            container_name=prediction.container_name,
            timestamp=datetime.now(timezone.utc),
            action_type=ActionType.RESTART,
            confidence=prediction.confidence,
            prediction_state=prediction.state,
            features_snapshot=features.model_dump(),
            result=result,
            error_message=error_message,
            cooldown_set=cooldown_set,
            cooldown_ttl_sec=cooldown_ttl_sec,
        )

    async def _record_action(self, event: ActionEvent) -> None:
        """Write an action to the audit trail, count it, then push it to the dashboard.

        Every outcome — success, failure or suppression — goes through here,
        so the Prometheus counter and the audit trail always agree.
        """
        await audit_logger.log_action(event)
        actions_total.labels(
            action_type=event.action_type.value,
            result=event.result.value,
        ).inc()
        try:
            ws = _get_ws_manager()
            await ws.broadcast_action(event)
        except Exception as e:
            logger.debug(f"Action broadcast failed: {e}")

    def get_stats(self) -> dict:
        """Return control loop statistics for health monitoring."""
        return {
            "total_processed":   self._total_processed,
            "total_predictions": self._total_predictions,
            "total_actions":     self._total_actions,
        }


# Singleton instance
control_loop = ControlLoop()
