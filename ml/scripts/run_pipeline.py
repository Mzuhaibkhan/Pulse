"""
Pulse ML Pipeline Runner — Executes the entire training pipeline in sequence.

This script runs all 6 pipeline steps in order, with progress reporting,
timing, and error handling. Each step validates its inputs and outputs.

Usage:
    # Full pipeline with synthetic data:
    python scripts/run_pipeline.py --synthetic --samples 5000

    # Full pipeline with live data capture:
    python scripts/run_pipeline.py --capture --duration 1800

    # Resume from a specific step:
    python scripts/run_pipeline.py --from-step 4

    # Training with hyperparameter tuning:
    python scripts/run_pipeline.py --synthetic --samples 5000 --tune

Steps:
    1. generate_synthetic_data / capture_telemetry  (data collection)
    2. preprocess                                    (cleaning)
    3. feature_engineer                              (feature computation)
    4. label_data                                    (predictive labeling)
    5. train_model                                   (training + export)
    6. evaluate                                      (charts + report)
"""

import subprocess
import sys
import time
import argparse
from pathlib import Path
from datetime import datetime


class PipelineStep:
    """Represents a single step in the ML pipeline."""

    def __init__(
        self,
        number: int,
        name: str,
        script: str,
        args: list = None,
        input_files: list = None,
        output_files: list = None,
    ):
        self.number = number
        self.name = name
        self.script = script
        self.args = args or []
        self.input_files = input_files or []
        self.output_files = output_files or []

    def validate_inputs(self) -> bool:
        """Check that all required input files exist before running."""
        for f in self.input_files:
            if not Path(f).exists():
                print(f"  [ERROR] Required input missing: {f}")
                return False
        return True

    def validate_outputs(self) -> bool:
        """Check that all expected output files were created after running."""
        for f in self.output_files:
            if not Path(f).exists():
                print(f"  [ERROR] Expected output missing: {f}")
                return False
        return True

    def run(self) -> bool:
        """Execute this pipeline step as a subprocess.

        Running each step as a separate Python process:
          - Prevents memory leaks between steps
          - Ensures clean state for each script
          - Allows each script to be run independently

        Returns:
            True if the step completed successfully, False otherwise.
        """
        print(f"\n{'='*60}")
        print(f"  STEP {self.number}: {self.name}")
        print(f"  Script: {self.script}")
        print(f"  Args: {' '.join(self.args) if self.args else '(none)'}")
        print(f"{'='*60}")

        # Validate inputs before running
        if self.input_files and not self.validate_inputs():
            return False

        # Execute in the ml/ root directory (parent of scripts/)
        start = time.time()
        cmd = [sys.executable, self.script] + self.args
        try:
            subprocess.run(
                cmd,
                check=True,
                cwd=str(Path(__file__).parent.parent),
            )
            elapsed = time.time() - start
            print(f"\n  ✅ Step {self.number} completed in {elapsed:.1f}s")

            # Validate outputs were created
            if self.output_files and not self.validate_outputs():
                print(f"  [WARN] Some expected outputs are missing")

            return True

        except subprocess.CalledProcessError as e:
            elapsed = time.time() - start
            print(f"\n  ❌ Step {self.number} FAILED after {elapsed:.1f}s")
            print(f"     Exit code: {e.returncode}")
            return False


def build_pipeline(args) -> list:
    """Build the ordered list of pipeline steps from CLI arguments.

    Args:
        args: Parsed argparse namespace.

    Returns:
        List of PipelineStep objects. None entries are skipped steps.
    """
    steps = []

    # ── Step 1: Data Collection ──────────────────────────────────
    if args.synthetic:
        steps.append(PipelineStep(
            number=1,
            name="Generate Synthetic Data",
            script="scripts/generate_synthetic_data.py",
            args=["--samples", str(args.samples), "--output", "data/raw/"],
            input_files=[],
            output_files=[
                "data/raw/container_metrics_raw.csv",
                "data/raw/crash_timestamps.txt",
            ],
        ))
    elif args.capture:
        steps.append(PipelineStep(
            number=1,
            name="Capture Live Telemetry",
            script="scripts/capture_telemetry.py",
            args=["--duration", str(args.duration), "--output", "data/raw/"],
            input_files=[],
            output_files=[],  # Dynamic filename — validated inside script
        ))
    else:
        # Skip step 1 — assume data/raw/ already contains CSVs
        steps.append(None)

    # ── Step 2: Preprocessing ────────────────────────────────────
    steps.append(PipelineStep(
        number=2,
        name="Preprocess Raw Data",
        script="scripts/preprocess.py",
        args=["--input", "data/raw/", "--output", "data/processed/"],
        input_files=[],  # Glob-based — validated inside script
        output_files=["data/processed/metrics_cleaned.csv"],
    ))

    # ── Step 3: Feature Engineering ──────────────────────────────
    steps.append(PipelineStep(
        number=3,
        name="Feature Engineering",
        script="scripts/feature_engineer.py",
        args=[
            "--input",  "data/processed/metrics_cleaned.csv",
            "--output", "data/processed/metrics_featured.csv",
        ],
        input_files=["data/processed/metrics_cleaned.csv"],
        output_files=["data/processed/metrics_featured.csv"],
    ))

    # ── Step 4: Predictive Labeling ──────────────────────────────
    steps.append(PipelineStep(
        number=4,
        name="Predictive Labeling",
        script="scripts/label_data.py",
        args=[
            "--input",      "data/processed/metrics_featured.csv",
            "--output",     "data/labeled/metrics_labeled.csv",
            "--crash-file", "data/raw/crash_timestamps.txt",
        ],
        input_files=["data/processed/metrics_featured.csv"],
        output_files=["data/labeled/metrics_labeled.csv"],
    ))

    # ── Step 5: Model Training ───────────────────────────────────
    train_args = [
        "--input",  "data/labeled/metrics_labeled.csv",
        "--output", "models/devops_rf_model.pkl",
    ]
    if args.tune:
        train_args.append("--tune")

    steps.append(PipelineStep(
        number=5,
        name="Train Model" + (" (with tuning)" if args.tune else ""),
        script="scripts/train_model.py",
        args=train_args,
        input_files=["data/labeled/metrics_labeled.csv"],
        output_files=[
            "models/devops_rf_model.pkl",
            "models/training_metadata.json",
        ],
    ))

    # ── Step 6: Evaluation ───────────────────────────────────────
    steps.append(PipelineStep(
        number=6,
        name="Model Evaluation",
        script="scripts/evaluate.py",
        args=[
            "--model",  "models/devops_rf_model.pkl",
            "--data",   "data/labeled/metrics_labeled.csv",
            "--output", "reports/",
        ],
        input_files=[
            "models/devops_rf_model.pkl",
            "data/labeled/metrics_labeled.csv",
        ],
        output_files=[
            "reports/confusion_matrix.png",
            "reports/feature_importance.png",
            "reports/evaluation_report.txt",
        ],
    ))

    return steps


def main():
    parser = argparse.ArgumentParser(
        description="Pulse ML Pipeline Runner — executes all 6 training steps"
    )
    data_group = parser.add_mutually_exclusive_group()
    data_group.add_argument(
        "--synthetic", action="store_true",
        help="Generate synthetic training data (no infrastructure needed)",
    )
    data_group.add_argument(
        "--capture", action="store_true",
        help="Capture live telemetry from Redis",
    )
    parser.add_argument(
        "--samples", type=int, default=5000,
        help="Number of synthetic samples to generate (default: 5000)",
    )
    parser.add_argument(
        "--duration", type=int, default=1800,
        help="Telemetry capture duration in seconds (default: 1800)",
    )
    parser.add_argument(
        "--tune", action="store_true",
        help="Run GridSearchCV hyperparameter tuning (slower but better model)",
    )
    parser.add_argument(
        "--from-step", type=int, default=1, dest="from_step",
        help="Resume from pipeline step N (1-6)",
    )
    args = parser.parse_args()

    print(f"╔══════════════════════════════════════════════════════════╗")
    print(f"║  Pulse ML Pipeline Runner                                ║")
    print(f"║  Started: {datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')}                        ║")
    print(f"╚══════════════════════════════════════════════════════════╝")

    if args.from_step > 1:
        print(f"\n  Resuming from step {args.from_step}")

    pipeline = build_pipeline(args)
    total_start = time.time()
    results = {}

    for step in pipeline:
        if step is None:
            continue
        if step.number < args.from_step:
            print(f"\n  [SKIP] Step {step.number}: {step.name}")
            continue

        success = step.run()
        results[step.number] = success

        if not success:
            print(f"\n  ❌ Pipeline FAILED at step {step.number}.")
            print(f"     Fix the error above and re-run with:")
            print(f"     python scripts/run_pipeline.py --from-step {step.number}")
            sys.exit(1)

    total_elapsed = time.time() - total_start

    print(f"\n{'='*60}")
    print(f"  PIPELINE COMPLETE")
    print(f"  Total time: {total_elapsed:.1f}s ({total_elapsed/60:.1f} min)")
    print(f"  Steps completed: {len(results)}")
    print(f"{'='*60}")
    for num, success in sorted(results.items()):
        status = "✅" if success else "❌"
        print(f"  {status} Step {num}")


if __name__ == "__main__":
    main()
