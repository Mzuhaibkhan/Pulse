"""
Pulse ML Pipeline — Model Training & Export (Step 5)

Trains a Random Forest classifier on the labeled dataset and serializes it
for Layer 2's inference engine.

Training configuration:
  Algorithm:      RandomForestClassifier
  n_estimators:   100
  max_depth:      10
  class_weight:   "balanced"  (handles class imbalance automatically)
  random_state:   42
  n_jobs:         -1          (use all CPU cores)
  Split:          80/20, shuffle=False  (CRITICAL: preserves temporal order)

Feature order (MUST match Layer 2's classifier.py):
  [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]

Outputs:
  models/devops_rf_model.pkl           — primary model (loaded by Layer 2)
  models/devops_rf_model_v<ts>.pkl     — versioned backup
  models/training_metadata.json        — training provenance record
  ../backend/app/ml/models/            — auto-copied for Layer 2

Usage:
    python scripts/train_model.py
    python scripts/train_model.py --tune   # GridSearchCV (slower, better)
    python scripts/train_model.py \\
        --input  data/labeled/metrics_labeled.csv \\
        --output models/devops_rf_model.pkl
"""

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GridSearchCV, cross_val_score
from sklearn.metrics import classification_report, accuracy_score
import pandas as pd

# ── Feature contract — must match Layer 2's classifier.py exactly ──────
FEATURE_COLUMNS = [
    "cpu_1m_avg",      # Feature 0
    "cpu_5m_avg",      # Feature 1
    "mem_30s_delta",   # Feature 2
    "net_rx_1m_std",   # Feature 3
    "cpu_mem_ratio",   # Feature 4
]
TARGET_COLUMN = "system_state"

# ── Default hyperparameters ─────────────────────────────────────────────
DEFAULT_PARAMS = {
    "n_estimators": 100,
    "max_depth":    10,
    "class_weight": "balanced",
    "random_state": 42,
    "n_jobs":       -1,
}

# ── GridSearchCV tuning grid ────────────────────────────────────────────
TUNING_GRID = {
    "n_estimators":    [50, 100, 200],
    "max_depth":       [5, 10, 15, 20, None],
    "min_samples_split": [2, 5, 10],
    "min_samples_leaf":  [1, 2, 4],
    "class_weight":    ["balanced", None],
}

LABEL_NAMES = {0: "HEALTHY", 1: "TRANSIENT_SPIKE", 2: "IMPENDING_CRASH"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train RandomForest classifier on labeled telemetry"
    )
    parser.add_argument(
        "--input", type=str,
        default="data/labeled/metrics_labeled.csv",
        help="Path to labeled CSV (default: data/labeled/metrics_labeled.csv)"
    )
    parser.add_argument(
        "--output", type=str,
        default="models/devops_rf_model.pkl",
        help="Output path for trained model (default: models/devops_rf_model.pkl)"
    )
    parser.add_argument(
        "--tune", action="store_true",
        help="Run GridSearchCV hyperparameter tuning (slower, better accuracy)"
    )
    return parser.parse_args()


def load_and_split(input_path: Path) -> tuple:
    """Steps 1-3: Load, prepare features, and split the labeled dataset.

    CRITICAL: shuffle=False preserves temporal order.
    Shuffling would create data leakage — rolling-window features computed
    from future samples would appear in the training set.

    Returns:
        X_train, X_test, y_train, y_test, timestamps_test, data_hash
    """
    print(f"  [1/9] Loading labeled data from {input_path}...")
    df = pd.read_csv(input_path)
    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"        Loaded {len(df):,} rows")

    # Validate feature columns
    missing_features = [c for c in FEATURE_COLUMNS if c not in df.columns]
    if missing_features:
        raise ValueError(
            f"Missing feature columns: {missing_features}. "
            f"Run feature_engineer.py before train_model.py."
        )
    if TARGET_COLUMN not in df.columns:
        raise ValueError(
            f"Missing target column '{TARGET_COLUMN}'. "
            f"Run label_data.py before train_model.py."
        )

    # ── Step 2: Prepare X and y ──
    print(f"  [2/9] Preparing features and labels...")
    X = df[FEATURE_COLUMNS].fillna(0.0).values.astype(float)
    y = df[TARGET_COLUMN].values.astype(int)

    class_dist = {LABEL_NAMES[c]: int((y == c).sum()) for c in sorted(set(y))}
    print(f"        Class distribution: {class_dist}")

    # Compute reproducible hash of the dataset for metadata
    data_hash = hashlib.md5(X.tobytes()).hexdigest()[:16]

    # Compute timestamps for test set (used in evaluation)
    if "timestamp" in df.columns:
        timestamps = pd.to_datetime(df["timestamp"]).values
    else:
        timestamps = None

    # ── Step 3: Temporal train/test split ──
    # shuffle=False is CRITICAL: preserves time ordering
    print(f"  [3/9] Splitting: 80% train / 20% test (temporal, no shuffle)...")
    split_idx = int(len(X) * 0.80)
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]
    ts_test = timestamps[split_idx:] if timestamps is not None else None
    print(f"        Train: {len(X_train):,} | Test: {len(X_test):,}")

    return X_train, X_test, y_train, y_test, ts_test, data_hash


def train_model(
    X_train: np.ndarray,
    y_train: np.ndarray,
    tune: bool,
) -> tuple:
    """Step 4: Train the Random Forest classifier.

    Args:
        X_train: Training feature matrix.
        y_train: Training labels.
        tune: If True, run GridSearchCV to find best hyperparameters.

    Returns:
        Tuple of (trained_model, final_params).
    """
    if tune:
        print(f"  [4/9] GridSearchCV hyperparameter tuning "
              f"({len(TUNING_GRID['n_estimators'])} × "
              f"{len(TUNING_GRID['max_depth'])} × "
              f"... combinations)...")
        print(f"        This may take several minutes...")
        base = RandomForestClassifier(random_state=42, n_jobs=-1)
        search = GridSearchCV(
            estimator=base,
            param_grid=TUNING_GRID,
            scoring="f1_weighted",
            cv=5,
            n_jobs=-1,
            verbose=1,
        )
        search.fit(X_train, y_train)
        model = search.best_estimator_
        final_params = search.best_params_
        print(f"        Best params: {final_params}")
        print(f"        Best CV F1:  {search.best_score_:.4f}")
    else:
        print(f"  [4/9] Training RandomForestClassifier (default params)...")
        model = RandomForestClassifier(**DEFAULT_PARAMS)
        model.fit(X_train, y_train)
        final_params = DEFAULT_PARAMS

    return model, final_params


def evaluate_model(
    model: RandomForestClassifier,
    X_train: np.ndarray,
    X_test: np.ndarray,
    y_train: np.ndarray,
    y_test: np.ndarray,
) -> tuple:
    """Steps 5-6: Evaluate model performance on the held-out test set.

    Returns:
        Tuple of (accuracy, cv_scores, feature_importances_dict).
    """
    # ── Step 5: Test set evaluation ──
    print(f"  [5/9] Evaluating on test set...")
    y_pred = model.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)

    target_names = [LABEL_NAMES[c] for c in sorted(model.classes_)]
    report = classification_report(
        y_test, y_pred,
        target_names=target_names,
        zero_division=0,
    )
    print(f"\n  Test Accuracy: {accuracy:.4f} ({accuracy*100:.2f}%)")
    print(f"\n  Classification Report:\n")
    for line in report.splitlines():
        print(f"    {line}")

    # ── Step 6: Cross-validation on training set ──
    print(f"\n  [6/9] 5-fold cross-validation on training set...")
    cv_scores = cross_val_score(
        model, X_train, y_train,
        cv=5, scoring="f1_weighted", n_jobs=-1,
    )
    print(f"        CV F1: {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")
    print(f"        Scores: {[f'{s:.4f}' for s in cv_scores]}")

    # ── Feature importances ──
    importances = dict(zip(FEATURE_COLUMNS, model.feature_importances_))
    print(f"\n  Feature Importances:")
    bar_width = 20
    for feat, imp in sorted(importances.items(), key=lambda x: -x[1]):
        bar = "█" * int(bar_width * imp)
        print(f"    {feat:20s}: {imp:.4f}  {bar}")

    return accuracy, cv_scores, importances


def serialize_model(
    model: RandomForestClassifier,
    output_path: Path,
) -> None:
    """Steps 7-8: Save the model and create a versioned backup."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # ── Step 7: Save primary model ──
    print(f"\n  [7/9] Saving model to {output_path}...")
    joblib.dump(model, output_path)
    size_kb = output_path.stat().st_size / 1024
    print(f"        Saved ({size_kb:.1f} KB)")

    # ── Versioned backup ──
    version = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    versioned_path = output_path.parent / f"devops_rf_model_v{version}.pkl"
    shutil.copy2(output_path, versioned_path)
    print(f"        Versioned backup: {versioned_path.name}")

    # ── Step 8: Copy to Layer 2 backend ──
    backend_dir = Path("../backend/app/ml/models")
    if backend_dir.exists() or True:  # Create even if parent doesn't exist yet
        backend_dir.mkdir(parents=True, exist_ok=True)
        backend_dest = backend_dir / "devops_rf_model.pkl"
        shutil.copy2(output_path, backend_dest)
        print(f"\n  [8/9] Copied to Layer 2: {backend_dest}")
    else:
        print(f"  [8/9] Layer 2 backend not found at {backend_dir} — skipping copy")


def save_metadata(
    output_path: Path,
    final_params: dict,
    accuracy: float,
    cv_scores: np.ndarray,
    importances: dict,
    n_train: int,
    n_test: int,
    data_hash: str,
    model: RandomForestClassifier,
) -> None:
    """Step 9: Save training provenance record as JSON."""
    print(f"  [9/9] Saving training metadata...")
    metadata = {
        "trained_at":    datetime.now(timezone.utc).isoformat(),
        "model_type":    "RandomForestClassifier",
        "sklearn_version": sklearn.__version__,
        "parameters":    {
            k: v for k, v in final_params.items()
            if k not in ("n_jobs",)  # Non-reproducible params excluded
        },
        "features":      FEATURE_COLUMNS,
        "target":        TARGET_COLUMN,
        "classes":       list(int(c) for c in model.classes_),
        "n_train_samples": n_train,
        "n_test_samples":  n_test,
        "accuracy":        round(float(accuracy), 6),
        "cv_mean_f1":      round(float(cv_scores.mean()), 6),
        "cv_std_f1":       round(float(cv_scores.std()), 6),
        "cv_scores":       [round(float(s), 6) for s in cv_scores],
        "feature_importances": {k: round(float(v), 6) for k, v in importances.items()},
        "data_hash":     data_hash,
    }

    metadata_path = output_path.parent / "training_metadata.json"
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2)
    print(f"        Saved to {metadata_path}")


def main():
    args = parse_args()
    input_path  = Path(args.input)
    output_path = Path(args.output)

    print(f"╔══════════════════════════════════════════════════╗")
    print(f"║  Pulse ML — Model Training")
    print(f"║  Input:  {input_path}")
    print(f"║  Output: {output_path}")
    print(f"║  Tuning: {'GridSearchCV (5-fold)' if args.tune else 'Default params'}")
    print(f"╚══════════════════════════════════════════════════╝\n")

    if not input_path.exists():
        raise FileNotFoundError(
            f"Labeled CSV not found: {input_path}. "
            f"Run label_data.py first."
        )

    # Execute the 9-step pipeline
    X_train, X_test, y_train, y_test, ts_test, data_hash = load_and_split(input_path)
    model, final_params = train_model(X_train, y_train, args.tune)
    accuracy, cv_scores, importances = evaluate_model(
        model, X_train, X_test, y_train, y_test
    )
    serialize_model(model, output_path)
    save_metadata(
        output_path, final_params, accuracy, cv_scores, importances,
        len(X_train), len(X_test), data_hash, model,
    )

    print(f"\n{'='*55}")
    print(f"  ✅ Training complete!")
    print(f"     Model:    {output_path}")
    print(f"     Accuracy: {accuracy:.4f} ({accuracy*100:.2f}%)")
    print(f"     CV F1:    {cv_scores.mean():.4f} ± {cv_scores.std():.4f}")
    print(f"{'='*55}")


if __name__ == "__main__":
    main()
