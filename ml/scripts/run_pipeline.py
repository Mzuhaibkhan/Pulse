"""Run the eight-step, release-gated Pulse ML pipeline.

Resume state records SHA-256 hashes for every step input/output and the feature
schema version. A resume is refused unless the configuration and every earlier
step's recorded hashes still match the files on disk.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__:
    from .common import FEATURE_SCHEMA_VERSION
else:  # Support direct execution from ml/scripts/.
    from common import FEATURE_SCHEMA_VERSION  # noqa: E402

ML_ROOT = Path(__file__).resolve().parents[1]
STATE_VERSION = 1


@dataclass(frozen=True)
class PipelineStep:
    number: int
    name: str
    script: str
    args: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    pre_commands: tuple[tuple[str, tuple[str, ...]], ...] = ()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_hashes(root: Path, paths: tuple[str, ...]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for relative in paths:
        path = root / relative
        if not path.is_file():
            raise FileNotFoundError(f"Required pipeline file not found: {path}")
        hashes[relative] = sha256_file(path)
    return hashes


def build_pipeline(args: argparse.Namespace) -> list[PipelineStep]:
    """Build the canonical generate-to-export sequence."""
    seed = str(args.seed)
    return [
        PipelineStep(
            1,
            "Generate deterministic benchmark",
            "scripts/generate_synthetic_data.py",
            (
                "--runs-per-scenario", str(args.runs_per_scenario),
                "--oos-runs-per-scenario", str(args.oos_runs_per_scenario),
                "--seed", seed,
                "--start-time", args.start_time,
                "--output", "data/raw/",
            ),
            ("scripts/generate_synthetic_data.py", "scripts/common.py"),
            (
                "data/raw/container_metrics_raw.csv",
                "data/raw/events.csv",
                "data/raw/crash_timestamps.txt",
            ),
        ),
        PipelineStep(
            2,
            "Preprocess raw telemetry",
            "scripts/preprocess.py",
            ("--input", "data/raw/", "--output", "data/processed/"),
            ("scripts/preprocess.py", "data/raw/container_metrics_raw.csv"),
            ("data/processed/metrics_cleaned.csv",),
        ),
        PipelineStep(
            3,
            "Compute v2 features",
            "scripts/feature_engineer.py",
            (
                "--input", "data/processed/metrics_cleaned.csv",
                "--output", "data/processed/metrics_featured.csv",
            ),
            ("scripts/feature_engineer.py", "scripts/common.py", "data/processed/metrics_cleaned.csv"),
            ("data/processed/metrics_featured.csv",),
        ),
        PipelineStep(
            4,
            "Apply scoped labels and censoring",
            "scripts/label_data.py",
            (
                "--input", "data/processed/metrics_featured.csv",
                "--output", "data/labeled/metrics_labeled.csv",
                "--events-file", "data/raw/events.csv",
            ),
            (
                "scripts/label_data.py", "scripts/common.py",
                "data/processed/metrics_featured.csv", "data/raw/events.csv",
            ),
            ("data/labeled/metrics_labeled.csv",),
        ),
        PipelineStep(
            5,
            "Split whole runs",
            "scripts/split_data.py",
            (
                "--input", "data/labeled/metrics_labeled.csv",
                "--output", "data/labeled/split_manifest.json",
                "--seed", seed,
            ),
            ("scripts/split_data.py", "data/labeled/metrics_labeled.csv"),
            ("data/labeled/split_manifest.json",),
        ),
        PipelineStep(
            6,
            "Train, calibrate, and select model",
            "scripts/train_model.py",
            (
                "--input", "data/labeled/metrics_labeled.csv",
                "--manifest", "data/labeled/split_manifest.json",
                "--output-dir", "models/",
                "--search-budget", str(args.search_budget),
                "--cv-folds", str(args.cv_folds),
            ),
            (
                "scripts/train_model.py", "scripts/split_data.py",
                "data/labeled/metrics_labeled.csv", "data/labeled/split_manifest.json",
            ),
            ("models/selected_model.joblib", "models/model_selection.json"),
        ),
        PipelineStep(
            7,
            "Evaluate against release gates",
            "scripts/evaluate.py",
            (
                "--model", "models/selected_model.joblib",
                "--data", "data/labeled/metrics_labeled.csv",
                "--manifest", "data/labeled/split_manifest.json",
                "--events-file", "data/raw/events.csv",
                "--parity-report", "reports/feature_parity.json",
                "--output", "reports/",
            ),
            (
                "scripts/evaluate.py", "scripts/split_data.py", "scripts/evaluation_metrics.py",
                "scripts/feature_parity.py", "data/processed/metrics_featured.csv",
                "models/selected_model.joblib", "data/labeled/metrics_labeled.csv",
                "data/labeled/split_manifest.json", "data/raw/events.csv",
            ),
            (
                "reports/evaluation_metrics.json", "reports/evaluation_report.txt",
                "reports/feature_parity.json",
            ),
            (
                (
                    "scripts/feature_parity.py",
                    (
                        "--input", "data/processed/metrics_featured.csv",
                        "--output", "reports/feature_parity.json",
                    ),
                ),
            ),
        ),
        PipelineStep(
            8,
            "Export validated runtime bundle",
            "scripts/export_bundle.py",
            (
                "--model", "models/selected_model.joblib",
                "--metrics", "reports/evaluation_metrics.json",
                "--output", "../backend/app/ml/models/devops_rf_model.pkl",
            ),
            ("scripts/export_bundle.py", "models/selected_model.joblib", "reports/evaluation_metrics.json"),
            ("../backend/app/ml/models/devops_rf_model.pkl",),
        ),
    ]


def pipeline_config(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "seed": args.seed,
        "runs_per_scenario": args.runs_per_scenario,
        "oos_runs_per_scenario": args.oos_runs_per_scenario,
        "start_time": args.start_time,
        "search_budget": args.search_budget,
        "cv_folds": args.cv_folds,
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"Resume state not found: {path}. Run the full pipeline first.")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read resume state {path}: {exc}") from exc
    if not isinstance(state, dict) or state.get("state_version") != STATE_VERSION:
        raise ValueError("Unsupported or invalid pipeline resume state")
    return state


def validate_resume(
    state: dict[str, Any],
    pipeline: list[PipelineStep],
    config: dict[str, Any],
    from_step: int,
) -> None:
    """Fail closed unless every skipped step is still reproducible."""
    if state.get("config") != config:
        raise ValueError("Pipeline configuration changed; resume requires a full run from step 1")
    if state.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
        raise ValueError("Feature schema version changed; resume requires a full run from step 1")
    records = state.get("steps")
    if not isinstance(records, dict):
        raise ValueError("Pipeline resume state has no step records")

    for step in pipeline:
        if step.number >= from_step:
            break
        record = records.get(str(step.number))
        if not isinstance(record, dict):
            raise ValueError(f"No valid resume record for step {step.number}; run from step 1")
        if record.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
            raise ValueError(f"Step {step.number} used a different feature schema; run from step 1")
        for key, paths in (("input_hashes", step.inputs), ("output_hashes", step.outputs)):
            expected = record.get(key)
            if not isinstance(expected, dict):
                raise ValueError(f"Step {step.number} has invalid {key}")
            current = file_hashes(ML_ROOT, paths)
            if current != expected:
                raise ValueError(
                    f"Step {step.number} {key} no longer match; run from step 1 "
                    "to regenerate downstream artifacts"
                )


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_pipeline(args: argparse.Namespace) -> None:
    pipeline = build_pipeline(args)
    config = pipeline_config(args)
    state_path = ML_ROOT / args.state_file
    from_step = args.from_step
    if not 1 <= from_step <= len(pipeline):
        raise ValueError(f"--from-step must be between 1 and {len(pipeline)}")

    if from_step == 1:
        state: dict[str, Any] = {
            "state_version": STATE_VERSION,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "config": config,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "steps": {},
        }
    else:
        state = load_state(state_path)
        validate_resume(state, pipeline, config, from_step)

    total_start = time.monotonic()
    for step in pipeline:
        if step.number < from_step:
            print(f"[SKIP] Step {step.number}: {step.name} (hashes verified)")
            continue
        print(f"\n=== Step {step.number}: {step.name} ===")
        input_hashes = file_hashes(ML_ROOT, step.inputs)
        started = time.monotonic()
        for script, command_args in step.pre_commands:
            subprocess.run(
                [sys.executable, script, *command_args],
                cwd=ML_ROOT,
                check=True,
            )
        subprocess.run(
            [sys.executable, step.script, *step.args],
            cwd=ML_ROOT,
            check=True,
        )
        output_hashes = file_hashes(ML_ROOT, step.outputs)
        state["steps"][str(step.number)] = {
            "name": step.name,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "input_hashes": input_hashes,
            "output_hashes": output_hashes,
            "duration_seconds": round(time.monotonic() - started, 3),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        save_state(state_path, state)
        print(f"[OK] Step {step.number} completed in {time.monotonic() - started:.1f}s")

    print(f"\nPipeline complete in {time.monotonic() - total_start:.1f}s")
    print(f"Resume state: {state_path}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the eight-step release-gated ML pipeline")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--runs-per-scenario", type=int, default=60)
    parser.add_argument("--oos-runs-per-scenario", type=int, default=12)
    parser.add_argument("--start-time", default="2026-01-01T00:00:00Z")
    parser.add_argument("--search-budget", type=int, default=30)
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--from-step", type=int, default=1)
    parser.add_argument("--state-file", default="reports/pipeline_state.json")
    args = parser.parse_args(argv)
    if args.seed < 0:
        parser.error("--seed must be non-negative")
    if args.runs_per_scenario < 0 or args.oos_runs_per_scenario < 0:
        parser.error("run counts must be non-negative")
    if args.runs_per_scenario == 0 and args.oos_runs_per_scenario == 0:
        parser.error("at least one run count must be greater than zero")
    if args.search_budget < 1 or args.cv_folds < 2:
        parser.error("--search-budget must be positive and --cv-folds must be at least 2")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run_pipeline(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Pipeline failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
