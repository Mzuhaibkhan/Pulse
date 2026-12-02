"""Tests for release-gated export and validated backend model bundles."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pytest

_ML_SCRIPTS = Path(__file__).resolve().parents[2] / "ml" / "scripts"
if str(_ML_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_ML_SCRIPTS))

import export_bundle as export_script  # noqa: E402
from app.api.schemas import FeatureVector, PredictionState  # noqa: E402
from app.ml.classifier import Classifier  # noqa: E402
from app.ml.contracts import (  # noqa: E402
    DEFAULT_CONFIDENCE_THRESHOLD,
    FEATURE_ORDER,
    FEATURE_SCHEMA_VERSION,
    PREDICTION_HORIZON_SECONDS,
)


class StubModel:
    """Serializable model with deliberately non-canonical probability columns."""

    def __init__(
        self,
        classes: tuple[int, int, int] = (2, 0, 1),
        probabilities: tuple[float, float, float] = (0.90, 0.05, 0.05),
    ) -> None:
        self.classes_ = np.asarray(classes, dtype=int)
        self.probabilities = probabilities
        self.last_input: np.ndarray | None = None

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        self.last_input = features.copy()
        return np.asarray([self.probabilities], dtype=float)


def make_features(*, raw_pids: int = 0, **overrides: float) -> FeatureVector:
    values = {
        "cpu_1m_avg": 11.0,
        "cpu_5m_avg": 22.0,
        "mem_30s_delta": 33.0,
        "net_rx_1m_std": 44.0,
        "cpu_mem_ratio": 55.0,
        "cpu_current": 66.0,
        "cpu_1m_std": 77.0,
        "memory_utilization_pct": 88.0,
        "raw_cpu": 99.0,
        "raw_memory_mb": 100.0,
        **overrides,
    }
    return FeatureVector(
        pipeline_id="pipeline-1",
        container_id="container-1",
        container_name="web-1",
        timestamp="2026-12-02T00:00:00Z",
        raw_pids=raw_pids,
        **values,
    )


def selected_artifact() -> dict:
    return {
        "model": StubModel(),
        "feature_columns": list(FEATURE_ORDER),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "classes": [0, 1, 2],
        "selected_candidate": "rf_v2",
        "trained_at": "2026-12-02T00:00:00+00:00",
        "sklearn_version": "1.5.1",
    }


def passing_metrics() -> dict:
    return {
        "dataset_hash": "a" * 64,
        "selected_candidate": "rf_v2",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "gates": [{"name": "macro_f1_min", "passed": True, "value": 0.9}],
        "all_gates_passed": True,
    }


@pytest.fixture
def export_paths(tmp_path: Path) -> tuple[Path, Path, Path]:
    model_path = tmp_path / "selected_model.joblib"
    metrics_path = tmp_path / "evaluation_metrics.json"
    output_path = tmp_path / "runtime" / "devops_rf_model.pkl"
    joblib.dump(selected_artifact(), model_path)
    metrics_path.write_text(json.dumps(passing_metrics()), encoding="utf-8")
    return model_path, metrics_path, output_path


def test_export_writes_contract_and_backs_up_previous_model(export_paths):
    model_path, metrics_path, output_path = export_paths
    output_path.parent.mkdir()
    output_path.write_bytes(b"previous-model")

    assert export_script.export_bundle(model_path, metrics_path, output_path) == output_path

    bundle = joblib.load(output_path)
    assert bundle["feature_columns"] == list(FEATURE_ORDER)
    assert bundle["feature_schema_version"] == FEATURE_SCHEMA_VERSION
    assert bundle["classes"] == [0, 1, 2]
    assert bundle["prediction_horizon_seconds"] == PREDICTION_HORIZON_SECONDS
    assert bundle["confidence_threshold"] == DEFAULT_CONFIDENCE_THRESHOLD
    assert bundle["dataset_hash"] == "a" * 64
    assert output_path.with_name(output_path.name + ".bak").read_bytes() == b"previous-model"


def test_export_refuses_failing_gates_without_touching_runtime(export_paths):
    model_path, metrics_path, output_path = export_paths
    output_path.parent.mkdir()
    output_path.write_bytes(b"previous-model")
    metrics = passing_metrics()
    metrics["gates"][0]["passed"] = False
    metrics["all_gates_passed"] = False
    metrics_path.write_text(json.dumps(metrics), encoding="utf-8")

    with pytest.raises(ValueError, match="release gate"):
        export_script.export_bundle(model_path, metrics_path, output_path)

    assert output_path.read_bytes() == b"previous-model"
    assert not output_path.with_name(output_path.name + ".bak").exists()


def test_export_requires_metrics_file(export_paths):
    model_path, metrics_path, output_path = export_paths
    metrics_path.unlink()
    with pytest.raises(ValueError, match="not found"):
        export_script.export_bundle(model_path, metrics_path, output_path)
    assert not output_path.exists()


def test_export_rejects_mismatched_feature_order(export_paths):
    model_path, metrics_path, output_path = export_paths
    selected = selected_artifact()
    selected["feature_columns"] = list(reversed(FEATURE_ORDER))
    joblib.dump(selected, model_path)

    with pytest.raises(ValueError, match="feature order"):
        export_script.export_bundle(model_path, metrics_path, output_path)
    assert not output_path.exists()


def test_export_rolls_back_if_atomic_install_fails(export_paths, monkeypatch):
    model_path, metrics_path, output_path = export_paths
    output_path.parent.mkdir()
    output_path.write_bytes(b"previous-model")
    original_replace = Path.replace

    def fail_temporary_install(source: Path, target: Path) -> Path:
        if source.name.endswith(".tmp"):
            raise OSError("simulated install failure")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_temporary_install)
    with pytest.raises(OSError, match="simulated install failure"):
        export_script.export_bundle(model_path, metrics_path, output_path)

    assert output_path.read_bytes() == b"previous-model"
    assert not output_path.with_name(output_path.name + ".bak").exists()
    assert not list(output_path.parent.glob("*.tmp"))


def test_classifier_loads_exported_bundle_and_uses_exact_feature_order(export_paths):
    model_path, metrics_path, output_path = export_paths
    export_script.export_bundle(model_path, metrics_path, output_path)
    classifier = Classifier()
    classifier._model_path = str(output_path)

    classifier.load_model()
    result = classifier.predict(make_features())

    assert classifier.is_loaded()
    assert classifier.get_stats()["feature_schema_version"] == FEATURE_SCHEMA_VERSION
    assert result.state == PredictionState.IMPENDING_CRASH
    assert result.confidence == pytest.approx(0.90)
    model = classifier._model
    assert model is not None
    assert model.last_input is not None
    assert model.last_input.shape == (1, len(FEATURE_ORDER))
    assert model.last_input[0].tolist() == [getattr(make_features(), name) for name in FEATURE_ORDER]


def test_classifier_rejects_incomplete_bundle_and_keeps_safe_fallback(tmp_path):
    path = tmp_path / "invalid.pkl"
    bundle = selected_artifact()
    bundle.update(
        prediction_horizon_seconds=PREDICTION_HORIZON_SECONDS,
        confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
    )
    del bundle["confidence_threshold"]
    joblib.dump(bundle, path)
    classifier = Classifier()
    classifier._model_path = str(path)

    classifier.load_model()
    result = classifier.predict(make_features())

    assert not classifier.is_loaded()
    assert result.state == PredictionState.HEALTHY
    assert result.confidence == 1.0
    assert not classifier.should_alert(result)


@pytest.mark.parametrize(
    "field,value",
    [
        ("prediction_horizon_seconds", 60.0),
        ("confidence_threshold", 0.5),
        ("confidence_threshold", float("nan")),
        ("feature_schema_version", 99),
    ],
)
def test_classifier_rejects_mismatched_bundle_contract(tmp_path, field, value):
    path = tmp_path / "invalid.pkl"
    bundle = selected_artifact()
    bundle.update(
        prediction_horizon_seconds=PREDICTION_HORIZON_SECONDS,
        confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
    )
    bundle[field] = value
    joblib.dump(bundle, path)
    classifier = Classifier()
    classifier._model_path = str(path)

    classifier.load_model()

    assert not classifier.is_loaded()


def test_classifier_adopts_legacy_bare_model(tmp_path):
    path = tmp_path / "legacy.pkl"
    joblib.dump(StubModel(), path)
    classifier = Classifier()
    classifier._model_path = str(path)

    classifier.load_model()
    result = classifier.predict(make_features())

    assert classifier.is_loaded()
    assert classifier.get_stats()["feature_schema_version"] == 1
    assert result.state == PredictionState.IMPENDING_CRASH
    assert classifier._model is not None
    assert classifier._model.last_input.shape == (1, 5)


def test_classifier_aligns_noncanonical_model_class_order(tmp_path):
    path = tmp_path / "bundle.pkl"
    bundle = selected_artifact()
    bundle.update(
        prediction_horizon_seconds=PREDICTION_HORIZON_SECONDS,
        confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
    )
    joblib.dump(bundle, path)
    classifier = Classifier()
    classifier._model_path = str(path)
    classifier.load_model()

    result = classifier.predict(make_features())

    assert result.state == PredictionState.IMPENDING_CRASH
    assert result.confidence == pytest.approx(0.90)


def test_nonfinite_probabilities_fail_closed(tmp_path):
    path = tmp_path / "bundle.pkl"
    bundle = selected_artifact()
    bundle["model"] = StubModel(probabilities=(float("nan"), 0.05, 0.05))
    bundle.update(
        prediction_horizon_seconds=PREDICTION_HORIZON_SECONDS,
        confidence_threshold=DEFAULT_CONFIDENCE_THRESHOLD,
    )
    joblib.dump(bundle, path)
    classifier = Classifier()
    classifier._model_path = str(path)
    classifier.load_model()

    result = classifier.predict(make_features())

    assert result.state == PredictionState.HEALTHY
    assert result.confidence == 0.0
    assert not classifier.should_alert(result)


def test_alert_requires_crash_state_and_contract_confidence():
    classifier = Classifier()
    features = make_features()
    low_confidence = classifier.predict(features)
    assert not classifier.should_alert(low_confidence)

    classifier._model = StubModel(probabilities=(0.75, 0.05, 0.20))
    classifier._model_classes = np.asarray([2, 0, 1])
    crash = classifier.predict(features)
    assert crash.state == PredictionState.IMPENDING_CRASH
    assert classifier.should_alert(crash)

    crash.confidence = DEFAULT_CONFIDENCE_THRESHOLD - 0.01
    assert not classifier.should_alert(crash)
