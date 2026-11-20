"""
Creates a deterministic, rule-labelled placeholder Random Forest model.

The backend image builds this model when no trained model is present at
app/ml/models/devops_rf_model.pkl. Labels are derived from the features
(not random), so the classifier reacts sensibly to real telemetry patterns:

  2 = IMPENDING_CRASH  — sustained high CPU + memory growth
  1 = TRANSIENT_SPIKE  — high CPU without memory growth, or network bursts
  0 = HEALTHY          — everything else

It stays in place until the Layer 3 trained model is dropped in.

Usage:
    python -m scripts.create_dummy_model
"""
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier

# Feature order MUST match app.ml.classifier.FEATURE_ORDER
FEATURE_NAMES = ["cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta", "net_rx_1m_std", "cpu_mem_ratio"]
OUTPUT_PATH = Path("app/ml/models/devops_rf_model.pkl")
N_SAMPLES = 5000
SEED = 42


def label_features(X: np.ndarray) -> np.ndarray:
    """Apply the labelling rules to a (n, 5) feature matrix."""
    cpu_1m, cpu_5m, mem_delta, net_std = X[:, 0], X[:, 1], X[:, 2], X[:, 3]

    crash = (cpu_1m >= 80) & (cpu_5m >= 75) & (mem_delta >= 100)
    spike = (cpu_1m >= 70) | (net_std >= 30000)

    return np.where(crash, 2, np.where(spike, 1, 0))


def build_model() -> RandomForestClassifier:
    """Sample the feature space, label it by rule, and train the forest."""
    rng = np.random.default_rng(SEED)

    X = np.column_stack([
        rng.uniform(0, 100, N_SAMPLES),           # cpu_1m_avg
        rng.uniform(0, 100, N_SAMPLES),           # cpu_5m_avg
        rng.uniform(-200, 400, N_SAMPLES),        # mem_30s_delta (MB)
        rng.uniform(0, 50000, N_SAMPLES),         # net_rx_1m_std
        rng.uniform(0, 5, N_SAMPLES),             # cpu_mem_ratio
    ])
    y = label_features(X)

    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=10,
        random_state=SEED,
        n_jobs=-1,
    )
    model.fit(X, y)
    return model


def main() -> None:
    model = build_model()

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, OUTPUT_PATH)

    print(f"Placeholder model saved to {OUTPUT_PATH}")
    print(f"   Feature names: {FEATURE_NAMES}")
    print(f"   Classes: {model.classes_}")
    print(f"   Samples: {N_SAMPLES}, Estimators: 100, Max Depth: 10")


if __name__ == "__main__":
    main()
