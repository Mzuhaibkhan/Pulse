# Pulse ML Pipeline — Layer 3

Pulse learns three container-health states from time-aware telemetry features.
The training and release process uses a deterministic synthetic benchmark. Its
metrics measure performance on that benchmark only; they are **not** evidence of
production accuracy, reliability, or safety.

| State | Code | Meaning | Action |
|---|---|---|---|
| HEALTHY | 0 | Normal operation | None |
| TRANSIENT_SPIKE | 1 | High load expected to recover | None |
| IMPENDING_CRASH | 2 | Failure predicted within the 180-second horizon | Auto-remediate at confidence >= 0.70 |

## Quick start

Run from `ml/` in a Python 3.11 environment:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/run_pipeline.py
```

The default benchmark generates 60 standard runs and 12 shifted OOS runs for
each of ten scenario families: 600 standard runs and 120 OOS runs. For a smaller
smoke test (not sufficient for all release gates):

```powershell
python scripts/run_pipeline.py --runs-per-scenario 6 --oos-runs-per-scenario 2
```

Docker is not required for synthetic training or the unit tests.

## Eight-step pipeline

| Step | Shared entry point | Output |
|---|---|---|
| 1 | `generate_synthetic_data.py` | `data/raw/container_metrics_raw.csv`, `events.csv`, `crash_timestamps.txt` |
| 2 | `preprocess.py` | `data/processed/metrics_cleaned.csv` |
| 3 | `feature_engineer.py` | `data/processed/metrics_featured.csv` |
| 4 | `label_data.py` | `data/labeled/metrics_labeled.csv` |
| 5 | `split_data.py` | `data/labeled/split_manifest.json` |
| 6 | `train_model.py` | `models/selected_model.joblib`, `models/model_selection.json` |
| 7 | `feature_parity.py`, `evaluate.py` | `reports/feature_parity.json`, `reports/evaluation_metrics.json`, `reports/evaluation_report.txt`, plots |
| 8 | `export_bundle.py` | `backend/app/ml/models/devops_rf_model.pkl` |

Each step runs in its own process. Step 7 first replays one run per
scenario through the offline and live feature engines, then evaluates the model
with that parity report. A nonzero evaluation or export status fails
the pipeline; missing expected outputs are errors rather than warnings.

## Synthetic benchmark methodology

- Ten scenario families cover steady load, memory leaks, CPU spikes, network
  bursts, crash precursors, counter resets, telemetry gaps, and related faults.
- Every run has stable `run_id`, `pipeline_id`, `container_id`, and `instance_id`
  provenance. Synthetic metrics include shuffled rows, duplicates, missing
  values, cumulative counters, resets, and gaps.
- Crash events are scoped to a run/pipeline/container/instance. They never label
  another container or run.
- The prediction horizon is 180 seconds. Rows at or after a crash are excluded;
  non-crash runs are right-censored for the final 180 seconds.
- Warm-up rows are removed, and histories reset after telemetry gaps greater
  than 10 seconds.
- A fixed seed and start time produce identical benchmark content. The generator
  writes explicit event provenance rather than relying on global crash times.

These controlled scenarios test implementation invariants and comparative model
behavior. They cannot reproduce every production workload, failure mode, sensor
artifact, or remediation consequence.

## Features and labels

Feature schema v2 has 17 ordered features defined in
`backend/app/ml/contracts.py`. Windows use elapsed timestamps, not row counts.
Offline features call the same `app.ml.feature_math.compute_features` function as
the backend, with parity checked during evaluation.

The five legacy feature names remain aliases for compatibility with the
build-time dummy model. A released v2 bundle must contain the exact canonical
17-feature order; the backend rejects reordered or incomplete contracts.

## Leakage-safe splitting and model selection

Whole runs are assigned to train/validation/test in a 60/20/20 ratio within each
scenario family. Rows from one run never cross split boundaries. Shifted OOS
runs are reserved and are not used for tuning or calibration.

`split_manifest.json` records assignments, coverage, seed, and a full SHA-256
dataset fingerprint. Training and evaluation verify that fingerprint before
using the split.

Four candidates are compared with grouped cross-validation: the corrected
five-feature Random Forest baseline and v2 Random Forest, Extra Trees, and Hist
Gradient Boosting models. Validation data controls selection, calibration, and
candidate gates. The test split is reserved for final reporting. Calibration is
kept only when validation metrics improve.

## Release gates and export

`evaluate.py` reports class metrics, event detection, lead time, false alarms,
calibration, run-level bootstrap intervals, latency, split isolation, label
scope, artifact size, and OOS behavior. Export is permitted only when
`all_gates_passed` is true and every gate record passes.

The gates include:

- zero cross-container label violations and zero run overlap;
- offline/backend feature parity and finite features;
- minimum held-out crash events, non-crash runs, and transient episodes;
- macro-F1 >= 0.80, crash recall >= 0.90, crash precision >= 0.85;
- event recall >= 0.85, early-alert fraction >= 0.80, false alarms <= 0.10/hour;
- ECE <= 0.08 and Brier score <= 0.20;
- v2 macro-F1 improvement >= 0.03 over the corrected baseline;
- bounded OOS degradation and false-alarm increase;
- bundle size <= 10 MB, load time <= 2 seconds, p95 single inference <= 5 ms.

These are synthetic release thresholds, not production service-level
objectives. Passing them does not establish real-world accuracy or guarantee
that automated remediation is safe.

Export validates the selected model and passing report, writes a temporary
bundle, backs up the active artifact as `.bak`, and atomically installs the new
bundle. A failed installation restores the previous artifact. Raw training
artifacts and notebook models are never copied directly into the backend.

## Resume safety

The runner writes `reports/pipeline_state.json` after every successful step. Each
record contains SHA-256 hashes of inputs and outputs plus the feature schema
version. Resume is allowed only when the configuration, schema, and all skipped
steps' hashes still match:

```powershell
# After fixing step 6, with the same configuration:
python scripts/run_pipeline.py --from-step 6
```

If configuration or artifacts changed, the runner refuses the resume. Start
again from step 1 to regenerate the pipeline and split manifest.

## Optional Redis Streams capture

Live capture is optional and non-gating for synthetic-only training:

```powershell
python scripts/capture_telemetry.py --duration 300 --output data/raw/
```

Capture uses the independent `pulse-ml-capture` consumer group, so it does not
consume the backend group's messages. It supports single-container and batch
payloads, preserves source timestamps, drains pending messages, and ACKs only
after CSV writes. Every invocation writes a unique timestamped CSV.

Live capture does not manufacture crash labels. A corresponding scoped events
file is still required for run-scoped labeling and event-level release gates.

## Notebook and tests

Generate the interactive notebook with:

```powershell
python scripts/generate_notebook.py
```

The generated notebook calls shared generation, preprocessing, feature,
labeling, splitting, training, evaluation, and export functions. It does not
duplicate formulas or copy a raw estimator into the backend.

Run the unit suite from the repository root:

```powershell
pytest tests/unit/ -v
```
