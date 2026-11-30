"""Unit tests for leakage-safe model selection (``ml/scripts/train_model.py``).

Focus is on the pure decision logic the plan depends on — crash/false-alarm/Brier/
ECE metrics, gate evaluation, candidate selection, and the run-scoped feature
matrix builder — plus a fast end-to-end ``run_selection`` on a tiny synthetic,
separable dataset to prove the manifest + candidate + persist wiring holds.
"""

from __future__ import annotations

import os
import sys

import joblib
import numpy as np
import pandas as pd
import pytest

# Make the offline ml/scripts modules importable.
_ML_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "ml", "scripts")
if _ML_SCRIPTS not in sys.path:
    sys.path.insert(0, os.path.abspath(_ML_SCRIPTS))

pytest.importorskip("sklearn")

import split_data as sd  # noqa: E402
import train_model as tm  # noqa: E402


FAMILIES = ("cpu_spike", "mem_leak")


# ── Pure metric helpers ──────────────────────────────────────────────────────

def test_crash_metrics_binary_pos_label():
    y_true = np.array([0, 2, 2, 1])
    y_pred = np.array([2, 2, 0, 1])  # 1 TP, 1 FP, 1 FN for class 2
    precision, recall = tm.crash_metrics(y_true, y_pred)
    assert precision == pytest.approx(0.5)
    assert recall == pytest.approx(0.5)


def test_false_alarms_per_hour_counts_only_non_crash():
    y_true = np.array([0, 1, 2, 0])
    y_pred = np.array([2, 2, 2, 0])  # two false alarms (rows 0 and 1)
    assert tm.false_alarms_per_hour(y_true, y_pred, hours=2.0) == pytest.approx(1.0)
    # Zero hours never divides by zero.
    assert tm.false_alarms_per_hour(y_true, y_pred, hours=0.0) == 0.0


def test_multiclass_brier_zero_for_perfect_proba():
    classes = [0, 1, 2]
    y = np.array([1, 2])
    proba = np.array([[0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    assert tm.multiclass_brier(y, proba, classes) == pytest.approx(0.0)


def test_expected_calibration_error_zero_when_confident_and_correct():
    y = np.array([0, 1, 2])
    proba = np.eye(3)  # fully confident, fully correct
    assert tm.expected_calibration_error(y, proba) == pytest.approx(0.0)


def test_container_hours_from_run_spans():
    df = pd.DataFrame(
        {
            tm.RUN_COLUMN: ["r1", "r1", "r2", "r2"],
            tm.TIMESTAMP_COLUMN: pd.to_datetime(
                [
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T01:00:00Z",  # r1 spans 1h
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:30:00Z",  # r2 spans 0.5h
                ]
            ),
        }
    )
    assert tm.container_hours(df) == pytest.approx(1.5)


def test_gates_passed_thresholds():
    assert tm.gates_passed(
        crash_recall=tm.GATE_CRASH_RECALL,
        crash_precision=tm.GATE_CRASH_PRECISION,
        fa_per_hour=tm.GATE_FALSE_ALARMS_PER_HOUR,
    )
    assert not tm.gates_passed(0.5, 0.9, 0.0)  # recall too low
    assert not tm.gates_passed(0.9, 0.5, 0.0)  # precision too low
    assert not tm.gates_passed(0.9, 0.9, 5.0)  # too many false alarms


# ── Selection logic ──────────────────────────────────────────────────────────

def test_select_candidate_prefers_gate_passing():
    results = [
        {"name": "a", "gates_passed": False, "val_macro_f1": 0.95, "cv_macro_f1": 0.9},
        {"name": "b", "gates_passed": True, "val_macro_f1": 0.80, "cv_macro_f1": 0.8},
        {"name": "c", "gates_passed": True, "val_macro_f1": 0.85, "cv_macro_f1": 0.7},
    ]
    assert tm.select_candidate(results)["name"] == "c"


def test_select_candidate_falls_back_when_none_pass():
    results = [
        {"name": "a", "gates_passed": False, "val_macro_f1": 0.40, "cv_macro_f1": 0.4},
        {"name": "b", "gates_passed": False, "val_macro_f1": 0.60, "cv_macro_f1": 0.3},
    ]
    assert tm.select_candidate(results)["name"] == "b"


def test_matrix_raises_on_missing_feature_column():
    df = pd.DataFrame({tm.RUN_COLUMN: ["r"], tm.TARGET_COLUMN: [0], "cpu_1m_avg": [1.0]})
    with pytest.raises(ValueError, match="Missing feature columns"):
        tm._matrix(df, ["cpu_1m_avg", "not_a_real_feature"])


# ── End-to-end selection on a tiny separable dataset ─────────────────────────

def _make_labeled_df(runs_per_family: int = 8, rows_per_run: int = 12) -> pd.DataFrame:
    """Class-informative features so the pipeline runs and learns quickly."""
    rng = np.random.default_rng(3)
    feature_columns = list(dict.fromkeys(tm.V1_FEATURES + tm.V2_FEATURES))
    records = []
    for family in FAMILIES:
        for idx in range(runs_per_family):
            run_id = f"standard-{family}-{idx:04d}"
            for r in range(rows_per_run):
                label = r % len(sd.REQUIRED_CLASSES)
                row = {
                    tm.RUN_COLUMN: run_id,
                    sd.SCENARIO_COLUMN: family,
                    "timestamp": pd.Timestamp("2026-01-01", tz="UTC")
                    + pd.Timedelta(seconds=r),
                    tm.TARGET_COLUMN: label,
                }
                for col in feature_columns:
                    row[col] = label * 2.0 + float(rng.normal(scale=0.3))
                records.append(row)
    return pd.DataFrame(records)


def test_run_selection_end_to_end(tmp_path):
    df = _make_labeled_df()
    data_path = tmp_path / "labeled.csv"
    df.to_csv(data_path, index=False)

    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    manifest = sd.build_manifest(
        df, assignments, seed=sd.DEFAULT_SEED, fractions=sd.SPLIT_FRACTIONS
    )
    manifest_path = tmp_path / "split_manifest.json"
    sd.write_manifest(manifest, manifest_path)

    out_dir = tmp_path / "models"
    record = tm.run_selection(
        data_path, manifest_path, out_dir, search_budget=8, cv_folds=2
    )

    # Selection record reports a single, bounded final-test macro-F1.
    assert 0.0 <= record["test"]["macro_f1"] <= 1.0
    assert record["selected_candidate"] in {c["name"] for c in record["candidates"]}
    assert record["dataset_hash"] == manifest["dataset_hash"]

    # Persisted artifacts exist and the bundle carries its feature contract.
    bundle = joblib.load(out_dir / "selected_model.joblib")
    assert set(bundle["feature_columns"]) <= set(df.columns)
    assert bundle["feature_schema_version"] in (1, 2)
    assert bundle["selected_candidate"] == record["selected_candidate"]
    assert (out_dir / "model_selection.json").exists()


def test_run_selection_rejects_hash_drift(tmp_path):
    df = _make_labeled_df(runs_per_family=6)
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    manifest = sd.build_manifest(
        df, assignments, seed=sd.DEFAULT_SEED, fractions=sd.SPLIT_FRACTIONS
    )
    manifest_path = tmp_path / "split_manifest.json"
    sd.write_manifest(manifest, manifest_path)

    # Data changed after the manifest was built -> fingerprint verification fails.
    drifted = df.copy()
    drifted.loc[0, tm.V1_FEATURES[0]] += 100.0
    data_path = tmp_path / "drifted.csv"
    drifted.to_csv(data_path, index=False)

    with pytest.raises(ValueError, match="hash mismatch"):
        tm.run_selection(data_path, manifest_path, tmp_path / "models")
