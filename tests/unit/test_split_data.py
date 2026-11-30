"""Unit tests for the leakage-safe run splitter (``ml/scripts/split_data.py``).

Covers the guarantees plan section 5 relies on:

* whole runs (never rows) land in a single split;
* the split is deterministic for a fixed seed;
* shifted OOS runs are reserved separately;
* coverage validation catches a split missing a required class;
* the dataset fingerprint is order-independent but content-sensitive;
* a persisted manifest round-trips and its hash is verifiable.
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd
import pytest

# Make the offline ml/scripts modules importable.
_ML_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "ml", "scripts")
if _ML_SCRIPTS not in sys.path:
    sys.path.insert(0, os.path.abspath(_ML_SCRIPTS))

pytest.importorskip("pandas")

import split_data as sd  # noqa: E402


FAMILIES = ("cpu_spike", "mem_leak")


def _make_df(runs_per_family: int = 6, rows_per_run: int = 9) -> pd.DataFrame:
    """Balanced synthetic labeled frame: every run spans all three classes."""
    rng = np.random.default_rng(0)
    records = []
    for family in FAMILIES:
        for idx in range(runs_per_family):
            run_id = f"standard-{family}-{idx:04d}"
            for r in range(rows_per_run):
                records.append(
                    {
                        sd.RUN_COLUMN: run_id,
                        sd.SCENARIO_COLUMN: family,
                        "timestamp": pd.Timestamp("2026-01-01", tz="UTC")
                        + pd.Timedelta(seconds=r),
                        sd.TARGET_COLUMN: r % len(sd.REQUIRED_CLASSES),
                        "cpu_1m_avg": float(rng.normal()),
                    }
                )
    return pd.DataFrame(records)


def test_fingerprint_is_order_independent():
    df = _make_df()
    shuffled = df.sample(frac=1.0, random_state=7).reset_index(drop=True)
    assert sd.dataset_fingerprint(df) == sd.dataset_fingerprint(shuffled)


def test_fingerprint_is_content_sensitive():
    df = _make_df()
    mutated = df.copy()
    mutated.loc[0, "cpu_1m_avg"] += 1.0
    assert sd.dataset_fingerprint(df) != sd.dataset_fingerprint(mutated)


def test_assign_splits_isolates_and_covers_every_run():
    df = _make_df()
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    all_runs = {str(r) for r in df[sd.RUN_COLUMN].unique()}

    # Every run is assigned exactly once; no run is unaccounted for.
    assert set(assignments) == all_runs
    assert all(s in (*sd.MODEL_SPLITS, sd.OOS) for s in assignments.values())

    # A single split can never share runs with another (isolation).
    buckets = {split: set() for split in (*sd.MODEL_SPLITS, sd.OOS)}
    for run_id, split in assignments.items():
        assert run_id not in buckets[split]
        buckets[split].add(run_id)


def test_assign_splits_is_deterministic():
    df = _make_df()
    a = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    b = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    assert a == b


def test_oos_runs_are_reserved():
    df = _make_df()
    oos_rows = []
    for r in range(3):
        oos_rows.append(
            {
                sd.RUN_COLUMN: "oos-shifted-0001",
                sd.SCENARIO_COLUMN: "cpu_spike",
                "timestamp": pd.Timestamp("2026-02-01", tz="UTC")
                + pd.Timedelta(seconds=r),
                sd.TARGET_COLUMN: r % len(sd.REQUIRED_CLASSES),
                "cpu_1m_avg": 0.0,
            }
        )
    df = pd.concat([df, pd.DataFrame(oos_rows)], ignore_index=True)

    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    assert assignments["oos-shifted-0001"] == sd.OOS


def test_split_row_index_partitions_all_rows():
    df = _make_df()
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    indices = sd.split_row_index(df, assignments)

    standard = np.concatenate([indices[s] for s in sd.MODEL_SPLITS])
    all_idx = np.concatenate([standard, indices[sd.OOS]])
    # No row is dropped and no row appears twice.
    assert len(set(all_idx.tolist())) == len(df)
    assert set(all_idx.tolist()) == set(range(len(df)))


def test_validate_coverage_passes_for_balanced_split():
    df = _make_df()
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    coverage = sd.validate_coverage(df, assignments)
    for split in sd.MODEL_SPLITS:
        assert sorted(coverage[split]["classes"]) == list(sd.REQUIRED_CLASSES)
        assert set(coverage[split]["families"]) == set(FAMILIES)


def test_validate_coverage_raises_on_missing_class():
    df = _make_df()
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    # Force every VALIDATION run to class 0 so that split loses classes 1 and 2.
    val_runs = [run for run, split in assignments.items() if split == sd.VALIDATION]
    assert val_runs
    df.loc[df[sd.RUN_COLUMN].isin(val_runs), sd.TARGET_COLUMN] = 0

    with pytest.raises(ValueError, match="coverage failed"):
        sd.validate_coverage(df, assignments)


def test_manifest_roundtrip_and_hash_verification(tmp_path):
    df = _make_df()
    assignments = sd.assign_splits(df, seed=sd.DEFAULT_SEED)
    manifest = sd.build_manifest(
        df, assignments, seed=sd.DEFAULT_SEED, fractions=sd.SPLIT_FRACTIONS
    )
    path = tmp_path / "split_manifest.json"
    sd.write_manifest(manifest, path)

    loaded = sd.load_manifest(path)
    assert loaded["dataset_hash"] == manifest["dataset_hash"]
    # Same data verifies cleanly.
    sd.verify_manifest_hash(loaded, df)
    # Mutated data is rejected.
    mutated = df.copy()
    mutated.loc[0, "cpu_1m_avg"] += 5.0
    with pytest.raises(ValueError, match="hash mismatch"):
        sd.verify_manifest_hash(loaded, mutated)
