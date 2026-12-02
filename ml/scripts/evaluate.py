"""
Pulse ML Pipeline — Model Evaluation & Reporting (Step 6)

Generates a comprehensive evaluation package with 7 visualizations, a
machine-readable metrics/gates file, and a detailed text report. Final test and
shifted OOS runs are reported separately; no test rows enter CV or fitting.

7 visualizations:
  1. confusion_matrix.png         — Seaborn heatmap of predictions vs truth
  2. feature_importance.png       — Horizontal bar chart, most → least important
  3. confidence_distribution.png  — Per-class prediction confidence histograms
  4. roc_curves.png               — One-vs-Rest ROC with AUC per class
  5. learning_curve.png           — Train vs validation accuracy as data grows
  6. prediction_timeline.png      — Time-series: actual vs predicted labels
  7. reliability.png               — Confidence vs observed accuracy

Artifacts also include evaluation_metrics.json (all metrics + release gates).

Usage:
    python scripts/evaluate.py
    python scripts/evaluate.py \\
        --model  models/selected_model.joblib \\
        --data   data/labeled/metrics_labeled.csv \\
        --events-file data/raw/events.csv \\
        --output reports/
"""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

import joblib
import matplotlib
matplotlib.use("Agg")  # Non-interactive backend for headless environments
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.metrics import (
    accuracy_score,
    auc,
    classification_report,
    confusion_matrix,
    roc_curve,
)
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedGroupKFold, cross_val_score, learning_curve
from sklearn.preprocessing import label_binarize

if __package__:
    from .split_data import (
        OOS,
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )
else:  # Support direct execution from ml/scripts/.
    from split_data import (  # noqa: E402
        OOS,
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )

if __package__:
    from .evaluation_metrics import (
        class_probabilities,
        event_metrics,
        feature_parity_audit,
        grouped_metrics,
        label_scope_audit,
        measure_artifact,
        release_gates,
        run_level_bootstrap,
        split_isolation_audit,
        summarize_predictions,
        transient_episode_count,
    )
else:  # Support direct execution from ml/scripts/.
    from evaluation_metrics import (  # noqa: E402
        class_probabilities,
        event_metrics,
        feature_parity_audit,
        grouped_metrics,
        label_scope_audit,
        measure_artifact,
        release_gates,
        run_level_bootstrap,
        split_isolation_audit,
        summarize_predictions,
        transient_episode_count,
    )

# ── Feature/target columns are read from the model bundle at runtime. ──
TARGET_COLUMN = "system_state"
RUN_COLUMN = "run_id"
EVENT_COLUMNS = (
    "event_id", "run_id", "pipeline_id", "container_id", "instance_id",
    "event_time", "event_type", "source",
)
BASELINE_FEATURES = [
    "cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta", "net_rx_1m_std", "cpu_mem_ratio",
]

LABEL_NAMES  = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}
CLASS_COLORS = {0: "#a6e3a1", 1: "#f9e2af", 2: "#f38ba8"}  # green / yellow / red

# ── Plot style ─────────────────────────────────────────────────────────
STYLE       = "seaborn-v0_8-darkgrid"
FIGURE_DPI  = 150
PALETTE     = [CLASS_COLORS[i] for i in range(3)]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate trained model and generate visualizations"
    )
    parser.add_argument(
        "--model", type=str, default="models/selected_model.joblib",
        help="Path to model bundle (default: models/selected_model.joblib)"
    )
    parser.add_argument(
        "--data", type=str, default="data/labeled/metrics_labeled.csv",
        help="Path to labeled CSV (default: data/labeled/metrics_labeled.csv)"
    )
    parser.add_argument(
        "--manifest", type=str, default="data/labeled/split_manifest.json",
        help="Path to split_manifest.json (default: data/labeled/split_manifest.json)"
    )
    parser.add_argument(
        "--output", type=str, default="reports/",
        help="Output directory for plots and report (default: reports/)"
    )
    parser.add_argument(
        "--events-file", type=str, default="data/raw/events.csv",
        help="Container-scoped events CSV used for event and label-scope metrics",
    )
    parser.add_argument(
        "--parity-report", type=str, default=None,
        help="JSON replay report with passed/all_finite/max_abs_error for the parity gate",
    )
    return parser.parse_args()


def load_bundle(model_path: Path) -> tuple:
    """Load a training bundle (dict) or a legacy raw estimator.

    Returns ``(model, feature_columns, bundle_meta)``. The Part 5 bundle carries
    its own feature contract so evaluation never hard-codes the v1 columns.
    """
    print(f"  Loading model: {model_path}")
    obj = joblib.load(model_path)
    if isinstance(obj, dict) and "model" in obj:
        return obj["model"], list(obj.get("feature_columns", [])), obj
    # Legacy raw estimator — no embedded feature contract.
    return obj, [], {}


def load_evaluation_split(
    feature_columns: list,
    data_path: Path,
    manifest_path: Path,
) -> tuple:
    """Load labeled data and the persisted run split — no 80/20 reconstruction.

    The held-out ``test`` runs are used for final reporting only. Cross-val and
    learning curves run on ``train + validation`` so the test split never leaks.
    """
    print(f"  Loading data:  {data_path}")
    df = pd.read_csv(data_path)
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

    if not feature_columns:
        raise ValueError(
            "Model bundle carries no feature contract. Re-train with "
            "train_model.py (Part 5) so evaluation uses the persisted split."
        )
    if RUN_COLUMN not in df.columns:
        raise ValueError(
            f"Labeled data is missing the '{RUN_COLUMN}' column required by the "
            "run-scoped split."
        )
    manifest_path = Path(manifest_path)
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"Split manifest not found: {manifest_path}. Run split_data.py first."
        )

    manifest = load_manifest(manifest_path)
    verify_manifest_hash(manifest, df)
    print(f"  Verified dataset hash against split manifest ({manifest['dataset_hash']}).")

    indices = split_row_index(df, cast("dict[str, str]", manifest["assignments"]))
    test_idx = indices[TEST]
    tuning_idx = np.concatenate([indices[TRAIN], indices[VALIDATION]])
    if test_idx.size == 0 or tuning_idx.size == 0:
        raise ValueError("Empty test or tuning split — re-run split_data.py.")

    X = df[feature_columns].fillna(0.0).values.astype(float)
    y = df[TARGET_COLUMN].values.astype(int)
    groups = df[RUN_COLUMN].astype(str).values

    X_test, y_test = X[test_idx], y[test_idx]
    ts_test = df["timestamp"].values[test_idx]
    X_tune, y_tune, g_tune = X[tuning_idx], y[tuning_idx], groups[tuning_idx]

    print(f"  Tune (train+val): {len(X_tune):,} | Test (held-out): {len(X_test):,}")
    return df, X_test, y_test, ts_test, X_tune, y_tune, g_tune


def load_events(path: Path) -> pd.DataFrame:
    """Load scoped events; a missing file leaves event gates unavailable."""
    if not path.exists():
        print(f"  [Events] Not found: {path} (event metrics will be unavailable)")
        return pd.DataFrame(columns=EVENT_COLUMNS)
    events = pd.read_csv(path)
    missing = [column for column in EVENT_COLUMNS if column not in events.columns]
    if missing:
        raise ValueError(f"Event file {path} is missing required columns: {missing}")
    events["event_time"] = pd.to_datetime(events["event_time"], utc=True, errors="raise")
    return events


def evaluate_baseline(tune_df: pd.DataFrame, test_df: pd.DataFrame) -> dict:
    """Fit the corrected five-feature RF on train+val and test it once.

    The baseline never sees test rows during fitting. This keeps the v2
    improvement gate reproducible even though Part 5 persists only the winner.
    """
    missing = [column for column in BASELINE_FEATURES if column not in tune_df.columns or column not in test_df.columns]
    if missing:
        raise ValueError(f"Baseline evaluation requires v1 alias columns: {missing}")
    baseline = RandomForestClassifier(
        n_estimators=100, class_weight="balanced", random_state=42, n_jobs=-1
    )
    X_tune = tune_df[BASELINE_FEATURES].fillna(0.0).to_numpy(dtype=float)
    X_test = test_df[BASELINE_FEATURES].fillna(0.0).to_numpy(dtype=float)
    baseline.fit(X_tune, tune_df[TARGET_COLUMN].to_numpy(dtype=int))
    proba, pred, alerts = class_probabilities(baseline, X_test)
    return {
        "features": BASELINE_FEATURES,
        "metrics": summarize_predictions(
            test_df, test_df[TARGET_COLUMN].to_numpy(dtype=int), proba, pred, alerts
        ),
    }


def _extract_importances(model):
    """Return feature_importances_, unwrapping a calibration wrapper if present."""
    if hasattr(model, "feature_importances_"):
        return model.feature_importances_
    for attr in ("base_estimator", "estimator"):
        inner = getattr(model, attr, None)
        if inner is not None and hasattr(inner, "feature_importances_"):
            return inner.feature_importances_
    calibrated = getattr(model, "calibrated_classifiers_", None)
    if calibrated:
        inner = getattr(calibrated[0], "base_estimator", None) or getattr(
            calibrated[0], "estimator", None
        )
        if inner is not None and hasattr(inner, "feature_importances_"):
            return inner.feature_importances_
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Plot 1: Confusion Matrix
# ─────────────────────────────────────────────────────────────────────────────
def plot_confusion_matrix(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    path: Path,
) -> None:
    """Seaborn heatmap showing correct vs incorrect predictions per class."""
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1, 2])
    labels = [LABEL_NAMES[i] for i in range(3)]

    fig, ax = plt.subplots(figsize=(8, 6))
    sns.heatmap(
        cm, annot=True, fmt="d", cmap="Blues",
        xticklabels=labels, yticklabels=labels,
        linewidths=0.5, ax=ax,
        annot_kws={"size": 14, "weight": "bold"},
    )
    ax.set_xlabel("Predicted Label", fontsize=12, labelpad=10)
    ax.set_ylabel("True Label",      fontsize=12, labelpad=10)
    ax.set_title("Confusion Matrix — Pulse ML Model", fontsize=14, pad=15)
    plt.xticks(rotation=30, ha="right")
    plt.yticks(rotation=0)
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Plot 2: Feature Importance
# ─────────────────────────────────────────────────────────────────────────────
def plot_feature_importance(model, names: list, path: Path) -> bool:
    """Horizontal bar chart sorted most -> least important. Returns False if skipped."""
    importances = _extract_importances(model)
    if importances is None:
        print("  \u23ed  skipped feature_importance.png (model exposes no feature_importances_)")
        return False
    indices = np.argsort(importances)  # ascending for horizontal barh

    fig, ax = plt.subplots(figsize=(9, 5))
    bars = ax.barh(
        [names[i] for i in indices],
        importances[indices],
        color="#89b4fa",
        edgecolor="#1e1e2e",
        linewidth=0.8,
    )
    # Add value labels on each bar
    for bar in bars:
        width = bar.get_width()
        ax.text(
            width + 0.003, bar.get_y() + bar.get_height() / 2,
            f"{width:.4f}", va="center", ha="left", fontsize=10,
        )
    ax.set_xlabel("Importance Score (Gini)", fontsize=12)
    ax.set_title("Feature Importances — Pulse ML Model", fontsize=14, pad=15)
    ax.set_xlim(0, max(importances) * 1.18)
    ax.spines[["top", "right"]].set_visible(False)
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Plot 3: Confidence Distribution
# ─────────────────────────────────────────────────────────────────────────────
def plot_confidence_distribution(
    model, X: np.ndarray, y: np.ndarray, path: Path
) -> None:
    """3-panel histogram: one per class showing prediction confidence scores."""
    proba = model.predict_proba(X)
    fig, axes = plt.subplots(1, 3, figsize=(14, 4), sharey=True)
    fig.suptitle("Prediction Confidence Distribution per Class", fontsize=14, y=1.02)

    for class_idx in range(3):
        ax    = axes[class_idx]
        mask  = y == class_idx          # true samples of this class
        confs = proba[mask, class_idx]  # confidence assigned to correct class

        color = CLASS_COLORS[class_idx]
        ax.hist(confs, bins=20, color=color, edgecolor="white", linewidth=0.6)
        ax.set_title(LABEL_NAMES[class_idx], fontsize=11, pad=8)
        ax.set_xlabel("Confidence Score", fontsize=10)
        if class_idx == 0:
            ax.set_ylabel("Sample Count", fontsize=10)
        ax.set_xlim(0, 1)
        ax.axvline(confs.mean(), color="#cdd6f4", linestyle="--",
                   linewidth=1.5, label=f"Mean: {confs.mean():.2f}")
        ax.legend(fontsize=9)

    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Plot 4: ROC Curves (One-vs-Rest)
# ─────────────────────────────────────────────────────────────────────────────
def plot_roc_curves(
    model, X: np.ndarray, y: np.ndarray, path: Path
) -> None:
    """One-vs-Rest ROC curves with AUC score in legend per class."""
    classes   = [0, 1, 2]
    y_bin     = label_binarize(y, classes=classes)
    y_score   = model.predict_proba(X)

    line_colors = ["#a6e3a1", "#f9e2af", "#f38ba8"]

    fig, ax = plt.subplots(figsize=(8, 7))
    ax.plot([0, 1], [0, 1], "k--", linewidth=1, alpha=0.4, label="Random (AUC = 0.50)")

    for i, cls in enumerate(classes):
        fpr, tpr, _ = roc_curve(y_bin[:, i], y_score[:, i])
        roc_auc     = auc(fpr, tpr)
        ax.plot(
            fpr, tpr,
            color=line_colors[i],
            linewidth=2.5,
            label=f"{LABEL_NAMES[cls]} (AUC = {roc_auc:.4f})",
        )

    ax.set_xlabel("False Positive Rate", fontsize=12)
    ax.set_ylabel("True Positive Rate",  fontsize=12)
    ax.set_title("ROC Curves — One-vs-Rest (Pulse ML Model)", fontsize=14, pad=15)
    ax.legend(loc="lower right", fontsize=10)
    ax.set_xlim((-0.01, 1.01))
    ax.set_ylim((-0.01, 1.02))
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Plot 5: Learning Curve
# ─────────────────────────────────────────────────────────────────────────────
def plot_learning_curve(
    model, X: np.ndarray, y: np.ndarray, path: Path
) -> None:
    """Train vs cross-validated accuracy as a function of training set size."""
    train_sizes, train_scores, val_scores = learning_curve(
        model, X, y,
        cv=5,
        scoring="accuracy",
        train_sizes=np.linspace(0.1, 1.0, 10),
        n_jobs=-1,
        shuffle=False,
    )

    train_mean = train_scores.mean(axis=1)
    train_std  = train_scores.std(axis=1)
    val_mean   = val_scores.mean(axis=1)
    val_std    = val_scores.std(axis=1)

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(train_sizes, train_mean, "o-", color="#89b4fa", linewidth=2,
            markersize=6, label="Training accuracy")
    ax.fill_between(train_sizes, train_mean - train_std, train_mean + train_std,
                    alpha=0.15, color="#89b4fa")
    ax.plot(train_sizes, val_mean, "s-", color="#a6e3a1", linewidth=2,
            markersize=6, label="Cross-val accuracy")
    ax.fill_between(train_sizes, val_mean - val_std, val_mean + val_std,
                    alpha=0.15, color="#a6e3a1")

    ax.set_xlabel("Training Set Size", fontsize=12)
    ax.set_ylabel("Accuracy",          fontsize=12)
    ax.set_title("Learning Curve — Pulse ML Model", fontsize=14, pad=15)
    ax.legend(fontsize=10)
    ax.set_ylim((max(0.0, float(val_mean.min()) - 0.05), 1.01))
    ax.spines[["top", "right"]].set_visible(False)
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Plot 6: Prediction Timeline
# ─────────────────────────────────────────────────────────────────────────────
def plot_prediction_timeline(
    timestamps: np.ndarray,
    y_true: np.ndarray,
    y_pred: np.ndarray,
    path: Path,
) -> None:
    """Time-series scatter plot: true labels (top) vs predicted (bottom)."""
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 6), sharex=True)
    fig.suptitle("Prediction Timeline — Test Set (Pulse ML Model)",
                 fontsize=14, y=1.01)

    ts = pd.to_datetime(timestamps)

    for cls in range(3):
        mask = y_true == cls
        ax1.scatter(ts[mask], y_true[mask], c=CLASS_COLORS[cls],
                    s=4, alpha=0.6, label=LABEL_NAMES[cls])
        mask = y_pred == cls
        ax2.scatter(ts[mask], y_pred[mask], c=CLASS_COLORS[cls],
                    s=4, alpha=0.6)

    ax1.set_ylabel("True Label",      fontsize=11)
    ax2.set_ylabel("Predicted Label", fontsize=11)
    ax2.set_xlabel("Timestamp",       fontsize=11)

    for ax in (ax1, ax2):
        ax.set_yticks([0, 1, 2])
        ax.set_yticklabels(["HEALTHY", "TRANSIENT", "CRASH"], fontsize=8)
        ax.spines[["top", "right"]].set_visible(False)

    # Legend on top panel
    patches = [
        mpatches.Patch(color=CLASS_COLORS[c], label=LABEL_NAMES[c])
        for c in range(3)
    ]
    ax1.legend(handles=patches, loc="upper right", fontsize=8, framealpha=0.7)

    fig.autofmt_xdate()
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Plot 7: Reliability Diagram
# ─────────────────────────────────────────────────────────────────────────────
def plot_reliability(y_true: np.ndarray, proba: np.ndarray, path: Path) -> None:
    """Confidence vs observed accuracy, with a perfect-calibration reference."""
    confidence = np.max(proba, axis=1)
    correct = (np.argmax(proba, axis=1) == y_true).astype(float)
    edges = np.linspace(0.0, 1.0, 11)
    centers, observed, counts = [], [], []
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (confidence > low) & (confidence <= high)
        if mask.any():
            centers.append(confidence[mask].mean())
            observed.append(correct[mask].mean())
            counts.append(int(mask.sum()))

    fig, ax = plt.subplots(figsize=(7, 6))
    ax.plot([0, 1], [0, 1], "k--", linewidth=1, alpha=0.5, label="Perfect calibration")
    ax.plot(centers, observed, "o-", color="#89b4fa", linewidth=2, label="Model")
    for center, accuracy, count in zip(centers, observed, counts):
        ax.annotate(str(count), (center, accuracy), xytext=(4, 4), textcoords="offset points", fontsize=8)
    ax.set_xlabel("Mean predicted confidence")
    ax.set_ylabel("Observed accuracy")
    ax.set_title("Reliability Diagram — Pulse ML Model")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.legend()
    plt.tight_layout()
    fig.savefig(path, dpi=FIGURE_DPI, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✅ {path}")


# ─────────────────────────────────────────────────────────────────────────────
# Text Report
# ─────────────────────────────────────────────────────────────────────────────
def write_text_report(
    model,
    feature_columns: list,
    X_train: np.ndarray,
    X_test: np.ndarray,
    y_train: np.ndarray,
    y_test: np.ndarray,
    y_pred: np.ndarray,
    accuracy: float,
    cv_scores: np.ndarray,
    metrics: dict,
    event_summary: dict,
    gates: list,
    model_path: Path,
    data_path: Path,
    output_dir: Path,
    artifacts: list,
) -> Path:
    """Write the structured text evaluation report to reports/evaluation_report.txt."""
    imp_arr = _extract_importances(model)
    if imp_arr is not None:
        importances = dict(zip(feature_columns, imp_arr))
    else:
        importances = {f: 0.0 for f in feature_columns}
    target_names = [LABEL_NAMES[c] for c in sorted(model.classes_)]
    report = classification_report(y_test, y_pred, target_names=target_names, zero_division=0)
    params = model.get_params()

    bar_width = 12
    max_imp = max(importances.values()) if importances else 0.0
    imp_lines = []
    for feat, imp in sorted(importances.items(), key=lambda x: -x[1]):
        bar = "\u2588" * int(bar_width * imp / max_imp) if max_imp > 0 else ""
        imp_lines.append(f"  {feat:20s}: {imp:.4f}  {bar}")

    report_path = output_dir / "evaluation_report.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        W = 64
        f.write(f"╔{'═'*W}╗\n")
        f.write(f"║{'PULSE ML MODEL — EVALUATION REPORT':^{W}}║\n")
        f.write(f"╚{'═'*W}╝\n\n")
        f.write(f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\n")
        f.write(f"Model:     {model_path}\n")
        f.write(f"Data:      {data_path}\n\n")

        f.write(f"{'═'*W}\n  OVERALL METRICS\n{'═'*W}\n\n")
        f.write(f"  Accuracy:     {accuracy:.4f} ({accuracy*100:.2f}%)\n")
        f.write(f"  Macro-F1:     {metrics['macro_f1']:.4f}\n")
        f.write(f"  Balanced acc: {metrics['balanced_accuracy']:.4f}\n")
        f.write(f"  Crash P/R:    {metrics['crash_precision']:.4f} / {metrics['crash_recall']:.4f}\n")
        f.write(f"  Crash PR-AUC: {metrics['crash_pr_auc']}\n")
        f.write(f"  Brier / ECE:  {metrics['brier']:.4f} / {metrics['ece']:.4f}\n")
        f.write(f"  False alarms: {metrics['false_alarms_per_hour']:.4f} per container-hour (0.70 rule)\n")
        f.write(f"  CV Mean F1:   {cv_scores.mean():.4f} ± {cv_scores.std():.4f}\n")
        f.write(f"  CV F1 Scores: [{', '.join(f'{s:.4f}' for s in cv_scores)}]\n\n")

        f.write(f"{'═'*W}\n  PER-CLASS CLASSIFICATION REPORT\n{'═'*W}\n\n")
        for line in report.splitlines():
            f.write(f"  {line}\n")
        f.write("\n")

        f.write(f"{'═'*W}\n  FEATURE IMPORTANCES\n{'═'*W}\n\n")
        for line in imp_lines:
            f.write(f"{line}\n")
        f.write("\n")

        f.write(f"{'═'*W}\n  MODEL PARAMETERS\n{'═'*W}\n\n")
        f.write(f"  n_estimators:  {params.get('n_estimators', '?')}\n")
        f.write(f"  max_depth:     {params.get('max_depth', '?')}\n")
        f.write(f"  class_weight:  {params.get('class_weight', '?')}\n")
        f.write(f"  n_features:    {model.n_features_in_}\n")
        f.write(f"  classes:       {list(model.classes_)}\n")
        f.write(f"  train_samples: {len(X_train):,}\n")
        f.write(f"  test_samples:  {len(X_test):,}\n\n")

        f.write(f"{'═'*W}\n  EVENT METRICS\n{'═'*W}\n\n")
        if event_summary.get("available"):
            f.write(f"  Crash events:       {event_summary['n_events']}\n")
            f.write(f"  Event recall:       {event_summary['event_recall']:.4f}\n")
            f.write(f"  Alerts >=60s early: {event_summary['early_alert_fraction']:.4f}\n")
            f.write(f"  Median lead time:   {event_summary['median_lead_seconds']} seconds\n\n")
        else:
            f.write(f"  Unavailable: {event_summary.get('reason', 'unknown')}\n\n")

        f.write(f"{'═'*W}\n  SYNTHETIC RELEASE GATES\n{'═'*W}\n\n")
        for gate in gates:
            status = "PASS" if gate["passed"] else "FAIL"
            f.write(f"  [{status}] {gate['name']}: value={gate['value']} threshold={gate['threshold']}\n")
        f.write("\n")

        f.write(f"{'═'*W}\n  GENERATED ARTIFACTS\n{'═'*W}\n\n")
        for artifact in artifacts:
            f.write(f"  {artifact}\n")
        f.write("\n")

    print(f"  ✅ {report_path}")
    return report_path


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────
def main() -> int:
    args = parse_args()
    model_path    = Path(args.model)
    data_path     = Path(args.data)
    manifest_path = Path(args.manifest)
    events_path   = Path(args.events_file)
    output_dir    = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("╔══════════════════════════════════════════════════╗")
    print("║  Pulse ML — Model Evaluation")
    print(f"║  Model:    {model_path}")
    print(f"║  Data:     {data_path}")
    print(f"║  Manifest: {manifest_path}")
    print(f"║  Events:   {events_path}")
    print(f"║  Output:   {output_dir}")
    print("╚══════════════════════════════════════════════════╝\n")

    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path}. Run train_model.py first.")
    if not data_path.exists():
        raise FileNotFoundError(f"Labeled data not found: {data_path}. Run label_data.py first.")

    plt.style.use(STYLE)

    load_start = time.perf_counter()
    model, feature_columns, bundle = load_bundle(model_path)
    load_seconds = time.perf_counter() - load_start
    df, X_test, y_test, ts_test, X_tune, y_tune, g_tune = load_evaluation_split(
        feature_columns, data_path, manifest_path
    )
    manifest = load_manifest(manifest_path)
    assignments = cast("dict[str, str]", manifest["assignments"])
    indices = split_row_index(df, assignments)
    test_df = df.iloc[indices[TEST]].reset_index(drop=True)
    tune_df = df.iloc[np.concatenate([indices[TRAIN], indices[VALIDATION]])].reset_index(drop=True)
    oos_df = df.iloc[indices[OOS]].reset_index(drop=True)
    events = load_events(events_path)

    proba_test, pred_test, alerts_test = class_probabilities(model, X_test)
    metrics = summarize_predictions(test_df, y_test, proba_test, pred_test, alerts_test)
    artifact_metrics = measure_artifact(model, X_test, model_path, load_seconds)
    baseline = evaluate_baseline(tune_df, test_df)

    test_events = events.loc[events[RUN_COLUMN].isin(test_df[RUN_COLUMN].astype(str))].copy()
    event_summary = event_metrics(test_df, test_events, alerts_test)
    evaluation_df = pd.concat([test_df, oos_df], ignore_index=True)
    evaluation_events = events.loc[events[RUN_COLUMN].isin(evaluation_df[RUN_COLUMN].astype(str))].copy()
    label_audit = label_scope_audit(evaluation_df, evaluation_events)
    crash_event_runs = set(test_events.loc[test_events["event_type"] == "crash", RUN_COLUMN].astype(str))
    test_counts = {
        "crash_events": int(event_summary.get("n_events", 0)),
        "non_crash_runs": int(len(set(test_df[RUN_COLUMN].astype(str)) - crash_event_runs)),
        "transient_episodes": transient_episode_count(test_df),
    }

    oos_metrics = None
    oos_event_summary = None
    oos_groups = []
    if not oos_df.empty:
        X_oos = oos_df[feature_columns].fillna(0.0).to_numpy(dtype=float)
        y_oos = oos_df[TARGET_COLUMN].to_numpy(dtype=int)
        proba_oos, pred_oos, alerts_oos = class_probabilities(model, X_oos)
        oos_metrics = summarize_predictions(oos_df, y_oos, proba_oos, pred_oos, alerts_oos)
        oos_groups = grouped_metrics(oos_df, y_oos, pred_oos, alerts_oos)
        oos_events = events.loc[events[RUN_COLUMN].isin(oos_df[RUN_COLUMN].astype(str))].copy()
        oos_event_summary = event_metrics(oos_df, oos_events, alerts_oos)

    print("\n  Running grouped 5-fold cross-validation on tuning splits...")
    splitter = StratifiedGroupKFold(n_splits=5)
    folds = list(splitter.split(X_tune, y_tune, g_tune))
    cv_folds = [(fit, val, g_tune) for fit, val in folds]
    cv_scores = cross_val_score(
        model, X_tune, y_tune, groups=g_tune, cv=folds,
        scoring="f1_weighted", n_jobs=-1,
    )
    split_audit = split_isolation_audit(assignments, cv_folds)
    parity_report = None
    if args.parity_report:
        parity_path = Path(args.parity_report)
        if not parity_path.exists():
            raise FileNotFoundError(f"Parity report not found: {parity_path}")
        parity_report = json.loads(parity_path.read_text(encoding="utf-8"))
    parity_audit = feature_parity_audit(parity_report)

    bootstrap = run_level_bootstrap(
        test_df, y_test, pred_test, alerts_test, proba_test
    )
    gates = release_gates(
        metrics,
        oos_metrics=oos_metrics,
        baseline_macro_f1=baseline["metrics"]["macro_f1"],
        selected_schema_version=int(bundle.get("feature_schema_version", 1)),
        split_audit=split_audit,
        parity_audit=parity_audit,
        artifact_metrics=artifact_metrics,
        test_counts=test_counts,
        label_audit=label_audit,
        event_summary=event_summary,
        feature_values_finite=bool(np.isfinite(X_test).all() and np.isfinite(X_tune).all()),
    )
    all_passed = all(gate["passed"] for gate in gates)

    print("\n  Generating visualizations...\n")
    artifacts = []
    p = output_dir / "confusion_matrix.png"
    plot_confusion_matrix(y_test, pred_test, p)
    artifacts.append(str(p))

    p = output_dir / "feature_importance.png"
    if plot_feature_importance(model, feature_columns, p):
        artifacts.append(str(p))

    p = output_dir / "confidence_distribution.png"
    plot_confidence_distribution(model, X_test, y_test, p)
    artifacts.append(str(p))

    p = output_dir / "roc_curves.png"
    plot_roc_curves(model, X_test, y_test, p)
    artifacts.append(str(p))

    p = output_dir / "learning_curve.png"
    print("  Generating learning curve (slower — trains multiple models)...")
    plot_learning_curve(model, X_tune, y_tune, p)
    artifacts.append(str(p))

    p = output_dir / "prediction_timeline.png"
    plot_prediction_timeline(ts_test, y_test, pred_test, p)
    artifacts.append(str(p))

    p = output_dir / "reliability.png"
    plot_reliability(y_test, proba_test, p)
    artifacts.append(str(p))

    metrics_path = output_dir / "evaluation_metrics.json"
    metrics_payload = {
        "dataset_hash": manifest["dataset_hash"],
        "selected_candidate": bundle.get("selected_candidate"),
        "feature_schema_version": bundle.get("feature_schema_version"),
        "test": metrics,
        "baseline_v1": baseline,
        "oos": oos_metrics,
        "events": event_summary,
        "oos_events": oos_event_summary,
        "test_counts": test_counts,
        "label_scope_audit": label_audit,
        "split_isolation": split_audit,
        "feature_parity": parity_audit,
        "run_level_bootstrap": bootstrap,
        "segments": {"test": grouped_metrics(test_df, y_test, pred_test, alerts_test), "oos": oos_groups},
        "artifact": artifact_metrics,
        "gates": gates,
        "all_gates_passed": all_passed,
    }
    metrics_path.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")
    artifacts.append(str(metrics_path))
    print(f"  ✅ {metrics_path}")

    p = output_dir / "evaluation_report.txt"
    write_text_report(
        model, feature_columns, X_tune, X_test, y_tune, y_test, pred_test,
        accuracy_score(y_test, pred_test), cv_scores, metrics, event_summary, gates,
        model_path, data_path, output_dir, artifacts + [str(p)],
    )
    artifacts.append(str(p))

    print(f"\n{'='*55}")
    print(f"  Macro-F1: {metrics['macro_f1']:.4f} | Crash R/P: {metrics['crash_recall']:.3f}/{metrics['crash_precision']:.3f}")
    print(f"  Release gates: {sum(gate['passed'] for gate in gates)}/{len(gates)} passed")
    for gate in gates:
        if not gate["passed"]:
            print(f"    FAIL {gate['name']}: {gate['value']} (required {gate['threshold']})")
    print(f"  Artifacts: {len(artifacts)} files in {output_dir}")
    print(f"{'='*55}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())


if __name__ == "__main__":
    main()
