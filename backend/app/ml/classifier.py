"""
Pulse Control Engine — ML Classifier (Random Forest Inference)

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
"""

import numpy as np
import joblib
import logging
from pathlib import Path
from typing import Optional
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
        return self._model is not None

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
        if not self.is_loaded():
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

        try:
            # predict_proba returns shape (1, n_classes)
            probabilities = self._model.predict_proba(feature_array)[0]
            predicted_class = int(np.argmax(probabilities))
            confidence = float(probabilities[predicted_class])

            state = PredictionState(predicted_class)
            state_label = STATE_LABELS.get(state, "UNKNOWN")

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


# Singleton instance
classifier = Classifier()
