"""
Pulse — Unit Tests: ML Classifier (Phase 5.3)

Tests the Classifier in isolation using synthetic scikit-learn models
instead of loading the real .pkl file from disk.

All tests run with plain pytest in <1 second.

Run:
    pytest tests/unit/test_classifier.py -v

Coverage areas:
  - Fallback behaviour when no model is loaded (HEALTHY, confidence=1.0)
  - HEALTHY prediction from a real trained model
  - TRANSIENT_SPIKE prediction
  - IMPENDING_CRASH prediction
  - Low-confidence log warning (mocked settings threshold)
  - predict_async() returns same result as predict()
  - get_stats() fields and types
  - Prediction exception fallback (corrupted model)
"""

import pytest
import asyncio
from datetime import datetime, timezone

import numpy as np
from unittest.mock import MagicMock, patch

# sys.path is configured by the root conftest.py — no manual bootstrap needed.

from app.ml.classifier import Classifier, FEATURE_ORDER
from app.ml.contracts import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    FEATURE_ORDER as V2_FEATURE_ORDER,
    FEATURE_SCHEMA_VERSION,
    PREDICTION_HORIZON_SECONDS,
)
from app.api.schemas import (
    FeatureVector,
    PredictionResult,
    PredictionState,
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def make_features(
    pipeline_id:   str   = "test-pipeline",
    container_id:  str   = "c1",
    container_name: str  = "web-1",
    cpu_1m_avg:    float = 10.0,
    cpu_5m_avg:    float = 10.0,
    mem_30s_delta: float = 0.0,
    net_rx_1m_std: float = 0.0,
    cpu_mem_ratio: float = 0.4,
    raw_cpu:       float = 10.0,
    raw_memory_mb: float = 200.0,
    raw_memory_pct: float = 10.0,
    timestamp: datetime | str = "2026-10-03T00:00:00Z",
) -> FeatureVector:
    return FeatureVector(
        pipeline_id=pipeline_id,
        container_id=container_id,
        container_name=container_name,
        timestamp=timestamp,
        cpu_1m_avg=cpu_1m_avg,
        cpu_5m_avg=cpu_5m_avg,
        mem_30s_delta=mem_30s_delta,
        net_rx_1m_std=net_rx_1m_std,
        cpu_mem_ratio=cpu_mem_ratio,
        raw_cpu=raw_cpu,
        raw_memory_mb=raw_memory_mb,
        raw_memory_pct=raw_memory_pct,
    )


def make_mock_model(class_index: int, confidence: float = 0.95) -> MagicMock:
    """Build a mock sklearn model that always predicts a fixed class."""
    n_classes = 3
    proba = np.zeros(n_classes)
    proba[class_index] = confidence
    remainder = (1.0 - confidence) / (n_classes - 1)
    for i in range(n_classes):
        if i != class_index:
            proba[i] = remainder

    model = MagicMock()
    model.predict_proba.return_value = np.array([proba])
    model.classes_ = [0, 1, 2]
    return model


# ══════════════════════════════════════════════════════════════════════════════
# Classifier tests
# ══════════════════════════════════════════════════════════════════════════════

class TestClassifier:

    # ── Fallback (no model loaded) ────────────────────────────────────────────

    def test_fallback_when_no_model_returns_healthy(self):
        """No model loaded → predict() must return HEALTHY with confidence 1.0."""
        clf = Classifier()
        assert clf._model is None

        fv = make_features()
        result = clf.predict(fv)

        assert result.state == PredictionState.HEALTHY
        assert result.confidence == pytest.approx(1.0)
        assert result.pipeline_id  == "test-pipeline"
        assert result.container_id == "c1"

    def test_fallback_preserves_context_fields(self):
        """Fallback result must carry the correct pipeline/container/timestamp."""
        clf = Classifier()
        fv = make_features(pipeline_id="prod", container_id="db-1", container_name="postgres")
        result = clf.predict(fv)

        assert result.pipeline_id  == "prod"
        assert result.container_id == "db-1"
        assert result.container_name == "postgres"
        assert result.timestamp == datetime(2026, 10, 3, tzinfo=timezone.utc)
        assert result.state_label == "HEALTHY"

    def test_prediction_normalizes_string_timestamp(self):
        clf = Classifier()
        clf._model = make_mock_model(class_index=0)

        result = clf.predict(make_features())

        assert result.timestamp == datetime(2026, 10, 3, tzinfo=timezone.utc)

    def test_prediction_preserves_datetime_timestamp(self):
        clf = Classifier()
        timestamp = datetime(2026, 10, 3, tzinfo=timezone.utc)

        result = clf.predict(make_features(timestamp=timestamp))

        assert result.timestamp is timestamp

    # ── HEALTHY prediction ────────────────────────────────────────────────────

    def test_healthy_prediction(self):
        """Mock model predicting class 0 → HEALTHY with correct confidence."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=0, confidence=0.97)

        result = clf.predict(make_features(cpu_1m_avg=5.0, mem_30s_delta=0.0))

        assert result.state == PredictionState.HEALTHY
        assert result.confidence == pytest.approx(0.97, rel=1e-3)
        assert result.state_label == "HEALTHY"

    # ── TRANSIENT_SPIKE prediction ────────────────────────────────────────────

    def test_transient_spike_prediction(self):
        """Mock model predicting class 1 → TRANSIENT_SPIKE."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=1, confidence=0.88)

        result = clf.predict(make_features(cpu_1m_avg=85.0, mem_30s_delta=2.0))

        assert result.state == PredictionState.TRANSIENT_SPIKE
        assert result.confidence == pytest.approx(0.88, rel=1e-3)
        assert result.state_label == "TRANSIENT_SPIKE"

    # ── IMPENDING_CRASH prediction ────────────────────────────────────────────

    def test_impending_crash_prediction(self):
        """Mock model predicting class 2 → IMPENDING_CRASH."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=2, confidence=0.94)

        result = clf.predict(
            make_features(cpu_1m_avg=95.0, mem_30s_delta=50.0, net_rx_1m_std=1e6)
        )

        assert result.state == PredictionState.IMPENDING_CRASH
        assert result.confidence == pytest.approx(0.94, rel=1e-3)
        assert result.state_label == "IMPENDING_CRASH"

    # ── Feature extraction order ──────────────────────────────────────────────

    def test_feature_extraction_order(self):
        """predict() must call predict_proba() with features in FEATURE_ORDER."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=0)

        fv = make_features(
            cpu_1m_avg=11.0,
            cpu_5m_avg=22.0,
            mem_30s_delta=33.0,
            net_rx_1m_std=44.0,
            cpu_mem_ratio=55.0,
        )
        clf.predict(fv)

        # Extract the actual array passed to predict_proba
        call_args = clf._model.predict_proba.call_args
        input_array = call_args[0][0]   # positional arg[0], first row

        expected = [
            getattr(fv, name) for name in FEATURE_ORDER
        ]
        assert list(input_array[0]) == pytest.approx(expected)

    # ── Low confidence logging ────────────────────────────────────────────────

    def test_v2_bundle_uses_exact_feature_order_and_canonical_class_mapping(self):
        """A shuffled model class array must not change the public class mapping."""
        model = make_mock_model(class_index=0, confidence=0.90)
        model.classes_ = np.asarray([2, 0, 1])
        model.predict_proba.return_value = np.array([[0.90, 0.05, 0.05]])
        clf = Classifier()
        clf._load_bundle({
            "model": model,
            "feature_columns": list(V2_FEATURE_ORDER),
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "classes": [0, 1, 2],
            "prediction_horizon_seconds": PREDICTION_HORIZON_SECONDS,
            "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
        })

        result = clf.predict(make_features())

        assert result.state == PredictionState.IMPENDING_CRASH
        assert result.confidence == pytest.approx(0.90)
        assert clf.should_alert(result)
        input_array = model.predict_proba.call_args.args[0]
        assert input_array.shape == (1, len(V2_FEATURE_ORDER))
        assert len(V2_FEATURE_ORDER) == 17

    def test_v2_bundle_rejects_reordered_features(self):
        clf = Classifier()
        bundle = {
            "model": make_mock_model(class_index=0),
            "feature_columns": list(reversed(V2_FEATURE_ORDER)),
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "classes": [0, 1, 2],
            "prediction_horizon_seconds": PREDICTION_HORIZON_SECONDS,
            "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
        }
        with pytest.raises(ValueError, match="feature order"):
            clf._load_bundle(bundle)
        assert not clf.is_loaded()

    def test_low_confidence_does_not_crash(self):
        """Low confidence prediction must still return a valid result (no exception)."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=0, confidence=0.40)

        with patch("app.ml.classifier.settings") as mock_settings:
            mock_settings.prediction_confidence_threshold = 0.70
            result = clf.predict(make_features())

        # Still returns a valid result even at low confidence
        assert isinstance(result, PredictionResult)
        assert result.confidence < 0.70

    # ── Exception / corrupted model fallback ─────────────────────────────────

    def test_exception_during_inference_returns_healthy_fallback(self):
        """If predict_proba() raises, predict() must return HEALTHY (safe fallback)."""
        clf = Classifier()
        clf._model = MagicMock()
        clf._model.predict_proba.side_effect = RuntimeError("Corrupted model")

        result = clf.predict(make_features())

        assert result.state == PredictionState.HEALTHY
        assert result.confidence == pytest.approx(0.0)  # 0.0 signals an error fallback

    # ── predict_async ─────────────────────────────────────────────────────────

    def test_predict_async_returns_same_result_as_predict(self):
        """predict_async() must produce the same PredictionResult as predict()."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=2, confidence=0.91)

        fv = make_features(cpu_1m_avg=90.0)

        sync_result  = clf.predict(fv)
        async_result = asyncio.run(clf.predict_async(fv))

        assert async_result.state      == sync_result.state
        assert async_result.confidence == pytest.approx(sync_result.confidence, rel=1e-4)
        assert async_result.state_label == sync_result.state_label

    # ── Stats ─────────────────────────────────────────────────────────────────

    def test_get_stats_fields(self):
        """get_stats() must return a dict with all expected keys and correct types."""
        clf = Classifier()
        stats = clf.get_stats()

        assert isinstance(stats["model_loaded"],      bool)
        assert isinstance(stats["total_inferences"],  int)
        assert isinstance(stats["last_inference_ms"], float)
        assert isinstance(stats["model_path"],        str)
        assert isinstance(stats["inference_backend"], str)
        assert stats["model_loaded"] is False   # no model loaded

    def test_total_inferences_increments(self):
        """total_inferences must increment by 1 for each successful predict() call."""
        clf = Classifier()
        clf._model = make_mock_model(class_index=0)

        before = clf.get_stats()["total_inferences"]
        clf.predict(make_features())
        clf.predict(make_features())
        after = clf.get_stats()["total_inferences"]

        assert after - before == 2

    def test_is_loaded_false_when_no_model(self):
        clf = Classifier()
        assert clf.is_loaded() is False

    def test_is_loaded_true_after_setting_model(self):
        clf = Classifier()
        clf._model = make_mock_model(class_index=0)
        assert clf.is_loaded() is True

    def test_none_model_safe_fallback_when_is_loaded_bypassed(self):
        """Even if is_loaded() returns True when _model is None, predict() must not crash."""
        clf = Classifier()
        clf._model = None
        with patch.object(clf, "is_loaded", return_value=True):
            result = clf.predict(make_features())
            assert result.state == PredictionState.HEALTHY
            assert result.confidence == pytest.approx(1.0)

    def test_model_without_predict_proba_returns_healthy_fallback(self):
        """If _model does not have predict_proba, predict() safely returns HEALTHY."""
        clf = Classifier()
        clf._model = object()  # Plain object without predict_proba
        assert clf.is_loaded() is False
        result = clf.predict(make_features())
        assert result.state == PredictionState.HEALTHY
        assert result.confidence == pytest.approx(1.0)
