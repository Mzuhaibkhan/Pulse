"""Tests for Part 6 evaluation metrics and synthetic release gates."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd
import pytest

_ML_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "ml", "scripts")
if _ML_SCRIPTS not in sys.path:
    sys.path.insert(0, os.path.abspath(_ML_SCRIPTS))

pytest.importorskip("sklearn")

import evaluation_metrics as em  # noqa: E402


class _DummyModel:
    classes_ = np.array([2, 0, 1])  # deliberately non-canonical order

    def predict_proba(self, X):
        # Columns correspond to classes_ above: crash, healthy, transient.
        return np.tile(np.array([0.8, 0.1, 0.1]), (len(X), 1))


def _frame() -> pd.DataFrame:
    rows = []
    for run in ("r1", "r2"):
        for second in (0, 60, 120, 150, 240, 300):
            rows.append(
                {
                    "run_id": run,
                    "pipeline_id": "pipe",
                    "container_id": f"container-{run}",
                    "instance_id": f"instance-{run}",
                    "timestamp": pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(seconds=second),
                    "system_state": 2 if second < 180 else 0,
                    "scenario_id": "cpu_crash" if run == "r1" else "steady",
                    "cpu_usage_pct": 95.0 if run == "r1" else 10.0,
                    "cpu_1m_std": 20.0 if run == "r1" else 1.0,
                    "memory_limit_mb": 512.0 if run == "r1" else 2048.0,
                    "network_rx_bytes": np.nan if run == "r1" else 100.0,
                }
            )
    return pd.DataFrame(rows)


def _events() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "event_id": ["e1", "e2"],
            "run_id": ["r1", "r2"],
            "pipeline_id": ["pipe", "pipe"],
            "container_id": ["container-r1", "container-r2"],
            "instance_id": ["instance-r1", "instance-r2"],
            "event_time": [
                pd.Timestamp("2026-01-01T00:03:00Z"),
                pd.Timestamp("2026-01-01T00:03:00Z"),
            ],
            "event_type": ["crash", "crash"],
            "source": ["synthetic", "synthetic"],
        }
    )


def test_class_probabilities_aligns_classes_and_applies_action_threshold():
    proba, pred, alerts = em.class_probabilities(_DummyModel(), np.zeros((2, 1)))
    assert proba.shape == (2, 3)
    assert np.allclose(proba, [[0.1, 0.1, 0.8]] * 2)
    assert pred.tolist() == [2, 2]
    assert alerts.tolist() == [True, True]


def test_action_rule_suppresses_low_confidence_crash_alerts():
    class LowConfidence:
        classes_ = np.array([0, 1, 2])

        def predict_proba(self, X):
            return np.tile(np.array([0.4, 0.35, 0.25]), (len(X), 1))

    _proba, pred, alerts = em.class_probabilities(LowConfidence(), np.zeros((1, 1)))
    assert pred.tolist() == [0]
    assert alerts.tolist() == [False]


def test_event_metrics_uses_scoped_events_and_lead_time():
    df = _frame()
    events = _events()
    alerts = np.zeros(len(df), dtype=bool)
    # r1 alerts 60s and 30s before its crash; r2 has no alert.
    elapsed = (df["timestamp"] - pd.Timestamp("2026-01-01", tz="UTC")).dt.total_seconds()
    alerts[df.index[(df.run_id == "r1") & elapsed.isin([120, 150])]] = True
    summary = em.event_metrics(df, events, alerts)
    assert summary["available"]
    assert summary["n_events"] == 2
    assert summary["detected_events"] == 1
    assert summary["event_recall"] == pytest.approx(0.5)
    assert summary["early_detected_events"] == 1
    assert summary["early_alert_fraction"] == pytest.approx(1.0)
    assert summary["median_lead_seconds"] == pytest.approx(60.0)


def test_event_metrics_unavailable_without_events():
    summary = em.event_metrics(_frame(), pd.DataFrame(), np.zeros(12, dtype=bool))
    assert not summary["available"]


def test_label_scope_audit_detects_cross_event_mislabeling():
    df = _frame()
    events = _events()
    assert em.label_scope_audit(df, events)["zero_cross_container_labels"]
    # r1's 120s row is inside its crash horizon but must not be healthy.
    elapsed = (df["timestamp"] - pd.Timestamp("2026-01-01", tz="UTC")).dt.total_seconds()
    df.loc[(df.run_id == "r1") & (elapsed == 120), "system_state"] = 0
    audit = em.label_scope_audit(df, events)
    assert not audit["zero_cross_container_labels"]
    assert audit["unlabeled_crash_window_rows"] == 1


def test_false_alarms_use_container_hours_and_gated_alerts():
    y = np.array([0, 1, 2])
    alerts = np.array([True, True, True])
    assert em.false_alarms_per_hour(y, alerts, 2.0) == pytest.approx(1.0)
    assert em.false_alarms_per_hour(y, alerts, 0.0) == 0.0


def test_summarize_predictions_reports_calibration_and_pr_auc():
    df = _frame()
    y = df.system_state.to_numpy()
    proba = np.zeros((len(df), 3))
    proba[np.arange(len(df)), y] = 1.0
    pred = y.copy()
    alerts = pred == 2
    metrics = em.summarize_predictions(df, y, proba, pred, alerts)
    assert metrics["macro_f1"] == pytest.approx(2.0 / 3.0)
    assert metrics["crash_recall"] == pytest.approx(1.0)
    assert metrics["brier"] == pytest.approx(0.0)
    assert metrics["ece"] == pytest.approx(0.0)
    assert metrics["crash_pr_auc"] == pytest.approx(1.0)


def test_transient_episode_count_splits_on_label_and_gap():
    df = pd.DataFrame(
        {
            "run_id": ["r1"] * 5,
            "timestamp": pd.to_datetime(
                ["2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z", "2026-01-01T00:00:30Z", "2026-01-01T00:00:31Z"]
            ),
            "system_state": [1, 1, 0, 1, 1],
        }
    )
    assert em.transient_episode_count(df) == 2


def test_run_level_bootstrap_resamples_runs_not_rows():
    df = _frame()
    y = df.system_state.to_numpy()
    pred = y.copy()
    proba = np.zeros((len(df), 3))
    proba[np.arange(len(df)), y] = 1.0
    result = em.run_level_bootstrap(df, y, pred, pred == 2, proba, n_resamples=25)
    assert result["available"]
    assert result["n_runs"] == 2
    assert result["intervals"]["macro_f1"]["lower"] == pytest.approx(2.0 / 3.0)
    assert result["intervals"]["macro_f1"]["upper"] == pytest.approx(2.0 / 3.0)


def test_diagnostic_segments_and_grouped_metrics():
    df = _frame()
    segmented = em.diagnostic_segments(df)
    assert set(segmented["memory_limit_band"]) == {"lt_1024_mb", "2048_4095_mb"}
    assert set(segmented["cpu_range"]) == {"very_high_ge_85", "low_lt_25"}
    assert "high_gt_10pct" in set(segmented["missingness_band"])
    y = df.system_state.to_numpy()
    records = em.grouped_metrics(df, y, y, y == 2)
    assert {record["segment_type"] for record in records} >= {"scenario_id", "cpu_range", "missingness_band"}


def test_split_and_parity_audits_fail_closed():
    assignments = {"r1": "train", "r2": "validation", "r3": "test"}
    groups = np.array(["r1", "r1", "r2", "r2"])
    folds = [(np.array([0, 1]), np.array([2, 3]), groups)]
    assert em.split_isolation_audit(assignments, folds)["zero_run_overlap"]
    bad = em.split_isolation_audit({"r1": "train", "r2": "test"}, [(np.array([0]), np.array([1]), np.array(["r1", "r1"]))])
    assert not bad["zero_run_overlap"]
    assert not em.feature_parity_audit(None)["passed"]
    assert em.feature_parity_audit({"passed": True, "all_finite": True, "max_abs_error": 1e-5})["passed"]
    assert not em.feature_parity_audit({"passed": True, "all_finite": True, "max_abs_error": 1e-2})["passed"]


def test_release_gates_pass_and_fail_without_test_driven_relaxation():
    metrics = {
        "macro_f1": 0.90,
        "crash_recall": 0.95,
        "crash_precision": 0.92,
        "false_alarms_per_hour": 0.05,
        "ece": 0.04,
        "brier": 0.10,
    }
    common = dict(
        oos_metrics=metrics,
        baseline_macro_f1=0.80,
        selected_schema_version=2,
        split_audit={"zero_run_overlap": True, "run_overlap_count": 0, "cv_fold_overlap_count": 0},
        parity_audit={"passed": True, "max_abs_error": 1e-5},
        artifact_metrics={"bundle_mb": 1.0, "load_seconds": 0.1, "single_latency_ms": {"p95": 1.0}},
        test_counts={"crash_events": 30, "non_crash_runs": 30, "transient_episodes": 10},
        label_audit={"zero_cross_container_labels": True, "violations": 0},
        event_summary={"available": True, "event_recall": 1.0, "detected_events": 30, "early_alert_fraction": 0.9},
        feature_values_finite=True,
    )
    gates = em.release_gates(metrics, **common)
    assert all(gate["passed"] for gate in gates)

    failed = em.release_gates({**metrics, "macro_f1": 0.70}, **common)
    assert not next(gate for gate in failed if gate["name"] == "macro_f1")["passed"]
