"""Part 6 evaluation metrics and synthetic release gates.

This module is deliberately independent of plotting and model training. Event
metrics use container-scoped ``events.csv`` outcomes; without that file they are
reported as unavailable rather than inferred from predictions. Bootstrap
intervals resample whole runs, never individual rows.
"""

from __future__ import annotations

import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

if __package__:
    from .common import (
        DEFAULT_CONFIDENCE_THRESHOLD,
        PREDICTION_HORIZON_SECONDS,
        TELEMETRY_GAP_RESET_SECONDS,
    )
else:  # Support direct execution from ml/scripts/.
    from common import (  # noqa: E402
        DEFAULT_CONFIDENCE_THRESHOLD,
        PREDICTION_HORIZON_SECONDS,
        TELEMETRY_GAP_RESET_SECONDS,
    )

CRASH_CLASS = 2
CLASSES = (0, 1, 2)
RUN_COLUMN = "run_id"
TIMESTAMP_COLUMN = "timestamp"
TARGET_COLUMN = "system_state"
EVENT_KEYS = ("run_id", "pipeline_id", "container_id", "instance_id")
RAW_METRIC_COLUMNS = (
    "cpu_usage_pct",
    "memory_usage_mb",
    "memory_limit_mb",
    "memory_usage_pct",
    "network_rx_bytes",
    "network_tx_bytes",
    "disk_read_bytes",
    "disk_write_bytes",
    "packet_drops",
    "pids_current",
)

GATES = {
    "macro_f1_min": 0.80,
    "crash_recall_min": 0.90,
    "crash_precision_min": 0.85,
    "event_recall_min": 0.85,
    "false_alarms_per_hour_max": 0.10,
    "early_alert_fraction_min": 0.80,
    "early_alert_lead_seconds_min": 60.0,
    "ece_max": 0.08,
    "brier_max": 0.20,
    "v2_macro_f1_improvement_min": 0.03,
    "oos_degradation_max": 0.10,
    "oos_false_alarm_increase_max": 0.05,
    "bundle_mb_max": 10.0,
    "load_seconds_max": 2.0,
    "p95_single_ms_max": 5.0,
    "min_test_crash_events": 30,
    "min_test_non_crash_runs": 30,
    "min_test_transient_episodes": 10,
    "parity_atol": 1e-4,
}


def class_probabilities(model, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Align probabilities to canonical class IDs and apply the 0.70 alert rule."""
    raw = np.asarray(model.predict_proba(X), dtype=float)
    model_classes = np.asarray(model.classes_, dtype=int)
    proba = np.zeros((len(X), len(CLASSES)), dtype=float)
    for source_col, class_id in enumerate(model_classes):
        if class_id in CLASSES:
            proba[:, class_id] = raw[:, source_col]
    if not np.isfinite(proba).all():
        raise ValueError("Model returned NaN/Inf probabilities")
    pred = np.asarray(CLASSES)[np.argmax(proba, axis=1)]
    confidence = np.max(proba, axis=1)
    alerts = (pred == CRASH_CLASS) & (confidence >= DEFAULT_CONFIDENCE_THRESHOLD)
    return proba, pred, alerts


def crash_metrics(y_true: np.ndarray, pred: np.ndarray) -> tuple[float, float]:
    """Crash-vs-rest precision and recall on predicted class labels."""
    y_bin = np.asarray(y_true) == CRASH_CLASS
    p_bin = np.asarray(pred) == CRASH_CLASS
    return (
        float(precision_score(y_bin, p_bin, zero_division=0)),
        float(recall_score(y_bin, p_bin, zero_division=0)),
    )


def action_crash_metrics(y_true: np.ndarray, alerts: np.ndarray) -> tuple[float, float]:
    """Crash precision/recall using confidence-gated alerts rather than argmax."""
    y_bin = np.asarray(y_true) == CRASH_CLASS
    return (
        float(precision_score(y_bin, alerts, zero_division=0)),
        float(recall_score(y_bin, alerts, zero_division=0)),
    )


def container_hours(df: pd.DataFrame) -> float:
    """Sum observed wall-clock duration across runs, not row counts."""
    if df.empty or TIMESTAMP_COLUMN not in df.columns or RUN_COLUMN not in df.columns:
        return 0.0
    timestamps = pd.to_datetime(df[TIMESTAMP_COLUMN], utc=True, errors="coerce")
    seconds = 0.0
    for _run, group in timestamps.groupby(df[RUN_COLUMN].astype(str)):
        valid = group.dropna()
        if len(valid) >= 2:
            seconds += (valid.max() - valid.min()).total_seconds()
    return float(seconds / 3600.0)


def false_alarms_per_hour(
    y_true: np.ndarray, alerts: np.ndarray, hours: float
) -> float:
    false_alarms = int(np.sum((np.asarray(y_true) != CRASH_CLASS) & alerts))
    return float(false_alarms / hours) if hours > 0 else 0.0


def multiclass_brier(y_true: np.ndarray, proba: np.ndarray) -> float:
    onehot = np.zeros_like(proba)
    for class_id in CLASSES:
        onehot[:, class_id] = np.asarray(y_true) == class_id
    return float(np.mean(np.sum((proba - onehot) ** 2, axis=1)))


def expected_calibration_error(
    y_true: np.ndarray, proba: np.ndarray, n_bins: int = 10
) -> float:
    confidence = np.max(proba, axis=1)
    correct = (np.argmax(proba, axis=1) == np.asarray(y_true)).astype(float)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (confidence > low) & (confidence <= high)
        if mask.any():
            ece += mask.mean() * abs(confidence[mask].mean() - correct[mask].mean())
    return float(ece)


def summarize_predictions(
    df: pd.DataFrame,
    y_true: np.ndarray,
    proba: np.ndarray,
    pred: np.ndarray,
    alerts: np.ndarray,
) -> dict:
    """Row, class, crash, calibration, and confidence-threshold metrics."""
    precision, recall = crash_metrics(y_true, pred)
    action_precision, action_recall = action_crash_metrics(y_true, alerts)
    crash_binary = np.asarray(y_true) == CRASH_CLASS
    hours = container_hours(df)
    return {
        "n_rows": int(len(y_true)),
        "n_runs": int(df[RUN_COLUMN].nunique()),
        "container_hours": round(hours, 6),
        "accuracy": float(np.mean(pred == y_true)),
        "macro_f1": float(f1_score(y_true, pred, labels=list(CLASSES), average="macro", zero_division=0)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, pred)),
        "crash_precision": precision,
        "crash_recall": recall,
        "crash_pr_auc": float(average_precision_score(crash_binary, proba[:, CRASH_CLASS]))
        if crash_binary.any() else None,
        "action_crash_precision": action_precision,
        "action_crash_recall": action_recall,
        "false_alarms_per_hour": false_alarms_per_hour(y_true, alerts, hours),
        "false_alert_rows": int(np.sum((np.asarray(y_true) != CRASH_CLASS) & alerts)),
        "brier": multiclass_brier(y_true, proba),
        "ece": expected_calibration_error(y_true, proba),
        "confusion_matrix": confusion_matrix(y_true, pred, labels=list(CLASSES)).tolist(),
    }


def transient_episode_count(df: pd.DataFrame) -> int:
    """Count contiguous true transient episodes, splitting on gaps and run scope."""
    if df.empty:
        return 0
    episodes = 0
    for _run, group in df.sort_values(TIMESTAMP_COLUMN).groupby(RUN_COLUMN, sort=False):
        previous_label = None
        previous_time = None
        for row in group.itertuples(index=False):
            label = int(getattr(row, TARGET_COLUMN))
            timestamp = pd.Timestamp(getattr(row, TIMESTAMP_COLUMN))
            gap = (
                previous_time is not None
                and (timestamp - previous_time).total_seconds() > TELEMETRY_GAP_RESET_SECONDS
            )
            if label == 1 and (previous_label != 1 or gap):
                episodes += 1
            previous_label = label
            previous_time = timestamp
    return episodes


def _crash_events(events: pd.DataFrame) -> pd.DataFrame:
    if events.empty or "event_type" not in events.columns:
        return pd.DataFrame(columns=[*EVENT_KEYS, "event_time"])
    crash = events.loc[events["event_type"] == "crash", [*EVENT_KEYS, "event_time"]].copy()
    crash["event_time"] = pd.to_datetime(crash["event_time"], utc=True, errors="coerce")
    return crash.dropna(subset=["event_time"]).drop_duplicates([*EVENT_KEYS, "event_time"])


def label_scope_audit(df: pd.DataFrame, events: pd.DataFrame) -> dict:
    """Detect labels applied outside, or omitted inside, a matching crash horizon."""
    missing = [column for column in EVENT_KEYS if column not in df.columns]
    if missing:
        return {"available": False, "reason": f"missing provenance: {missing}"}
    crash = _crash_events(events)
    if crash.empty:
        return {"available": False, "reason": "no scoped crash events"}
    event_times: dict[tuple, list[pd.Timestamp]] = defaultdict(list)
    for event in crash.itertuples(index=False):
        event_times[tuple(getattr(event, key) for key in EVENT_KEYS)].append(event.event_time)

    invalid_crash_rows = 0
    unlabeled_window_rows = 0
    for row in df.itertuples(index=False):
        timestamp = pd.Timestamp(getattr(row, TIMESTAMP_COLUMN))
        times = event_times.get(tuple(getattr(row, key) for key in EVENT_KEYS), [])
        label = int(getattr(row, TARGET_COLUMN))
        matching_future = [event_time for event_time in times if timestamp < event_time <= timestamp + pd.Timedelta(seconds=PREDICTION_HORIZON_SECONDS)]
        matching_past = [event_time for event_time in times if timestamp >= event_time - pd.Timedelta(seconds=PREDICTION_HORIZON_SECONDS) and timestamp < event_time]
        if label == CRASH_CLASS and not matching_past:
            invalid_crash_rows += 1
        if label != CRASH_CLASS and matching_future:
            unlabeled_window_rows += 1
    violations = invalid_crash_rows + unlabeled_window_rows
    return {
        "available": True,
        "invalid_crash_rows": invalid_crash_rows,
        "unlabeled_crash_window_rows": unlabeled_window_rows,
        "violations": violations,
        "zero_cross_container_labels": violations == 0,
    }


def event_metrics(
    df: pd.DataFrame,
    events: pd.DataFrame,
    alerts: np.ndarray,
    horizon_seconds: float = PREDICTION_HORIZON_SECONDS,
) -> dict:
    """Event recall and lead time using the first 0.70-gated alert per event."""
    crash = _crash_events(events)
    if crash.empty:
        return {"available": False, "reason": "no scoped crash events"}
    if RUN_COLUMN not in df.columns or TIMESTAMP_COLUMN not in df.columns:
        return {"available": False, "reason": "missing run/timestamp columns"}

    predictions = df.loc[:, [*EVENT_KEYS, TIMESTAMP_COLUMN]].copy()
    predictions["alert"] = np.asarray(alerts, dtype=bool)
    predictions[TIMESTAMP_COLUMN] = pd.to_datetime(predictions[TIMESTAMP_COLUMN], utc=True)
    horizon = pd.Timedelta(seconds=horizon_seconds)
    details = []
    for event_index, event in enumerate(crash.itertuples(index=False)):
        key = tuple(getattr(event, key) for key in EVENT_KEYS)
        mask = pd.Series(True, index=predictions.index)
        for column, value in zip(EVENT_KEYS, key):
            mask &= predictions[column].astype(str) == str(value)
        window = predictions.loc[
            mask
            & predictions["alert"]
            & (predictions[TIMESTAMP_COLUMN] >= event.event_time - horizon)
            & (predictions[TIMESTAMP_COLUMN] < event.event_time)
        ]
        first_alert = window[TIMESTAMP_COLUMN].min() if not window.empty else None
        lead = (event.event_time - first_alert).total_seconds() if first_alert is not None else None
        details.append(
            {
                "event_index": event_index,
                "run_id": str(key[0]),
                "detected": first_alert is not None,
                "lead_seconds": lead,
                "early": lead is not None and lead >= GATES["early_alert_lead_seconds_min"],
            }
        )
    detected = [item for item in details if item["detected"]]
    early = sum(bool(item["early"]) for item in detected)
    return {
        "available": True,
        "n_events": len(details),
        "detected_events": len(detected),
        "event_recall": len(detected) / len(details),
        "early_detected_events": early,
        "early_alert_fraction": early / len(detected) if detected else 0.0,
        "median_lead_seconds": float(np.median([item["lead_seconds"] for item in detected])) if detected else None,
        "events": details,
    }


def run_level_bootstrap(
    df: pd.DataFrame,
    y_true: np.ndarray,
    pred: np.ndarray,
    alerts: np.ndarray,
    proba: np.ndarray,
    *,
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict:
    """95% percentile intervals by resampling whole runs with replacement."""
    runs = df[RUN_COLUMN].astype(str).to_numpy()
    unique_runs = np.unique(runs)
    if len(unique_runs) < 2:
        return {"available": False, "reason": "at least two runs required"}
    rng = np.random.default_rng(seed)
    samples = defaultdict(list)
    indices_by_run = {run: np.flatnonzero(runs == run) for run in unique_runs}
    run_hours = {}
    timestamps = pd.to_datetime(df[TIMESTAMP_COLUMN], utc=True, errors="coerce")
    for run in unique_runs:
        valid = timestamps.iloc[indices_by_run[run]].dropna()
        run_hours[run] = (valid.max() - valid.min()).total_seconds() / 3600.0 if len(valid) >= 2 else 0.0
    for _ in range(n_resamples):
        chosen = rng.choice(unique_runs, size=len(unique_runs), replace=True)
        indices = np.concatenate([indices_by_run[run] for run in chosen])
        y_sample = np.asarray(y_true)[indices]
        p_sample = np.asarray(pred)[indices]
        precision, recall = crash_metrics(y_sample, p_sample)
        samples["macro_f1"].append(f1_score(y_sample, p_sample, labels=list(CLASSES), average="macro", zero_division=0))
        samples["crash_recall"].append(recall)
        samples["crash_precision"].append(precision)
        samples["false_alarms_per_hour"].append(
            false_alarms_per_hour(y_sample, np.asarray(alerts)[indices], sum(run_hours[run] for run in chosen))
        )
        samples["brier"].append(multiclass_brier(y_sample, proba[indices]))
        samples["ece"].append(expected_calibration_error(y_sample, proba[indices]))
    return {
        "available": True,
        "n_runs": int(len(unique_runs)),
        "n_resamples": n_resamples,
        "confidence": 0.95,
        "intervals": {
            metric: {
                "lower": float(np.percentile(values, 2.5)),
                "upper": float(np.percentile(values, 97.5)),
            }
            for metric, values in samples.items()
        },
    }


def _memory_limit_band(value: float) -> str:
    if not np.isfinite(value) or value <= 0:
        return "unknown"
    if value < 1024:
        return "lt_1024_mb"
    if value < 2048:
        return "1024_2047_mb"
    if value < 4096:
        return "2048_4095_mb"
    return "ge_4096_mb"


def diagnostic_segments(df: pd.DataFrame) -> pd.DataFrame:
    """Derive reporting segments only; these columns never become model inputs."""
    result = df.copy()
    cpu = pd.to_numeric(result.get("cpu_usage_pct", result.get("cpu_1m_avg", 0.0)), errors="coerce")
    result["cpu_range"] = pd.cut(
        cpu,
        bins=[-np.inf, 25, 60, 85, np.inf],
        labels=["low_lt_25", "medium_25_59", "high_60_84", "very_high_ge_85"],
    ).astype(str)
    noise = pd.to_numeric(result.get("cpu_1m_std", 0.0), errors="coerce")
    result["noise_band"] = pd.cut(
        noise,
        bins=[-np.inf, 5, 15, np.inf],
        labels=["low_std_lt_5", "medium_std_5_14", "high_std_ge_15"],
    ).astype(str)
    present = [column for column in RAW_METRIC_COLUMNS if column in result.columns]
    missing = result[present].isna().mean(axis=1) if present else pd.Series(0.0, index=result.index)
    result["missingness_band"] = pd.cut(
        missing,
        bins=[-np.inf, 0.0, 0.02, 0.10, np.inf],
        labels=["none", "low_le_2pct", "medium_le_10pct", "high_gt_10pct"],
    ).astype(str)
    limit = pd.to_numeric(result.get("memory_limit_mb", 0.0), errors="coerce")
    result["memory_limit_band"] = limit.map(_memory_limit_band)
    return result


def grouped_metrics(
    df: pd.DataFrame,
    y_true: np.ndarray,
    pred: np.ndarray,
    alerts: np.ndarray,
) -> list[dict]:
    """Macro-F1, crash recall, and false alarms per scenario/diagnostic segment."""
    segmented = diagnostic_segments(df)
    records = []
    for column in ("scenario_id", "memory_limit_band", "cpu_range", "noise_band", "missingness_band"):
        if column not in segmented.columns:
            continue
        for value, indices in segmented.groupby(column, sort=True, dropna=False).groups.items():
            idx = np.asarray(list(indices), dtype=int)
            y = np.asarray(y_true)[idx]
            p = np.asarray(pred)[idx]
            precision, recall = crash_metrics(y, p)
            records.append(
                {
                    "segment_type": column,
                    "segment": str(value),
                    "n_rows": int(len(idx)),
                    "n_runs": int(segmented.iloc[idx][RUN_COLUMN].nunique()),
                    "macro_f1": float(f1_score(y, p, labels=list(CLASSES), average="macro", zero_division=0)),
                    "crash_recall": recall,
                    "crash_precision": precision,
                    "false_alarms_per_hour": false_alarms_per_hour(y, np.asarray(alerts)[idx], container_hours(segmented.iloc[idx])),
                }
            )
    return records


def measure_artifact(model, X: np.ndarray, model_path: Path, load_seconds: float) -> dict:
    """Bundle size/load time and warmed batch/single-row inference latency."""
    warmup = X[: min(5, len(X))]
    for _ in range(3):
        model.predict(warmup)
    start = time.perf_counter()
    for _ in range(10):
        model.predict(warmup)
    batch_ms = (time.perf_counter() - start) * 1000.0 / 10.0

    count = min(100, len(X))
    single_ms = []
    for index in range(count):
        row = X[index : index + 1]
        start = time.perf_counter()
        model.predict(row)
        single_ms.append((time.perf_counter() - start) * 1000.0)
    return {
        "bundle_bytes": int(model_path.stat().st_size),
        "bundle_mb": float(model_path.stat().st_size / (1024 * 1024)),
        "load_seconds": float(load_seconds),
        "batch_latency_ms": float(batch_ms),
        "single_latency_ms": {
            "p50": float(np.percentile(single_ms, 50)),
            "p95": float(np.percentile(single_ms, 95)),
            "p99": float(np.percentile(single_ms, 99)),
            "n_measurements": count,
        },
    }


def split_isolation_audit(
    assignments: dict[str, str],
    cv_folds: list[tuple[np.ndarray, np.ndarray, np.ndarray]],
) -> dict:
    """Verify disjoint run partitions and grouped-CV fold boundaries."""
    partitions = {
        name: {run for run, split in assignments.items() if split == value}
        for name, value in (("train", "train"), ("validation", "validation"), ("test", "test"), ("oos", "oos"))
    }
    overlaps = []
    names = list(partitions)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            overlap = partitions[left] & partitions[right]
            if overlap:
                overlaps.append({"left": left, "right": right, "runs": sorted(overlap)})
    fold_overlaps = []
    for fold_index, (fit_indices, val_indices, groups) in enumerate(cv_folds):
        if set(np.asarray(groups)[fit_indices]) & set(np.asarray(groups)[val_indices]):
            fold_overlaps.append(fold_index)
    return {
        "run_overlap_count": sum(len(item["runs"]) for item in overlaps),
        "cv_fold_overlap_count": len(fold_overlaps),
        "zero_run_overlap": not overlaps and not fold_overlaps,
        "overlaps": overlaps,
        "fold_overlaps": fold_overlaps,
    }


def feature_parity_audit(report: dict | None) -> dict:
    """Require an explicit replay report; missing evidence never passes a gate."""
    if not report:
        return {"available": False, "passed": False, "reason": "no parity report supplied"}
    max_error = float(report.get("max_abs_error", float("inf")))
    passed = bool(report.get("passed")) and bool(report.get("all_finite")) and max_error <= GATES["parity_atol"]
    return {"available": True, "passed": passed, "max_abs_error": max_error}


def release_gates(
    test_metrics: dict,
    *,
    oos_metrics: dict | None,
    baseline_macro_f1: float | None,
    selected_schema_version: int,
    split_audit: dict,
    parity_audit: dict,
    artifact_metrics: dict,
    test_counts: dict,
    label_audit: dict,
    event_summary: dict,
    feature_values_finite: bool,
) -> list[dict]:
    """Evaluate the synthetic release gates without changing model selection."""
    gates = []

    def add(name: str, passed: bool, value, threshold, detail: str = "") -> None:
        gates.append({"name": name, "passed": bool(passed), "value": value, "threshold": threshold, "detail": detail})

    add("zero_cross_container_labels", label_audit.get("zero_cross_container_labels", False), label_audit.get("violations"), 0)
    add("zero_run_overlap", split_audit.get("zero_run_overlap", False), split_audit.get("run_overlap_count", 0) + split_audit.get("cv_fold_overlap_count", 0), 0)
    add("feature_parity", parity_audit.get("passed", False), parity_audit.get("max_abs_error"), GATES["parity_atol"])
    add("finite_features", feature_values_finite, feature_values_finite, True)
    add("test_crash_events", test_counts.get("crash_events", 0) >= GATES["min_test_crash_events"], test_counts.get("crash_events", 0), GATES["min_test_crash_events"])
    add("test_non_crash_runs", test_counts.get("non_crash_runs", 0) >= GATES["min_test_non_crash_runs"], test_counts.get("non_crash_runs", 0), GATES["min_test_non_crash_runs"])
    add("test_transient_episodes", test_counts.get("transient_episodes", 0) >= GATES["min_test_transient_episodes"], test_counts.get("transient_episodes", 0), GATES["min_test_transient_episodes"])
    add("macro_f1", test_metrics["macro_f1"] >= GATES["macro_f1_min"], test_metrics["macro_f1"], GATES["macro_f1_min"])
    add("crash_recall", test_metrics["crash_recall"] >= GATES["crash_recall_min"], test_metrics["crash_recall"], GATES["crash_recall_min"])
    add("crash_precision", test_metrics["crash_precision"] >= GATES["crash_precision_min"], test_metrics["crash_precision"], GATES["crash_precision_min"])
    add("event_recall", event_summary.get("available", False) and event_summary.get("event_recall", 0.0) >= GATES["event_recall_min"], event_summary.get("event_recall"), GATES["event_recall_min"])
    add("false_alarms_per_hour", test_metrics["false_alarms_per_hour"] <= GATES["false_alarms_per_hour_max"], test_metrics["false_alarms_per_hour"], GATES["false_alarms_per_hour_max"])
    add("early_alert_fraction", event_summary.get("available", False) and event_summary.get("detected_events", 0) > 0 and event_summary.get("early_alert_fraction", 0.0) >= GATES["early_alert_fraction_min"], event_summary.get("early_alert_fraction"), GATES["early_alert_fraction_min"])
    add("ece", test_metrics["ece"] <= GATES["ece_max"], test_metrics["ece"], GATES["ece_max"])
    add("brier", test_metrics["brier"] <= GATES["brier_max"], test_metrics["brier"], GATES["brier_max"])
    improvement = (
        test_metrics["macro_f1"] - baseline_macro_f1
        if selected_schema_version == 2 and baseline_macro_f1 is not None
        else None
    )
    add("v2_improvement", improvement is not None and improvement >= GATES["v2_macro_f1_improvement_min"], improvement, GATES["v2_macro_f1_improvement_min"])
    if oos_metrics is None:
        add("oos_degradation", False, None, GATES["oos_degradation_max"], "no OOS runs")
        add("oos_false_alarm_increase", False, None, GATES["oos_false_alarm_increase_max"], "no OOS runs")
    else:
        add("oos_macro_f1_degradation", test_metrics["macro_f1"] - oos_metrics["macro_f1"] <= GATES["oos_degradation_max"], test_metrics["macro_f1"] - oos_metrics["macro_f1"], GATES["oos_degradation_max"])
        add("oos_crash_recall_degradation", test_metrics["crash_recall"] - oos_metrics["crash_recall"] <= GATES["oos_degradation_max"], test_metrics["crash_recall"] - oos_metrics["crash_recall"], GATES["oos_degradation_max"])
        add("oos_false_alarm_increase", oos_metrics["false_alarms_per_hour"] - test_metrics["false_alarms_per_hour"] <= GATES["oos_false_alarm_increase_max"], oos_metrics["false_alarms_per_hour"] - test_metrics["false_alarms_per_hour"], GATES["oos_false_alarm_increase_max"])
    add("bundle_size", artifact_metrics["bundle_mb"] <= GATES["bundle_mb_max"], artifact_metrics["bundle_mb"], GATES["bundle_mb_max"])
    add("bundle_load_time", artifact_metrics["load_seconds"] <= GATES["load_seconds_max"], artifact_metrics["load_seconds"], GATES["load_seconds_max"])
    add("p95_inference_latency", artifact_metrics["single_latency_ms"]["p95"] <= GATES["p95_single_ms_max"], artifact_metrics["single_latency_ms"]["p95"], GATES["p95_single_ms_max"])
    return gates
