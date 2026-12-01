"""Export a release-gated v2 model bundle to the backend runtime path.

The selected training artifact is never deployed directly. Export requires a
complete evaluation report with every release gate passing, validates the
model contract, and atomically replaces the runtime artifact after backing up
the previous model.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import joblib

# Keep direct execution (python ml/scripts/export_bundle.py) working.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.ml.contracts import (  # noqa: E402
    CLASS_LABELS,
    DEFAULT_CONFIDENCE_THRESHOLD,
    FEATURE_ORDER,
    FEATURE_SCHEMA_VERSION,
    PREDICTION_HORIZON_SECONDS,
)

CANONICAL_CLASSES = sorted(CLASS_LABELS)
DATASET_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _required_text(record: dict[str, Any], key: str, source: Path) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{source}: {key!r} must be a non-empty string")
    return value


def _canonical_classes(values: object) -> list[int]:
    if not isinstance(values, Iterable) or isinstance(values, (str, bytes)):
        raise ValueError("classes must be a sequence of integer IDs")
    try:
        numeric = [float(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise ValueError("classes must contain numeric integer IDs") from exc
    if any(not math.isfinite(value) or not value.is_integer() for value in numeric):
        raise ValueError("classes must contain finite integer IDs")
    class_ids = [int(value) for value in numeric]
    if sorted(class_ids) != CANONICAL_CLASSES:
        raise ValueError(f"classes must be exactly {CANONICAL_CLASSES}")
    return class_ids


def load_passing_metrics(path: Path) -> dict[str, Any]:
    """Load evaluation metrics and fail closed unless every gate passed."""
    if not path.is_file():
        raise ValueError(f"Evaluation metrics file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read evaluation metrics {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: evaluation metrics must be a JSON object")
    if payload.get("all_gates_passed") is not True:
        raise ValueError(f"{path}: release gates have not all passed")

    gates = payload.get("gates")
    if not isinstance(gates, list) or not gates:
        raise ValueError(f"{path}: release gate report is missing or empty")
    for gate in gates:
        if not isinstance(gate, dict) or gate.get("passed") is not True:
            raise ValueError(f"{path}: release gate report contains a failing gate")

    dataset_hash = _required_text(payload, "dataset_hash", path)
    if not DATASET_HASH_PATTERN.fullmatch(dataset_hash):
        raise ValueError(f"{path}: dataset_hash must be a 64-character SHA-256 hex digest")
    return payload


def build_export_bundle(selected_path: Path, metrics: dict[str, Any]) -> dict[str, Any]:
    """Validate the selected artifact and build the self-describing runtime bundle."""
    if not selected_path.is_file():
        raise ValueError(f"Selected model file not found: {selected_path}")
    try:
        selected = joblib.load(selected_path)
    except Exception as exc:
        raise ValueError(f"Could not load selected model {selected_path}: {exc}") from exc
    if not isinstance(selected, dict):
        raise ValueError(f"{selected_path}: selected model must be a metadata bundle")

    required = (
        "model",
        "feature_columns",
        "feature_schema_version",
        "classes",
        "selected_candidate",
        "trained_at",
        "sklearn_version",
    )
    missing = [key for key in required if key not in selected]
    if missing:
        raise ValueError(f"{selected_path}: missing bundle fields: {missing}")

    model = selected["model"]
    if not callable(getattr(model, "predict_proba", None)):
        raise ValueError(f"{selected_path}: model does not provide predict_proba()")
    model_classes = getattr(model, "classes_", None)
    _canonical_classes(model_classes)

    schema_version = selected["feature_schema_version"]
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version != FEATURE_SCHEMA_VERSION
    ):
        raise ValueError(
            f"{selected_path}: only feature schema v{FEATURE_SCHEMA_VERSION} can be exported"
        )
    feature_columns = selected["feature_columns"]
    if not isinstance(feature_columns, (list, tuple)) or list(feature_columns) != list(FEATURE_ORDER):
        raise ValueError(f"{selected_path}: feature order does not match the canonical v2 contract")
    _canonical_classes(selected["classes"])

    candidate = _required_text(selected, "selected_candidate", selected_path)
    if metrics.get("selected_candidate") != candidate:
        raise ValueError("Selected candidate does not match the passing evaluation report")
    if metrics.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
        raise ValueError("Passing evaluation report is not for feature schema v2")

    return {
        "model": model,
        "feature_columns": list(FEATURE_ORDER),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "classes": CANONICAL_CLASSES,
        "prediction_horizon_seconds": PREDICTION_HORIZON_SECONDS,
        "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
        "dataset_hash": metrics["dataset_hash"],
        "selected_candidate": candidate,
        "trained_at": _required_text(selected, "trained_at", selected_path),
        "sklearn_version": _required_text(selected, "sklearn_version", selected_path),
    }


def export_bundle(selected_path: Path, metrics_path: Path, output_path: Path) -> Path:
    """Atomically install a validated bundle, retaining the previous model as .bak."""
    metrics = load_passing_metrics(metrics_path)
    bundle = build_export_bundle(selected_path, metrics)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists() and output_path.is_dir():
        raise ValueError(f"Runtime model output is a directory: {output_path}")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    backup_path = output_path.with_name(output_path.name + ".bak")
    moved_previous = False
    try:
        joblib.dump(bundle, temporary_path)
        if output_path.exists():
            output_path.replace(backup_path)
            moved_previous = True
        try:
            temporary_path.replace(output_path)
        except Exception:
            if moved_previous and backup_path.exists():
                backup_path.replace(output_path)
                moved_previous = False
            raise
    finally:
        temporary_path.unlink(missing_ok=True)
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export a release-gated backend model bundle")
    parser.add_argument("--model", default="models/selected_model.joblib")
    parser.add_argument("--metrics", default="reports/evaluation_metrics.json")
    parser.add_argument("--output", default="backend/app/ml/models/devops_rf_model.pkl")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = export_bundle(Path(args.model), Path(args.metrics), Path(args.output))
    print(f"Exported gated model bundle -> {output}")
    print(f"Previous runtime model backup -> {output.with_name(output.name + '.bak')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
