"""
Pulse Control Engine — ML Classifier (Random Forest Inference) v2

Loads a validated, self-describing model bundle from disk and runs
``predict_proba()`` on feature vectors produced by the Feature Engine.

Exported v2 bundles define their exact 17-feature order, class IDs, prediction
horizon, and action confidence threshold. Legacy bare estimators built by the
backend image remain supported with the original five-feature v1 order.

Output classes:
  0 = HEALTHY          — Normal operating range
  1 = TRANSIENT_SPIKE  — High load, likely to self-recover
  2 = IMPENDING_CRASH  — Sustained exhaustion, failure predicted

UPGRADE (Phase 2.3 — Project Afterburner):
  BEFORE: predict_proba() ran synchronously ON the asyncio event loop thread.
          Each call blocks the loop for ~1–3ms, stalling WebSocket sends
          and DB writes during inference.
  AFTER:  predict_async() wraps predict() with asyncio.to_thread().
          scikit-learn runs in a thread pool worker — the event loop is
          free to dispatch WebSocket sends and DB commits concurrently.
  Impact: At 330 msgs/sec, recovers up to 1 second of blocked event-loop
          time per second. WebSocket broadcast no longer lags during spikes.

  The synchronous predict() is kept as the inner function — it is
  thread-safe because scikit-learn predict_proba() only reads model state.
"""

import asyncio
import logging
import math
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import joblib
import numpy as np

from app.api.schemas import (
    FeatureVector,
    PredictionResult,
    PredictionState,
)
from app.config import settings
from app.ml.contracts import (
    CLASS_LABELS,
    DEFAULT_CONFIDENCE_THRESHOLD,
    FEATURE_ORDER as V2_FEATURE_ORDER,
    FEATURE_SCHEMA_VERSION,
    PREDICTION_HORIZON_SECONDS,
)

logger = logging.getLogger("pulse.ml.classifier")

# Legacy build-time dummy models are bare estimators trained on five features.
V1_FEATURE_ORDER = (
    "cpu_1m_avg",
    "cpu_5m_avg",
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
)
FEATURE_ORDER = list(V1_FEATURE_ORDER)
CANONICAL_CLASSES = tuple(sorted(CLASS_LABELS))

STATE_LABELS = {
    PredictionState.HEALTHY:         "HEALTHY",
    PredictionState.TRANSIENT_SPIKE: "TRANSIENT_SPIKE",
    PredictionState.IMPENDING_CRASH: "IMPENDING_CRASH",
}


class Classifier:
    """Wraps a scikit-learn classifier for container health prediction."""

    def __init__(self):
        self._model = None
        self._model_path: str = settings.model_path
        self._feature_columns = V1_FEATURE_ORDER
        self._feature_schema_version = 1
        self._model_classes = np.asarray(CANONICAL_CLASSES, dtype=int)
        self._confidence_threshold = DEFAULT_CONFIDENCE_THRESHOLD
        self._total_inferences: int = 0
        self._last_inference_ms: float = 0.0

    @staticmethod
    def _validate_classes(values: object) -> np.ndarray:
        if not isinstance(values, Iterable) or isinstance(values, (str, bytes)):
            raise ValueError("model classes are missing or invalid")
        try:
            numeric = np.asarray(list(values), dtype=float)
        except (TypeError, ValueError) as exc:
            raise ValueError("model classes must be numeric integer IDs") from exc
        if numeric.ndim != 1 or not np.isfinite(numeric).all():
            raise ValueError("model classes must be finite integer IDs")
        if not np.equal(numeric, np.floor(numeric)).all():
            raise ValueError("model classes must be integer IDs")
        classes = numeric.astype(int)
        if sorted(classes.tolist()) != list(CANONICAL_CLASSES):
            raise ValueError(f"model classes must be exactly {list(CANONICAL_CLASSES)}")
        return classes

    @staticmethod
    def _validate_threshold(value: object, name: str) -> float:
        if isinstance(value, bool) or not isinstance(
            value, (int, float, np.integer, np.floating)
        ):
            raise ValueError(f"{name} must be numeric")
        try:
            number = float(cast(Any, value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be numeric") from exc
        if not math.isfinite(number):
            raise ValueError(f"{name} must be finite")
        return number

    def _reset_loaded_state(self) -> None:
        self._model = None
        self._feature_columns = V1_FEATURE_ORDER
        self._feature_schema_version = 1
        self._model_classes = np.asarray(CANONICAL_CLASSES, dtype=int)
        self._confidence_threshold = DEFAULT_CONFIDENCE_THRESHOLD

    def _load_bundle(self, bundle: dict[str, Any]) -> None:
        required = {
            "model",
            "feature_columns",
            "feature_schema_version",
            "classes",
            "prediction_horizon_seconds",
            "confidence_threshold",
        }
        missing = sorted(required.difference(bundle))
        if missing:
            raise ValueError(f"Model bundle is missing fields: {missing}")

        schema_version = bundle["feature_schema_version"]
        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version not in (1, FEATURE_SCHEMA_VERSION)
        ):
            raise ValueError(f"Unsupported feature schema version: {schema_version!r}")
        expected_features = (
            V2_FEATURE_ORDER if schema_version == FEATURE_SCHEMA_VERSION else V1_FEATURE_ORDER
        )
        if bundle["feature_columns"] != list(expected_features):
            raise ValueError("Bundle feature order does not match its schema contract")

        self._validate_classes(bundle["classes"])
        horizon = self._validate_threshold(
            bundle["prediction_horizon_seconds"], "prediction_horizon_seconds"
        )
        if horizon != PREDICTION_HORIZON_SECONDS:
            raise ValueError("Bundle prediction horizon does not match the runtime contract")
        threshold = self._validate_threshold(bundle["confidence_threshold"], "confidence_threshold")
        if not 0.0 <= threshold <= 1.0 or threshold != DEFAULT_CONFIDENCE_THRESHOLD:
            raise ValueError("Bundle confidence threshold does not match the action contract")

        model = bundle["model"]
        if not callable(getattr(model, "predict_proba", None)):
            raise ValueError("Bundle model does not provide predict_proba()")
        model_classes = self._validate_classes(getattr(model, "classes_", None))

        self._model = model
        self._feature_columns = tuple(expected_features)
        self._feature_schema_version = int(schema_version)
        self._model_classes = model_classes
        self._confidence_threshold = threshold

    def load_model(self) -> None:
        """Load and validate a bundle, or adopt a legacy bare estimator."""
        self._reset_loaded_state()
        path = Path(self._model_path)
        if not path.exists():
            logger.warning(
                "Model file not found: %s. Classifier will return HEALTHY for all inputs.",
                path,
            )
            return

        try:
            artifact = joblib.load(path)
            if isinstance(artifact, dict):
                self._load_bundle(artifact)
            else:
                if not callable(getattr(artifact, "predict_proba", None)):
                    raise ValueError("Legacy model does not provide predict_proba()")
                model_classes = self._validate_classes(getattr(artifact, "classes_", None))
                self._model = artifact
                self._model_classes = model_classes
            logger.info(
                "ML model loaded: %s (type=%s, classes=%s, schema=%s)",
                path,
                type(self._model).__name__,
                self._model_classes.tolist(),
                self._feature_schema_version,
            )
        except Exception as exc:
            logger.error("Failed to load model: %s", exc)
            self._reset_loaded_state()

    def is_loaded(self) -> bool:
        """Check if a model is loaded and ready for inference."""
        return self._model is not None and hasattr(self._model, "predict_proba")

    def should_alert(self, prediction: PredictionResult) -> bool:
        """Apply the loaded model's action threshold to a crash prediction."""
        return (
            prediction.state == PredictionState.IMPENDING_CRASH
            and prediction.confidence >= self._confidence_threshold
        )

    @staticmethod
    def _prediction_timestamp(value: datetime | str) -> datetime:
        """Normalize feature timestamps for the stricter prediction schema."""
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    def _fallback(self, features: FeatureVector, confidence: float) -> PredictionResult:
        return PredictionResult(
            pipeline_id=features.pipeline_id,
            container_id=features.container_id,
            container_name=features.container_name,
            timestamp=self._prediction_timestamp(features.timestamp),
            state=PredictionState.HEALTHY,
            confidence=confidence,
            features=features,
            state_label="HEALTHY",
        )

    def predict(self, features: FeatureVector) -> PredictionResult:
        """Run inference using the loaded bundle's exact feature and class order.

        Missing or invalid models fail closed to HEALTHY. A failed inference uses
        confidence 0.0 so it can never trigger autonomous remediation.
        """
        model = self._model
        if not self.is_loaded() or model is None:
            return self._fallback(features, confidence=1.0)

        t0 = time.perf_counter()
        try:
            feature_array = np.asarray(
                [[getattr(features, name) for name in self._feature_columns]], dtype=float
            )
            if feature_array.shape != (1, len(self._feature_columns)):
                raise ValueError("Feature vector has an invalid shape")
            if not np.isfinite(feature_array).all():
                raise ValueError("Feature vector contains non-finite values")

            raw_probabilities = np.asarray(model.predict_proba(feature_array), dtype=float)
            if raw_probabilities.shape != (1, len(CANONICAL_CLASSES)):
                raise ValueError("Model probabilities have an invalid shape")
            if (
                not np.isfinite(raw_probabilities).all()
                or (raw_probabilities < 0.0).any()
                or (raw_probabilities > 1.0).any()
                or not np.isclose(raw_probabilities.sum(axis=1)[0], 1.0, atol=1e-6)
            ):
                raise ValueError("Model probabilities are not a finite distribution")

            probabilities = np.empty(len(CANONICAL_CLASSES), dtype=float)
            for column, class_id in enumerate(self._model_classes):
                probabilities[int(class_id)] = raw_probabilities[0, column]
            predicted_class = int(np.argmax(probabilities))
            confidence = float(probabilities[predicted_class])
            state = PredictionState(predicted_class)
            state_label = STATE_LABELS[state]

            self._total_inferences += 1
            self._last_inference_ms = (time.perf_counter() - t0) * 1000
            if confidence < self._confidence_threshold:
                logger.info(
                    "Low confidence prediction: %s (%.3f < %.3f) for %s/%s",
                    state_label,
                    confidence,
                    self._confidence_threshold,
                    features.pipeline_id,
                    features.container_name,
                )

            return PredictionResult(
                pipeline_id=features.pipeline_id,
                container_id=features.container_id,
                container_name=features.container_name,
                timestamp=self._prediction_timestamp(features.timestamp),
                state=state,
                confidence=round(confidence, 4),
                features=features,
                state_label=state_label,
            )
        except Exception as exc:
            self._last_inference_ms = (time.perf_counter() - t0) * 1000
            logger.error(
                "Prediction failed for %s/%s: %s",
                features.pipeline_id,
                features.container_name,
                exc,
            )
            return self._fallback(features, confidence=0.0)

    async def predict_async(self, features: FeatureVector) -> PredictionResult:
        """Non-blocking ML inference — runs predict() in a thread pool.

        Phase 2.3 upgrade: scikit-learn's predict_proba() is CPU-bound
        (~1–3ms). Wrapping it with asyncio.to_thread() moves the work off
        the event loop thread, allowing concurrent WebSocket sends and
        DB commits to proceed during inference.

        The inner predict() is thread-safe — Random Forest only reads
        its pre-trained tree structures, no mutable shared state.

        Args:
            features: FeatureVector from the feature engine.

        Returns:
            PredictionResult (same as predict(), but awaitable).
        """
        return await asyncio.to_thread(self.predict, features)

    def get_stats(self) -> dict:
        """Return classifier statistics (used by /api/debug/stats)."""
        return {
            "model_loaded":       self.is_loaded(),
            "total_inferences":   self._total_inferences,
            "last_inference_ms":  round(self._last_inference_ms, 3),
            "model_path":         self._model_path,
            "feature_schema_version": self._feature_schema_version,
            "confidence_threshold": self._confidence_threshold,
            "inference_backend":  "asyncio.to_thread",  # v2 marker
        }


# Singleton instance
classifier = Classifier()
