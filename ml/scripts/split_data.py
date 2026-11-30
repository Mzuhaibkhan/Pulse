"""Pulse ML Pipeline — Leakage-Safe Run Splitting (Step 5a).

Splits the labeled dataset by WHOLE runs so no run's rows ever appear in more
than one of train / validation / test. Out-of-sample (OOS) runs are reserved
separately and are never consumed during tuning or calibration.

A ``split_manifest.json`` records a stable dataset fingerprint plus the
``run_id -> split`` assignments so downstream training and evaluation reuse the
exact same partition instead of reconstructing an 80/20 row split (which leaked
rolling-window context across the boundary).

Rules implemented here (plan section 5):
  * Split whole runs 60/20/20; never split rows from one run.
  * Deterministic for a fixed seed and identical input.
  * Verify every split contains all required classes and scenario families.
  * OOS runs are tagged ``oos`` and excluded from tuning/calibration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from .common import CLASS_LABELS  # noqa: F401
else:  # Support direct execution from ml/scripts/.
    from common import CLASS_LABELS  # noqa: E402

RUN_COLUMN = "run_id"
SCENARIO_COLUMN = "scenario_id"
TARGET_COLUMN = "system_state"
OOS_PREFIX = "oos"

TRAIN, VALIDATION, TEST, OOS = "train", "validation", "test", "oos"
MODEL_SPLITS = (TRAIN, VALIDATION, TEST)
REQUIRED_CLASSES = tuple(CLASS_LABELS.keys())  # (0, 1, 2)

SPLIT_FRACTIONS = (0.6, 0.2, 0.2)
DEFAULT_SEED = 42


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Split labeled runs leakage-safely")
    parser.add_argument(
        "--input", type=str,
        default="data/labeled/metrics_labeled.csv",
        help="Path to labeled CSV (default: data/labeled/metrics_labeled.csv)",
    )
    parser.add_argument(
        "--output", type=str,
        default="data/labeled/split_manifest.json",
        help="Path for split_manifest.json (default: data/labeled/split_manifest.json)",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    return parser.parse_args()


def is_oos_run(run_id: str) -> bool:
    """OOS runs are generated with an ``oos-`` id prefix."""
    return str(run_id).startswith(f"{OOS_PREFIX}")


def dataset_fingerprint(df: pd.DataFrame) -> str:
    """Stable content hash, independent of row order and float repr noise.

    Numeric columns are rounded to 6 decimals, object columns stringified, the
    frame is sorted on every column, then a pandas object hash stream is fed to
    SHA-256. Equal datasets always produce equal digests.
    """
    if df.empty:
        return hashlib.sha256(b"").hexdigest()[:32]

    work = df.copy()
    for column in work.columns:
        if pd.api.types.is_numeric_dtype(work[column]):
            work[column] = pd.to_numeric(work[column], errors="coerce").round(6)
        else:
            work[column] = work[column].astype(str)
    work = work.sort_values(list(work.columns), kind="mergesort").reset_index(drop=True)
    digest_stream = pd.util.hash_pandas_object(work, index=False).values.tobytes()
    return hashlib.sha256(digest_stream).hexdigest()[:32]


def _family_of(row_scenario: object, run_id: str) -> str:
    """Scenario family key, preferring the explicit column over the run id."""
    if row_scenario is not None and not pd.isna(row_scenario):
        return str(row_scenario)
    # Fall back to the run id, stripping a leading variant token and the
    # trailing "-NNNN" run index.
    parts = str(run_id).split("-")
    if parts and parts[0] in {"standard", OOS_PREFIX}:
        parts = parts[1:]
    if parts and re_index(parts[-1]):
        parts = parts[:-1]
    return "-".join(parts) or str(run_id)


def re_index(token: str) -> bool:
    return token.isdigit()


def _runs_by_family(df: pd.DataFrame) -> dict[str, list[str]]:
    families: dict[str, set[str]] = defaultdict(set)
    scenario_by_run = (
        df.groupby(RUN_COLUMN)[SCENARIO_COLUMN].first().to_dict()
        if SCENARIO_COLUMN in df.columns
        else {}
    )
    for run_id in df[RUN_COLUMN].unique():
        family = _family_of(scenario_by_run.get(run_id), str(run_id))
        families[family].add(str(run_id))
    return {family: sorted(runs) for family, runs in sorted(families.items())}


def assign_splits(
    df: pd.DataFrame,
    *,
    seed: int = DEFAULT_SEED,
    fractions: tuple[float, float, float] = SPLIT_FRACTIONS,
) -> dict[str, str]:
    """Assign every run to train/validation/test, reserving OOS runs.

    Allocation is per scenario family: within each family the runs are shuffled
    deterministically and cut at the cumulative fraction boundaries. Splitting
    inside each family guarantees every split receives a proportional share of
    every family, which is what keeps class and family coverage intact.
    """
    if RUN_COLUMN not in df.columns:
        raise ValueError(f"Splitting requires a '{RUN_COLUMN}' column")
    if TARGET_COLUMN not in df.columns:
        raise ValueError(f"Splitting requires a '{TARGET_COLUMN}' column")

    assignments: dict[str, str] = {}
    rng = np.random.default_rng(seed)

    for family, runs in _runs_by_family(df).items():
        runs = list(runs)
        rng.shuffle(runs)
        n = len(runs)
        train_end = int(np.floor(n * fractions[0]))
        val_end = int(np.floor(n * (fractions[0] + fractions[1])))
        for index, run_id in enumerate(runs):
            if index < train_end:
                assignments[run_id] = TRAIN
            elif index < val_end:
                assignments[run_id] = VALIDATION
            else:
                assignments[run_id] = TEST

    # Reserve shifted OOS runs — never tuned or calibrated on.
    for run_id in df[RUN_COLUMN].unique():
        if is_oos_run(run_id):
            assignments[str(run_id)] = OOS

    return assignments


def split_row_index(
    df: pd.DataFrame, assignments: dict[str, str]
) -> dict[str, np.ndarray]:
    """Return positional row indices per split from a run -> split mapping."""
    run_values = df[RUN_COLUMN].astype(str).to_numpy()
    out: dict[str, np.ndarray] = {}
    for split in (*MODEL_SPLITS, OOS):
        member_runs = {r for r, s in assignments.items() if s == split}
        out[split] = np.where(np.isin(run_values, list(member_runs)))[0]
    return out


def validate_coverage(
    df: pd.DataFrame,
    assignments: dict[str, str],
    *,
    required_classes: tuple[int, ...] = REQUIRED_CLASSES,
) -> dict[str, dict[str, object]]:
    """Assert each model split carries all classes and all scenario families.

    Returns a per-split coverage summary and raises ``ValueError`` describing
    any split that is missing a required class or a scenario family present in
    the standard (non-OOS) dataset.
    """
    indices = split_row_index(df, assignments)
    scenarios = (
        df[SCENARIO_COLUMN].astype(str).to_numpy()
        if SCENARIO_COLUMN in df.columns
        else np.array(["<unknown>"] * len(df))
    )
    labels = df[TARGET_COLUMN].to_numpy()

    standard_runs = {r for r, s in assignments.items() if s in MODEL_SPLITS}
    standard_mask = np.isin(df[RUN_COLUMN].astype(str).to_numpy(), list(standard_runs))
    all_families = sorted(set(scenarios[standard_mask]))

    coverage: dict[str, dict[str, object]] = {}
    problems: list[str] = []
    for split in MODEL_SPLITS:
        rows = indices[split]
        if rows.size == 0:
            problems.append(f"{split}: empty split")
            coverage[split] = {"classes": [], "families": [], "runs": 0, "rows": 0}
            continue
        present_classes = sorted(int(c) for c in set(labels[rows]))
        present_families = sorted(set(scenarios[rows]))
        coverage[split] = {
            "classes": present_classes,
            "families": present_families,
            "runs": int(len({str(df[RUN_COLUMN].iloc[i]) for i in rows})),
            "rows": int(rows.size),
        }
        missing_classes = sorted(set(required_classes) - set(present_classes))
        missing_families = sorted(set(all_families) - set(present_families))
        if missing_classes:
            problems.append(f"{split}: missing classes {missing_classes}")
        if missing_families:
            problems.append(f"{split}: missing scenario families {missing_families}")

    if problems:
        raise ValueError("Split coverage failed -> " + "; ".join(problems))
    return coverage


def build_manifest(
    df: pd.DataFrame,
    assignments: dict[str, str],
    *,
    seed: int,
    fractions: tuple[float, float, float],
) -> dict[str, object]:
    """Assemble the serialisable split manifest with hash and coverage."""
    coverage = validate_coverage(df, assignments)
    run_values = df[RUN_COLUMN].astype(str).to_numpy()
    counts = {
        split: int(sum(1 for s in assignments.values() if s == split))
        for split in (*MODEL_SPLITS, OOS)
    }
    row_counts = {}
    for split in (*MODEL_SPLITS, OOS):
        member_runs = {r for r, s in assignments.items() if s == split}
        row_counts[split] = int(np.isin(run_values, list(member_runs)).sum())

    return {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_hash": dataset_fingerprint(df),
        "group_column": RUN_COLUMN,
        "seed": seed,
        "split_fractions": {
            TRAIN: fractions[0], VALIDATION: fractions[1], TEST: fractions[2]
        },
        "assignments": assignments,
        "counts": {"runs": counts, "rows": row_counts},
        "coverage": coverage,
    }


def write_manifest(manifest: dict[str, object], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)


def load_manifest(path: Path) -> dict[str, object]:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def verify_manifest_hash(manifest: dict[str, object], df: pd.DataFrame) -> None:
    """Raise if the dataset no longer matches the persisted split."""
    stored = manifest.get("dataset_hash")
    current = dataset_fingerprint(df)
    if stored != current:
        raise ValueError(
            f"Dataset hash mismatch: manifest={stored} current={current}. "
            "Re-run split_data.py before training/evaluation."
        )


def stratified_group_kfold(n_splits: int = 5):
    """Return a sklearn StratifiedGroupKFold for run-grouped CV."""
    from sklearn.model_selection import StratifiedGroupKFold

    return StratifiedGroupKFold(n_splits=n_splits)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    input_path = Path(args.input)
    output_path = Path(args.output)

    print("Pulse ML - Leakage-Safe Run Splitting")
    print(f"  Input:  {input_path}")
    print(f"  Output: {output_path}\n")

    if not input_path.exists():
        raise FileNotFoundError(f"Labeled CSV not found: {input_path}. Run label_data.py first.")

    df = pd.read_csv(input_path)
    if RUN_COLUMN not in df.columns:
        raise ValueError(f"Missing '{RUN_COLUMN}' column — cannot split leakage-safely.")

    assignments = assign_splits(df, seed=args.seed)
    manifest = build_manifest(df, assignments, seed=args.seed, fractions=SPLIT_FRACTIONS)
    write_manifest(manifest, output_path)

    counts = manifest["counts"]["runs"]  # type: ignore[index]
    rows = manifest["counts"]["rows"]  # type: ignore[index]
    print(f"  Dataset hash: {manifest['dataset_hash']}")
    print(f"  Runs  -> train={counts[TRAIN]} val={counts[VALIDATION]} "
          f"test={counts[TEST]} oos={counts[OOS]}")
    print(f"  Rows  -> train={rows[TRAIN]:,} val={rows[VALIDATION]:,} "
          f"test={rows[TEST]:,} oos={rows[OOS]:,}")
    print(f"\n  Saved split manifest -> {output_path}")


if __name__ == "__main__":
    main()
