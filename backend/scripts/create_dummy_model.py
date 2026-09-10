"""
Creates a dummy Random Forest model for Layer 2 development.

This model produces structurally valid predictions with realistic
class distributions. It will be replaced by the real trained model
from Layer 3.

Usage:
    python -m scripts.create_dummy_model
"""
import numpy as np
from sklearn.ensemble import RandomForestClassifier
import joblib
from pathlib import Path

# Generate synthetic training data with realistic distributions
np.random.seed(42)
n_samples = 1000

# Simulate feature distributions
X = np.column_stack([
    np.random.normal(50, 20, n_samples),    # cpu_1m_avg (centered around 50%)
    np.random.normal(45, 18, n_samples),    # cpu_5m_avg (slightly lower)
    np.random.normal(0, 5, n_samples),      # mem_30s_delta (centered at 0, leaks are positive)
    np.random.normal(10000, 5000, n_samples),  # net_rx_1m_std
    np.random.normal(1.0, 0.5, n_samples),  # cpu_mem_ratio
])

# Realistic class distribution: 70% healthy, 20% transient, 10% crash
y = np.random.choice([0, 1, 2], n_samples, p=[0.7, 0.2, 0.1])

# Train model
model = RandomForestClassifier(
    n_estimators=100,
    max_depth=10,
    random_state=42,
    n_jobs=-1,
)
model.fit(X, y)

# Save
output_path = Path("app/ml/models/devops_rf_model.pkl")
output_path.parent.mkdir(parents=True, exist_ok=True)
joblib.dump(model, output_path)

print(f"✅ Dummy model saved to {output_path}")
print(f"   Feature names: [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]")
print(f"   Classes: {model.classes_}")
print(f"   Samples: {n_samples}, Estimators: 100, Max Depth: 10")
