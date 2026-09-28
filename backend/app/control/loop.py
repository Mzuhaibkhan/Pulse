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
  Stage 6: Act on prediction         → Cooldown → Registry → Execute → Audit

PER-STAGE ERROR ISOLATION (v2):
  Each stage is wrapped in its own try/except. A failure in storage
  should NOT prevent feature engineering. A failure in ML prediction
  should NOT prevent the WebSocket broadcast. This design ensures
  maximum pipeline liveness under partial failures.
"""

import logging
from datetime import datetime, timezone
from app.api.schemas import (
    MetricPayload,
    PredictionState,
    ActionType,
    ActionResult,
    ActionEvent,
)
from app.ingestion.feature_engine import feature_engine
from app.ml.classifier import classifier
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.control.registry import pipeline_registry
from app.control.cooldown import cooldown_manager
from app.control.executor import action_executor
from app.config import settings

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
        """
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
            except Exception:
                pass
            return

        # ── Stage 3: ML prediction (Phase 2.3 — non-blocking thread pool) ──
        prediction = None
        try:
            # predict_async() runs sklearn's predict_proba() in a thread pool
            # via asyncio.to_thread() — the event loop remains free to dispatch
            # WebSocket sends and DB commits while inference runs concurrently.
            prediction = await classifier.predict_async(features)
            self._total_predictions += 1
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
        if (
            prediction
            and prediction.state == PredictionState.IMPENDING_CRASH
            and prediction.confidence >= settings.prediction_confidence_threshold
        ):
            try:
                await self._handle_impending_crash(prediction, features)
            except Exception as e:
                logger.error(f"[Stage 6] Remediation failed: {e}")

    async def _handle_impending_crash(self, prediction, features) -> None:
        """Handle a high-confidence IMPENDING_CRASH prediction.

        Sub-steps:
          6a. Check cooldown (Redis TTL)
          6b. Lookup pipeline context (Registry)
          6c. Execute remediation (subprocess)
          6d. Set cooldown (Redis TTL)
          6e. Log to audit trail (PostgreSQL)
          6f. Broadcast action event (WebSocket)
        """
        pipeline_id  = prediction.pipeline_id
        container_id = prediction.container_id

        logger.warning(
            f"IMPENDING_CRASH detected: "
            f"{pipeline_id}/{prediction.container_name} "
            f"(confidence={prediction.confidence:.3f})"
        )

        # 6a. Check cooldown
        is_cooling = await cooldown_manager.is_cooling_down(
            pipeline_id, container_id
        )
        if is_cooling:
            ttl = await cooldown_manager.get_remaining_ttl(
                pipeline_id, container_id
            )
            logger.info(
                f"Action SUPPRESSED (cooldown active, {ttl}s remaining): "
                f"{pipeline_id}/{prediction.container_name}"
            )
            # Log suppressed action for audit trail
            event = ActionEvent(
                pipeline_id=pipeline_id,
                container_id=container_id,
                container_name=prediction.container_name,
                timestamp=datetime.now(timezone.utc),
                action_type=ActionType.RESTART,
                confidence=prediction.confidence,
                prediction_state=prediction.state,
                features_snapshot=features.model_dump(),
                result=ActionResult.SUPPRESSED,
                error_message=f"Cooldown active ({ttl}s remaining)",
                cooldown_set=False,
                cooldown_ttl_sec=0,
            )
            await audit_logger.log_action(event)
            try:
                ws = _get_ws_manager()
                await ws.broadcast_action(event)
            except Exception:
                pass
            return

        # 6b. Lookup pipeline context
        config = pipeline_registry.lookup(pipeline_id)
        if config is None:
            logger.error(
                f"Pipeline not found in registry: {pipeline_id}. "
                f"Cannot execute remediation."
            )
            return

        # 6c. Execute remediation
        success, message = await action_executor.execute(
            ActionType.RESTART, container_id, config
        )

        # 6d. Set cooldown (only on success)
        cooldown_ttl = pipeline_registry.get_cooldown_ttl(pipeline_id)
        if success:
            await cooldown_manager.set_cooldown(
                pipeline_id, container_id, cooldown_ttl
            )

        # 6e. Log to audit trail
        result = ActionResult.SUCCESS if success else ActionResult.FAILED
        self._total_actions += 1

        event = ActionEvent(
            pipeline_id=pipeline_id,
            container_id=container_id,
            container_name=prediction.container_name,
            timestamp=datetime.now(timezone.utc),
            action_type=ActionType.RESTART,
            confidence=prediction.confidence,
            prediction_state=prediction.state,
            features_snapshot=features.model_dump(),
            result=result,
            error_message=message if not success else None,
            cooldown_set=success,
            cooldown_ttl_sec=cooldown_ttl if success else 0,
        )
        await audit_logger.log_action(event)

        # 6f. Broadcast action event to dashboard
        try:
            ws = _get_ws_manager()
            await ws.broadcast_action(event)
        except Exception:
            pass

    def get_stats(self) -> dict:
        """Return control loop statistics for health monitoring."""
        return {
            "total_processed":   self._total_processed,
            "total_predictions": self._total_predictions,
            "total_actions":     self._total_actions,
        }


# Singleton instance
control_loop = ControlLoop()
