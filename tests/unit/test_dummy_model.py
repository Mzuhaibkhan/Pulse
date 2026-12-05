"""
Pulse — Unit Tests: Placeholder Model (backend/scripts/create_dummy_model.py)

The backend image trains this model at build time when no real model is
present, and the E2E suite depends on it predicting IMPENDING_CRASH for
the injected crash pattern. These tests pin that behaviour so a change to
the labelling rules cannot silently break remediation in CI.

Run:
    pytest tests/unit/test_dummy_model.py -v
"""

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier

# sys.path is configured by the root conftest.py — backend/ is importable.
from app.api.schemas import MetricData, MetricPayload, PredictionState
from app.ingestion.feature_engine import FeatureEngine
from app.ml.classifier import FEATURE_ORDER, Classifier
from app.ml.contracts import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    FEATURE_ORDER as V2_FEATURE_ORDER,
    FEATURE_SCHEMA_VERSION,
    PREDICTION_HORIZON_SECONDS,
)
from scripts.create_dummy_model import FEATURE_NAMES, build_model, label_features


@pytest.fixture(scope="module")
def model():
    return build_model()


def _predict(model, vector):
    probabilities = model.predict_proba(np.array([vector]))[0]
    predicted = int(np.argmax(probabilities))
    return PredictionState(predicted), float(probabilities[predicted])


def test_feature_order_matches_classifier():
    assert FEATURE_NAMES == FEATURE_ORDER


def test_v2_bundle_fixture_loads_canonical_contract():
    """Released bundles use 17 features while the build-time dummy stays v1."""
    rng = np.random.default_rng(42)
    matrix = rng.uniform(0, 100, size=(200, len(V2_FEATURE_ORDER)))
    labels = np.concatenate(([0, 1, 2], label_features(matrix[3:, :5])))
    model = RandomForestClassifier(n_estimators=5, random_state=42).fit(matrix, labels)
    classifier = Classifier()
    classifier._load_bundle({
        "model": model,
        "feature_columns": list(V2_FEATURE_ORDER),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "classes": [0, 1, 2],
        "prediction_horizon_seconds": PREDICTION_HORIZON_SECONDS,
        "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
    })

    assert classifier._feature_schema_version == FEATURE_SCHEMA_VERSION
    assert classifier._feature_columns == tuple(V2_FEATURE_ORDER)
    assert classifier._model_classes.tolist() == [0, 1, 2]
    assert len(FEATURE_ORDER) == 5  # Legacy compatibility remains explicit.


def test_classes_match_prediction_states(model):
    assert list(model.classes_) == [s.value for s in PredictionState]


def test_crash_pattern_predicts_impending_crash(model):
    """Feature vector produced by the E2E crash injection (90–94% CPU, +225 MB)."""
    state, confidence = _predict(model, [92.0, 92.0, 225.0, 0.0, 1.7])
    assert state == PredictionState.IMPENDING_CRASH
    assert confidence >= 0.7


def test_idle_container_predicts_healthy(model):
    state, confidence = _predict(model, [20.0, 20.0, 0.0, 1000.0, 0.8])
    assert state == PredictionState.HEALTHY
    assert confidence >= 0.7


def test_flat_high_cpu_predicts_transient_spike(model):
    """High CPU without memory growth is load, not an impending crash."""
    state, _ = _predict(model, [95.0, 95.0, 0.0, 0.0, 1.1])
    assert state == PredictionState.TRANSIENT_SPIKE


def test_build_is_deterministic():
    vector = np.array([[85.0, 80.0, 120.0, 5000.0, 1.5]])
    first = build_model().predict_proba(vector)
    second = build_model().predict_proba(vector)
    # n_jobs=-1 parallel averaging can reorder float sums (~1e-17 noise).
    np.testing.assert_allclose(first, second, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("cpu,samples", [(90.0, 40), (95.0, 60)])
def test_e2e_feature_sequences_trigger_crash(model, cpu, samples):
    """Both E2E patterns stay above the action threshold after warm-up.

    v2 windows are elapsed-time based, so payloads advance a real timestamp.
    At a 3s cadence the 60s warm-up needs 20 samples, and a +25 MB/sample ramp
    produces a 30-second memory delta of 10 steps x 25 MB = 250 MB.
    """
    engine = FeatureEngine()
    classifier = Classifier()
    classifier._model = model
    predictions = []

    base = datetime(2026, 10, 3, tzinfo=timezone.utc)
    interval = 3  # seconds
    warmup_samples = int(60 // interval)  # first eligible index (elapsed >= 60s)

    for i in range(samples):
        memory = float(800 + i * 25)
        payload = MetricPayload(
            pipeline_id="e2e-test-pipeline",
            container_id="e2e-test-container",
            container_name="e2e-test-web",
            timestamp=base + timedelta(seconds=i * interval),
            metrics=MetricData(
                cpu_usage_pct=cpu + float(i % 5),
                memory_usage_mb=memory,
                memory_limit_mb=2048.0,
                memory_usage_pct=round(memory / 2048.0 * 100, 2),
                disk_read_bytes=0,
                disk_write_bytes=0,
                network_rx_bytes=1_000_000,
                network_tx_bytes=0,
                tcp_connections=2,
                packet_drops=0,
                pids_current=5,
            ),
        )
        features = engine.ingest(payload)
        if features is not None:
            assert features.mem_30s_delta == 250.0
            predictions.append(classifier.predict(features))

    assert len(predictions) == samples - warmup_samples
    assert len(predictions) > 0
    for prediction in predictions:
        assert prediction.state == PredictionState.IMPENDING_CRASH
        assert prediction.confidence >= 0.7


def test_docker_build_entry_point_saves_and_preserves_model(tmp_path):
    """Run the Dockerfile's Python command without invoking Docker itself."""
    backend = Path(__file__).resolve().parents[2] / "backend"
    prefix = 'RUN python -c "'
    command = next(
        line[len(prefix):-1]
        for line in (backend / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith(prefix)
    )
    env = {**os.environ, "PYTHONPATH": str(backend)}

    def run_entry_point():
        subprocess.run(
            [sys.executable, "-c", command], cwd=tmp_path, env=env,
            capture_output=True, text=True, check=True, timeout=30,
        )

    run_entry_point()
    artifact = tmp_path / "app/ml/models/devops_rf_model.pkl"
    loaded = joblib.load(artifact)
    state, confidence = _predict(loaded, [92.0, 92.0, 225.0, 0.0, 1.7])
    assert state == PredictionState.IMPENDING_CRASH
    assert confidence >= 0.7

    before = artifact.stat().st_mtime_ns
    run_entry_point()
    assert artifact.stat().st_mtime_ns == before
