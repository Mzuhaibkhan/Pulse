"""
Pulse ML Pipeline — Model Evaluation & Reporting (Step 6)

Generates a comprehensive evaluation package with 6 visualizations and a
detailed text report. These artifacts are critical for project documentation.

6 visualizations:
  1. confusion_matrix.png         — Seaborn heatmap of predictions vs truth
  2. feature_importance.png       — Horizontal bar chart, most → least important
  3. confidence_distribution.png  — Per-class prediction confidence histograms
  4. roc_curves.png               — One-vs-Rest ROC with AUC per class
  5. learning_curve.png           — Train vs validation accuracy as data grows
  6. prediction_timeline.png      — Time-series: actual vs predicted labels

Usage:
    python scripts/evaluate.py
    python scripts/evaluate.py \\
        --model  models/devops_rf_model.pkl \\
        --data   data/labeled/metrics_labeled.csv \\
        --output reports/
"""

import argparse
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
from sklearn.model_selection import StratifiedGroupKFold, cross_val_score, learning_curve
from sklearn.preprocessing import label_binarize

if __package__:
    from .split_data import (
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )
else:  # Support direct execution from ml/scripts/.
    from split_data import (  # noqa: E402
        TEST,
        TRAIN,
        VALIDATION,
        load_manifest,
        split_row_index,
        verify_manifest_hash,
    )

# ── Feature/target columns are read from the model bundle at runtime. ──
TARGET_COLUMN = "system_state"
RUN_COLUMN = "run_id"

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
    ax.set_xlim([-0.01, 1.01])
    ax.set_ylim([-0.01, 1.02])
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
    ax.set_ylim([max(0, val_mean.min() - 0.05), 1.01])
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

        f.write(f"{'═'*W}\n  GENERATED ARTIFACTS\n{'═'*W}\n\n")
        for artifact in artifacts:
            f.write(f"  {artifact}\n")
        f.write("\n")

    print(f"  ✅ {report_path}")
    return report_path


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────
def main():
    args = parse_args()
    model_path    = Path(args.model)
    data_path     = Path(args.data)
    manifest_path = Path(args.manifest)
    output_dir    = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("╔══════════════════════════════════════════════════╗")
    print("║  Pulse ML — Model Evaluation")
    print(f"║  Model:    {model_path}")
    print(f"║  Data:     {data_path}")
    print(f"║  Manifest: {manifest_path}")
    print(f"║  Output:   {output_dir}")
    print("╚══════════════════════════════════════════════════╝\n")

    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path}. Run train_model.py first.")
    if not data_path.exists():
        raise FileNotFoundError(f"Labeled data not found: {data_path}. Run label_data.py first.")

    plt.style.use(STYLE)

    # Load bundle + persisted run split (no 80/20 reconstruction).
    model, feature_columns, _bundle = load_bundle(model_path)
    _df, X_test, y_test, ts_test, X_tune, y_tune, g_tune = load_evaluation_split(
        feature_columns, data_path, manifest_path
    )
    y_pred = model.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)

    # Cross-validation on train+validation only, grouped by run (never test).
    print("\n  Running grouped 5-fold cross-validation on tuning splits...")
    splitter = StratifiedGroupKFold(n_splits=5)
    cv_scores = cross_val_score(
        model, X_tune, y_tune,
        groups=g_tune,
        cv=splitter.split(X_tune, y_tune, g_tune),
        scoring="f1_weighted", n_jobs=-1,
    )

    print("\n  Generating visualizations...\n")

    artifacts = []

    # Plot 1
    p = output_dir / "confusion_matrix.png"
    plot_confusion_matrix(y_test, y_pred, p)
    artifacts.append(str(p))

    # Plot 2 (skipped for models that expose no feature importances)
    p = output_dir / "feature_importance.png"
    if plot_feature_importance(model, feature_columns, p):
        artifacts.append(str(p))

    # Plot 3
    p = output_dir / "confidence_distribution.png"
    plot_confidence_distribution(model, X_test, y_test, p)
    artifacts.append(str(p))

    # Plot 4
    p = output_dir / "roc_curves.png"
    plot_roc_curves(model, X_test, y_test, p)
    artifacts.append(str(p))

    # Plot 5 (learning curve runs on tuning data only)
    p = output_dir / "learning_curve.png"
    print("  Generating learning curve (slower — trains multiple models)...")
    plot_learning_curve(model, X_tune, y_tune, p)
    artifacts.append(str(p))

    # Plot 6
    p = output_dir / "prediction_timeline.png"
    plot_prediction_timeline(ts_test, y_test, y_pred, p)
    artifacts.append(str(p))

    # Text report
    p = output_dir / "evaluation_report.txt"
    write_text_report(
        model, feature_columns, X_tune, X_test, y_tune, y_test, y_pred,
        accuracy, cv_scores, model_path, data_path, output_dir,
        artifacts + [str(p)],
    )
    artifacts.append(str(p))

    print(f"\n{'='*55}")
    print("  ✅ Evaluation complete!")
    print(f"     Accuracy: {accuracy:.4f} ({accuracy*100:.2f}%)")
    print(f"     CV F1:    {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")
    print(f"     Artifacts: {len(artifacts)} files in {output_dir}")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
