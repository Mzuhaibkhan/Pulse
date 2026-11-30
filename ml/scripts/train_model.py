"""
Pulse ML Pipeline — Model Training & Selection (Step 5b)

Leakage-safe model selection over run-scoped splits produced by
``split_data.py``. The final test split and the shifted OOS runs are never
touched during tuning or calibration.

Flow (plan section 5):
  1. Load the labeled dataset and the persisted ``split_manifest.json``; verify
     the dataset fingerprint so training cannot drift from the split.
  2. Split whole runs into train / validation / test / oos by ``run_id``.
  3. Compare four candidates on identical splits:
        * corrected five-feature Random Forest baseline
        * v2 Random Forest
        * v2 Extra Trees
        * v2 Histogram Gradient Boosting
     Each uses randomized search (<= TOTAL_SEARCH_BUDGET configs across all
     candidates) scored by macro-F1 with StratifiedGroupKFold over TRAIN runs.
  4. Select the best candidate that clears the crash recall/precision and
     false-alarm gates on VALIDATION.
  5. Fit a sigmoid calibrator on VALIDATION predictions only; keep it only if it
     improves VALIDATION Brier and ECE without breaking the crash gates.
  6. Refit the chosen estimator (and calibrator, if kept) on TRAIN + VALIDATION,
     then evaluate the held-out TEST split exactly once.

The result is written as a self-describing bundle to ``models/selected_model
.joblib`` plus ``models/model_selection.json``. Deployment to the backend is a
gated step handled later (export_bundle / classifier migration), so this script
never overwrites the backend runtime model.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import (
    ExtraTreesClassifier,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
)
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import RandomizedSearchCV, StratifiedGroupKFold

if __package__:
    from .common import FEATURE_ORDER
    from .split_data import (
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )
else:  # Support direct execution from ml/scripts/.
    from common import FEATURE_ORDER  # noqa: E402
    from split_data import (  # noqa: E402
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )

TARGET_COLUMN = "system_state"
RUN_COLUMN = "run_id"
TIMESTAMP_COLUMN = "timestamp"
CRASH_CLASS = 2

# v1 baseline (five features) and v2 (contract order, seventeen features).
V1_FEATURES = [
    "cpu_1m_avg",
    "cpu_5m_avg",
    "mem_30s_delta",
    "net_rx_1m_std",
    "cpu_mem_ratio",
]
V2_FEATURES = list(FEATURE_ORDER)

LABEL_NAMES = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}

# ── Selection gates (validation). Full release gates live in evaluate.py. ─────
GATE_CRASH_RECALL = 0.80
GATE_CRASH_PRECISION = 0.75
GATE_FALSE_ALARMS_PER_HOUR = 0.20

TOTAL_SEARCH_BUDGET = 30  # randomized configs shared across candidates
CV_FOLDS = 5
RANDOM_STATE = 42

_RF_DIST = {
    "n_estimators": [100, 200, 300],
    "max_depth": [10, 15, 20, None],
    "min_samples_split": [2, 5, 10],
    "min_samples_leaf": [1, 2, 4],
    "max_features": ["sqrt", None],
}
_HGB_DIST = {
    "learning_rate": [0.05, 0.1, 0.2],
    "max_iter": [100, 200, 300],
    "max_depth": [None, 10, 20],
    "min_samples_leaf": [10, 20, 40],
    "l2_regularization": [0.0, 0.1, 1.0],
}


def build_candidates(n_iter: int) -> list[dict]:
    """The four comparison candidates, each bound to its feature set."""
    rf_common = dict(class_weight="balanced", random_state=RANDOM_STATE, n_jobs=-1)
    return [
        {
            "name": "baseline_rf_v1",
            "features": V1_FEATURES,
            "estimator": RandomForestClassifier(**rf_common),
            "dist": _RF_DIST,
            "n_iter": n_iter,
        },
        {
            "name": "rf_v2",
            "features": V2_FEATURES,
            "estimator": RandomForestClassifier(**rf_common),
            "dist": _RF_DIST,
            "n_iter": n_iter,
        },
        {
            "name": "extra_trees_v2",
            "features": V2_FEATURES,
            "estimator": ExtraTreesClassifier(**rf_common),
            "dist": _RF_DIST,
            "n_iter": n_iter,
        },
        {
            "name": "hist_gb_v2",
            "features": V2_FEATURES,
            "estimator": HistGradientBoostingClassifier(random_state=RANDOM_STATE),
            "dist": _HGB_DIST,
            "n_iter": n_iter,
        },
    ]


# ── Metrics helpers ──────────────────────────────────────────────────────────

def container_hours(df_split: pd.DataFrame) -> float:
    """Total run wall-clock hours in a split (for false-alarms-per-hour)."""
    if df_split.empty or TIMESTAMP_COLUMN not in df_split.columns:
        return 0.0
    ts = pd.to_datetime(df_split[TIMESTAMP_COLUMN], utc=True, errors="coerce")
    total_seconds = 0.0
    for _run, grp in ts.groupby(df_split[RUN_COLUMN].astype(str)):
        span = grp.dropna()
        if span.size >= 2:
            total_seconds += (span.max() - span.min()).total_seconds()
    return total_seconds / 3600.0


def crash_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> tuple[float, float]:
    """Crash-vs-rest precision/recall (class ``CRASH_CLASS`` treated as positive).

    Binarised explicitly so it stays valid when the split still contains all
    three classes (``average="binary"`` rejects a multiclass target otherwise).
    """
    y_bin_true = (np.asarray(y_true) == CRASH_CLASS).astype(int)
    y_bin_pred = (np.asarray(y_pred) == CRASH_CLASS).astype(int)
    precision = precision_score(y_bin_true, y_bin_pred, zero_division=0)
    recall = recall_score(y_bin_true, y_bin_pred, zero_division=0)
    return float(precision), float(recall)


def false_alarms_per_hour(
    y_true: np.ndarray, y_pred: np.ndarray, hours: float
) -> float:
    """Non-crash rows predicted as crash, normalised by container-hours."""
    false_alarms = int(np.sum((y_true != CRASH_CLASS) & (y_pred == CRASH_CLASS)))
    return float(false_alarms / hours) if hours > 0 else 0.0


def multiclass_brier(y_true: np.ndarray, proba: np.ndarray, classes: list[int]) -> float:
    onehot = np.zeros_like(proba)
    for col, cls in enumerate(classes):
        onehot[:, col] = (y_true == cls).astype(float)
    return float(np.mean(np.sum((proba - onehot) ** 2, axis=1)))


def expected_calibration_error(
    y_true: np.ndarray, proba: np.ndarray, n_bins: int = 10
) -> float:
    confidences = np.max(proba, axis=1)
    accuracies = (np.argmax(proba, axis=1) == y_true).astype(float)
    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for lo, hi in zip(bin_edges[:-1], bin_edges[1:]):
        mask = (confidences > lo) & (confidences <= hi)
        if not np.any(mask):
            continue
        avg_conf = confidences[mask].mean()
        avg_acc = accuracies[mask].mean()
        ece += (mask.sum() / n) * abs(avg_conf - avg_acc)
    return float(ece)


def gates_passed(crash_recall: float, crash_precision: float, fa_per_hour: float) -> bool:
    return (
        crash_recall >= GATE_CRASH_RECALL
        and crash_precision >= GATE_CRASH_PRECISION
        and fa_per_hour <= GATE_FALSE_ALARMS_PER_HOUR
    )


# ── Split construction ───────────────────────────────────────────────────────

def load_labeled_and_split(
    input_path: Path, manifest_path: Path
) -> tuple[pd.DataFrame, dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load labeled data + manifest, verify hash, return train/val/test frames."""
    df = pd.read_csv(input_path)
    manifest = load_manifest(manifest_path)
    verify_manifest_hash(manifest, df)

    assignments = cast("dict[str, str]", manifest["assignments"])
    indices = split_row_index(df, assignments)

    def frame(split: str) -> pd.DataFrame:
        return df.iloc[indices[split]].reset_index(drop=True)

    return df, manifest, frame(TRAIN), frame(VALIDATION), frame(TEST)


def _matrix(split_df: pd.DataFrame, features: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    missing = [c for c in features if c not in split_df.columns]
    if missing:
        raise ValueError(f"Missing feature columns for candidate: {missing}")
    X = split_df[features].fillna(0.0).values.astype(float)
    y = split_df[TARGET_COLUMN].values.astype(int)
    groups = split_df[RUN_COLUMN].astype(str).values
    return X, y, groups


def search_candidate(
    candidate: dict, train_df: pd.DataFrame, val_df: pd.DataFrame, cv_folds: int
) -> dict:
    """Randomized grouped search on train runs, then validation gate metrics."""
    features = candidate["features"]
    X_tr, y_tr, groups_tr = _matrix(train_df, features)

    splitter = StratifiedGroupKFold(n_splits=cv_folds)
    search = RandomizedSearchCV(
        estimator=candidate["estimator"],
        param_distributions=candidate["dist"],
        n_iter=candidate["n_iter"],
        scoring="f1_macro",
        cv=splitter.split(X_tr, y_tr, groups_tr),
        random_state=RANDOM_STATE,
        n_jobs=-1,
    )
    search.fit(X_tr, y_tr, groups=groups_tr)

    best = search.best_estimator_
    X_val, y_val, _ = _matrix(val_df, features)
    proba_val = best.predict_proba(X_val)
    pred_val = np.argmax(proba_val, axis=1)
    # Map back through classes_ so argmax yields real class IDs.
    pred_val = best.classes_[pred_val]

    hours = container_hours(val_df)
    cprec, crec = crash_metrics(y_val, pred_val)
    fa = false_alarms_per_hour(y_val, pred_val, hours)
    macro = float(f1_score(y_val, pred_val, average="macro", zero_division=0))

    return {
        "name": candidate["name"],
        "features": features,
        "estimator": best,
        "cv_macro_f1": float(search.best_score_),
        "best_params": search.best_params_,
        "val_macro_f1": macro,
        "val_crash_precision": cprec,
        "val_crash_recall": crec,
        "val_false_alarms_per_hour": fa,
        "val_brier": multiclass_brier(y_val, proba_val, list(best.classes_)),
        "val_ece": expected_calibration_error(y_val, proba_val),
        "gates_passed": gates_passed(crec, cprec, fa),
        "_val_df": val_df,
    }


def select_candidate(results: list[dict]) -> dict:
    """Prefer gate-passing candidates by validation macro-F1; else best overall."""
    eligible = [r for r in results if r["gates_passed"]]
    pool = eligible or results
    return max(pool, key=lambda r: (r["val_macro_f1"], r["cv_macro_f1"]))


def maybe_calibrate(selected: dict) -> dict:
    """Fit a sigmoid calibrator on validation; keep only if Brier & ECE improve."""
    val_df = selected["_val_df"]
    features = selected["features"]
    X_val, y_val, _ = _matrix(val_df, features)
    base = selected["estimator"]

    proba_before = base.predict_proba(X_val)
    brier_before = multiclass_brier(y_val, proba_before, list(base.classes_))
    ece_before = expected_calibration_error(y_val, proba_before)

    try:
        calibrator = CalibratedClassifierCV(estimator=base, method="sigmoid", cv="prefit")
        calibrator.fit(X_val, y_val)
    except Exception:  # noqa: BLE001 — calibration is optional; fall back to base
        calibrator = None

    keep = False
    brier_after = ece_after = float("nan")
    if calibrator is not None:
        proba_after = calibrator.predict_proba(X_val)
        pred_after = calibrator.classes_[np.argmax(proba_after, axis=1)]
        brier_after = multiclass_brier(y_val, proba_after, list(calibrator.classes_))
        ece_after = expected_calibration_error(y_val, proba_after)
        hours = container_hours(val_df)
        cprec, crec = crash_metrics(y_val, pred_after)
        fa = false_alarms_per_hour(y_val, pred_after, hours)
        keep = (
            brier_after < brier_before
            and ece_after < ece_before
            and gates_passed(crec, cprec, fa)
        )

    selected["calibration"] = {
        "kept": bool(keep),
        "brier_before": round(brier_before, 6),
        "brier_after": None if np.isnan(brier_after) else round(brier_after, 6),
        "ece_before": round(ece_before, 6),
        "ece_after": None if np.isnan(ece_after) else round(ece_after, 6),
    }
    selected["_calibrator"] = calibrator if keep else None
    return selected


def finalize(
    selected: dict, train_df: pd.DataFrame, val_df: pd.DataFrame, test_df: pd.DataFrame
) -> dict:
    """Refit on train+validation and evaluate the held-out test split once."""
    features = selected["features"]
    fit_df = pd.concat([train_df, val_df], ignore_index=True)
    X_fit, y_fit, groups_fit = _matrix(fit_df, features)

    # Clone the chosen estimator with its selected params, then refit.
    base = selected["estimator"]
    final_estimator = base.__class__(**base.get_params())
    if selected["calibration"]["kept"]:
        final_model = CalibratedClassifierCV(
            estimator=final_estimator, method="sigmoid", cv=min(CV_FOLDS, _min_class_count(y_fit))
        )
    else:
        final_model = final_estimator
    final_model.fit(X_fit, y_fit)

    X_test, y_test, _ = _matrix(test_df, features)
    proba_test = final_model.predict_proba(X_test)
    pred_test = final_model.classes_[np.argmax(proba_test, axis=1)]

    hours = container_hours(test_df)
    cprec, crec = crash_metrics(y_test, pred_test)
    test_metrics = {
        "macro_f1": float(f1_score(y_test, pred_test, average="macro", zero_division=0)),
        "crash_precision": cprec,
        "crash_recall": crec,
        "false_alarms_per_hour": false_alarms_per_hour(y_test, pred_test, hours),
        "brier": multiclass_brier(y_test, proba_test, list(final_model.classes_)),
        "ece": expected_calibration_error(y_test, proba_test),
        "confusion_matrix": confusion_matrix(y_test, pred_test, labels=[0, 1, 2]).tolist(),
        "n_rows": int(len(y_test)),
        "container_hours": round(hours, 4),
    }

    bundle = {
        "model": final_model,
        "feature_columns": features,
        "feature_schema_version": 2 if features == V2_FEATURES else 1,
        "classes": [int(c) for c in final_model.classes_],
        "selected_candidate": selected["name"],
        "calibration_kept": selected["calibration"]["kept"],
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "sklearn_version": sklearn.__version__,
    }
    return {"bundle": bundle, "test_metrics": test_metrics, "final_model": final_model}


def _min_class_count(y: np.ndarray) -> int:
    _counts = np.bincount(y.astype(int))
    return int(max(2, _counts[_counts > 0].min()))


def persist(bundle: dict, selection: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    model_path = output_dir / "selected_model.joblib"
    joblib.dump(bundle, model_path)

    selection_path = output_dir / "model_selection.json"
    with open(selection_path, "w", encoding="utf-8") as handle:
        json.dump(selection, handle, indent=2)
    print(f"  Saved bundle  -> {model_path}")
    print(f"  Saved metrics -> {selection_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Leakage-safe v2 model selection")
    parser.add_argument("--input", type=str, default="data/labeled/metrics_labeled.csv")
    parser.add_argument("--manifest", type=str, default="data/labeled/split_manifest.json")
    parser.add_argument("--output-dir", type=str, default="models")
    parser.add_argument("--search-budget", type=int, default=TOTAL_SEARCH_BUDGET)
    parser.add_argument("--cv-folds", type=int, default=CV_FOLDS)
    return parser.parse_args()


def run_selection(
    input_path: Path, manifest_path: Path, output_dir: Path,
    search_budget: int = TOTAL_SEARCH_BUDGET, cv_folds: int = CV_FOLDS,
) -> dict:
    df, manifest, train_df, val_df, test_df = load_labeled_and_split(input_path, manifest_path)
    if train_df.empty or val_df.empty or test_df.empty:
        raise ValueError("A model split is empty — check the split manifest / dataset size.")

    n_iter = max(1, search_budget // 4)
    candidates = build_candidates(n_iter)

    print(f"  Runs: train={train_df[RUN_COLUMN].nunique()} "
          f"val={val_df[RUN_COLUMN].nunique()} test={test_df[RUN_COLUMN].nunique()}")
    print(f"  Rows: train={len(train_df):,} val={len(val_df):,} test={len(test_df):,}")
    print(f"  Searching {len(candidates)} candidates "
          f"({n_iter} configs each, grouped {cv_folds}-fold CV)...\n")

    results = []
    for cand in candidates:
        try:
            res = search_candidate(cand, train_df, val_df, cv_folds)
        except ValueError as exc:
            print(f"    [skip] {cand['name']}: {exc}")
            continue
        results.append(res)
        flag = "OK " if res["gates_passed"] else "gate"
        print(f"    [{flag}] {res['name']:18s} cv_F1={res['cv_macro_f1']:.4f} "
              f"val_F1={res['val_macro_f1']:.4f} "
              f"crashR={res['val_crash_recall']:.3f} crashP={res['val_crash_precision']:.3f}")

    if not results:
        raise RuntimeError("No candidate could be trained.")

    selected = select_candidate(results)
    print(f"\n  Selected: {selected['name']}")
    selected = maybe_calibrate(selected)
    print(f"  Calibration kept: {selected['calibration']['kept']}")

    final = finalize(selected, train_df, val_df, test_df)

    selection_record = {
        "selected_candidate": selected["name"],
        "features": selected["features"],
        "best_params": {k: v for k, v in selected["best_params"].items()},
        "dataset_hash": manifest["dataset_hash"],
        "split_seed": manifest.get("seed"),
        "cv_macro_f1": round(selected["cv_macro_f1"], 6),
        "validation": {
            "macro_f1": round(selected["val_macro_f1"], 6),
            "crash_precision": round(selected["val_crash_precision"], 6),
            "crash_recall": round(selected["val_crash_recall"], 6),
            "false_alarms_per_hour": round(selected["val_false_alarms_per_hour"], 6),
            "gates_passed": selected["gates_passed"],
        },
        "calibration": selected["calibration"],
        "test": {k: v for k, v in final["test_metrics"].items()},
        "candidates": [
            {
                "name": r["name"],
                "cv_macro_f1": round(r["cv_macro_f1"], 6),
                "val_macro_f1": round(r["val_macro_f1"], 6),
                "val_crash_recall": round(r["val_crash_recall"], 6),
                "val_crash_precision": round(r["val_crash_precision"], 6),
                "gates_passed": r["gates_passed"],
            }
            for r in results
        ],
    }
    persist(final["bundle"], selection_record, output_dir)
    return selection_record


def main() -> None:
    args = parse_args()
    print("Pulse ML - Leakage-Safe Model Selection")
    record = run_selection(
        Path(args.input), Path(args.manifest), Path(args.output_dir),
        search_budget=args.search_budget, cv_folds=args.cv_folds,
    )
    test = record["test"]
    print("\n  Final TEST (evaluated once):")
    print(f"    macro-F1={test['macro_f1']:.4f} "
          f"crashR={test['crash_recall']:.3f} crashP={test['crash_precision']:.3f} "
          f"FA/h={test['false_alarms_per_hour']:.3f} ECE={test['ece']:.3f}")


if __name__ == "__main__":
    main()
