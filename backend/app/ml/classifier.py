"""
Pulse Control Engine — ML Classifier (Random Forest Inference) v2

Loads a serialized scikit-learn Random Forest model from disk and runs
predict_proba() on 5-feature vectors produced by the Feature Engine.

Features (MUST match training order):
  0. cpu_1m_avg       — Rolling 1-min CPU mean
  1. cpu_5m_avg       — Rolling 5-min CPU mean
  2. mem_30s_delta    — Memory change over 30 seconds
  3. net_rx_1m_std    — Network RX volatility
  4. cpu_mem_ratio    — CPU/memory imbalance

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
import time
import numpy as np
import joblib
import logging
from pathlib import Path
from app.api.schemas import (
    FeatureVector,
    PredictionResult,
    PredictionState,
)
from app.config import settings

logger = logging.getLogger("pulse.ml.classifier")

# Feature extraction order — MUST match training pipeline exactly
FEATURE_ORDER = [
    "cpu_1m_avg",       # Feature 0
    "cpu_5m_avg",       # Feature 1
    "mem_30s_delta",    # Feature 2
    "net_rx_1m_std",    # Feature 3
    "cpu_mem_ratio",    # Feature 4
]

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
        self._total_inferences:  int   = 0
        self._last_inference_ms: float = 0.0  # Phase 3.1: exposed via Prometheus histogram

    def load_model(self) -> None:
        """Load serialized .pkl model from disk.

        Called once during FastAPI lifespan startup.
        Validates that the loaded object has a predict_proba() method
        (required for confidence-scored predictions).
        """
        path = Path(self._model_path)
        if not path.exists():
            logger.warning(
                f"Model file not found: {path}. "
                f"Classifier will return HEALTHY for all inputs."
            )
            return

        try:
            self._model = joblib.load(path)
            if not hasattr(self._model, "predict_proba"):
                raise ValueError(
                    f"Loaded model ({type(self._model).__name__}) "
                    f"does not have predict_proba()"
                )
            logger.info(
                f"ML model loaded: {path} "
                f"(type={type(self._model).__name__}, "
                f"classes={getattr(self._model, 'classes_', 'N/A')})"
            )
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            self._model = None

    def is_loaded(self) -> bool:
        """Check if a model is loaded and ready for inference."""
        return self._model is not None and hasattr(self._model, "predict_proba")

    def predict(self, features: FeatureVector) -> PredictionResult:
        """Run inference on a single feature vector.

        Steps:
          1. Extract 5 features in FEATURE_ORDER → numpy array
          2. Call predict_proba() → array of shape (1, n_classes)
          3. argmax → predicted class index
          4. max → confidence for the predicted class
          5. Map to PredictionState enum
          6. Check against confidence threshold (log if low)
          7. Return PredictionResult with full context

        If no model is loaded, returns HEALTHY with confidence=1.0
        (safe fallback — no autonomous actions are triggered).
        """
        model = self._model
        if not self.is_loaded() or model is None or not hasattr(model, "predict_proba"):
            return PredictionResult(
                pipeline_id=features.pipeline_id,
                container_id=features.container_id,
                container_name=features.container_name,
                timestamp=features.timestamp,
                state=PredictionState.HEALTHY,
                confidence=1.0,
                features=features,
                state_label="HEALTHY",
            )

        # Extract features in the exact order the model was trained on
        feature_array = np.array([[
            getattr(features, name) for name in FEATURE_ORDER
        ]])

        t0 = time.perf_counter()
        try:
            # predict_proba returns shape (1, n_classes)
            probabilities = model.predict_proba(feature_array)[0]
            predicted_class = int(np.argmax(probabilities))
            confidence = float(probabilities[predicted_class])

            state = PredictionState(predicted_class)
            state_label = STATE_LABELS.get(state, "UNKNOWN")

            self._total_inferences += 1
            self._last_inference_ms = (time.perf_counter() - t0) * 1000

            # Log low-confidence predictions for debugging
            if confidence < settings.prediction_confidence_threshold:
                logger.info(
                    f"Low confidence prediction: {state_label} "
                    f"({confidence:.3f} < {settings.prediction_confidence_threshold}) "
                    f"for {features.pipeline_id}/{features.container_name}"
                )

            return PredictionResult(
                pipeline_id=features.pipeline_id,
                container_id=features.container_id,
                container_name=features.container_name,
                timestamp=features.timestamp,
                state=state,
                confidence=round(confidence, 4),
                features=features,
                state_label=state_label,
            )

        except Exception as e:
            self._last_inference_ms = (time.perf_counter() - t0) * 1000
            logger.error(
                f"Prediction failed for "
                f"{features.pipeline_id}/{features.container_name}: {e}"
            )
            # Safe fallback: report healthy so no remediation is triggered
            return PredictionResult(
                pipeline_id=features.pipeline_id,
                container_id=features.container_id,
                container_name=features.container_name,
                timestamp=features.timestamp,
                state=PredictionState.HEALTHY,
                confidence=0.0,
                features=features,
                state_label="HEALTHY",
            )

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
            "inference_backend":  "asyncio.to_thread",  # v2 marker
        }


# Singleton instance
classifier = Classifier()
