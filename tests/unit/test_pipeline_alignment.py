"""Part 8 alignment tests for orchestration, capture, and notebook generation."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from ml.scripts import capture_telemetry, generate_notebook, run_pipeline
from ml.scripts.common import FEATURE_SCHEMA_VERSION


def _write_dummy_files(root: Path, paths: tuple[str, ...]) -> None:
    for relative in paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative, encoding="utf-8")


def _resume_state(root: Path, pipeline, config) -> dict:
    records = {}
    for step in pipeline:
        _write_dummy_files(root, (*step.inputs, *step.outputs))
        records[str(step.number)] = {
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "input_hashes": run_pipeline.file_hashes(root, step.inputs),
            "output_hashes": run_pipeline.file_hashes(root, step.outputs),
        }
    return {
        "state_version": run_pipeline.STATE_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "config": config,
        "steps": records,
    }


def test_runner_builds_all_eight_ordered_steps():
    pipeline = run_pipeline.build_pipeline(run_pipeline.parse_args([]))
    assert [step.number for step in pipeline] == list(range(1, 9))
    assert pipeline[4].script == "scripts/split_data.py"
    assert pipeline[5].script == "scripts/train_model.py"
    assert pipeline[6].script == "scripts/evaluate.py"
    assert pipeline[7].script == "scripts/export_bundle.py"
    assert "reports/evaluation_metrics.json" in pipeline[6].outputs
    assert "reports/feature_parity.json" in pipeline[6].outputs
    assert pipeline[6].pre_commands[0][0] == "scripts/feature_parity.py"
    assert "../backend/app/ml/models/devops_rf_model.pkl" in pipeline[7].outputs


def test_runner_stops_when_expected_outputs_are_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "ML_ROOT", tmp_path)
    args = run_pipeline.parse_args([])
    step = run_pipeline.build_pipeline(args)[0]
    _write_dummy_files(tmp_path, step.inputs)
    calls = []
    monkeypatch.setattr(run_pipeline.subprocess, "run", lambda cmd, **kwargs: calls.append(cmd))

    with pytest.raises(FileNotFoundError, match="Required pipeline file not found"):
        run_pipeline.run_pipeline(args)
    assert len(calls) == 1
    assert not (tmp_path / args.state_file).exists()


def test_resume_runs_parity_before_evaluation_and_export(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "ML_ROOT", tmp_path)
    args = run_pipeline.parse_args([])
    args.from_step = 7
    pipeline = run_pipeline.build_pipeline(args)
    config = run_pipeline.pipeline_config(args)
    state = _resume_state(tmp_path, pipeline, config)
    run_pipeline.save_state(tmp_path / args.state_file, state)
    calls = []

    def fake_run(command, **kwargs):
        script = Path(command[1]).name
        calls.append(script)
        outputs = {
            "feature_parity.py": pipeline[6].outputs[2:],
            "evaluate.py": pipeline[6].outputs[:2],
            "export_bundle.py": pipeline[7].outputs,
        }
        for relative in outputs[script]:
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(script, encoding="utf-8")

    monkeypatch.setattr(run_pipeline.subprocess, "run", fake_run)
    run_pipeline.run_pipeline(args)

    assert calls == ["feature_parity.py", "evaluate.py", "export_bundle.py"]
    saved = run_pipeline.load_state(tmp_path / args.state_file)
    assert "8" in saved["steps"]


def test_resume_rejects_changed_input_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "ML_ROOT", tmp_path)
    args = run_pipeline.parse_args([])
    pipeline = run_pipeline.build_pipeline(args)
    config = run_pipeline.pipeline_config(args)
    state = _resume_state(tmp_path, pipeline, config)
    run_pipeline.validate_resume(state, pipeline, config, 8)

    changed = tmp_path / pipeline[2].inputs[1]
    changed.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="input_hashes no longer match"):
        run_pipeline.validate_resume(state, pipeline, config, 8)


def test_resume_rejects_changed_output_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "ML_ROOT", tmp_path)
    args = run_pipeline.parse_args([])
    pipeline = run_pipeline.build_pipeline(args)
    config = run_pipeline.pipeline_config(args)
    state = _resume_state(tmp_path, pipeline, config)

    (tmp_path / pipeline[3].outputs[0]).write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="output_hashes no longer match"):
        run_pipeline.validate_resume(state, pipeline, config, 8)


def test_resume_rejects_configuration_or_schema_drift(tmp_path, monkeypatch):
    monkeypatch.setattr(run_pipeline, "ML_ROOT", tmp_path)
    args = run_pipeline.parse_args([])
    pipeline = run_pipeline.build_pipeline(args)
    config = run_pipeline.pipeline_config(args)
    state = _resume_state(tmp_path, pipeline, config)

    changed_config = {**config, "seed": config["seed"] + 1}
    with pytest.raises(ValueError, match="configuration changed"):
        run_pipeline.validate_resume(state, pipeline, changed_config, 2)

    state["steps"]["1"]["feature_schema_version"] = FEATURE_SCHEMA_VERSION + 1
    with pytest.raises(ValueError, match="different feature schema"):
        run_pipeline.validate_resume(state, pipeline, config, 2)


def test_dataset_fingerprint_is_full_sha256_for_export():
    import pandas as pd

    from ml.scripts.split_data import dataset_fingerprint

    digest = dataset_fingerprint(pd.DataFrame({"value": [1, 2]}))
    assert len(digest) == 64
    int(digest, 16)


def test_batch_capture_preserves_each_container_timestamp():
    rows = capture_telemetry.unpack_payload({
        "pipeline_id": "payments",
        "timestamp": "2026-01-01T00:00:00Z",
        "containers": [
            {
                "container_id": "a",
                "container_name": "api",
                "timestamp": "2026-01-01T00:00:01Z",
                "metrics": {"cpu_usage_pct": 10},
            },
            {
                "container_id": "b",
                "container_name": "db",
                "metrics": {"cpu_usage_pct": 20},
            },
        ],
    })
    assert [row["timestamp"] for row in rows] == [
        "2026-01-01T00:00:01Z", "2026-01-01T00:00:00Z",
    ]
    assert [row["pipeline_id"] for row in rows] == ["payments", "payments"]
    assert [row["cpu_usage_pct"] for row in rows] == [10, 20]


def test_capture_acks_only_after_rows_are_written():
    class FakeRedis:
        def __init__(self):
            self.acked = []

        def xack(self, stream, group, message_id):
            self.acked.append((stream, group, message_id))

    handle = io.StringIO()
    writer = capture_telemetry.csv.DictWriter(
        handle, fieldnames=capture_telemetry.CSV_COLUMNS, extrasaction="ignore",
    )
    client = FakeRedis()
    written, errors = capture_telemetry.process_entries(
        client,
        "pulse:telemetry:test",
        [("1-0", {"payload": json.dumps({
            "pipeline_id": "test",
            "timestamp": "2026-01-01T00:00:00Z",
            "container_id": "a",
            "metrics": {"cpu_usage_pct": 15},
        })})],
        writer,
        handle,
    )
    assert (written, errors) == (1, 0)
    assert client.acked == [("pulse:telemetry:test", "pulse-ml-capture", "1-0")]
    assert "2026-01-01T00:00:00Z" in handle.getvalue()


def test_capture_poison_message_is_acked_without_redelivery_loop():
    class FakeRedis:
        def xack(self, stream, group, message_id):
            self.acked = message_id

    client = FakeRedis()
    written, errors = capture_telemetry.process_entries(
        client,
        "pulse:telemetry:test",
        [("2-0", {"payload": "not-json"})],
        capture_telemetry.csv.DictWriter(
            io.StringIO(), fieldnames=capture_telemetry.CSV_COLUMNS,
        ),
        io.StringIO(),
    )
    assert (written, errors) == (0, 1)
    assert client.acked == "2-0"


def test_generated_notebook_delegates_to_shared_pipeline():
    notebook = generate_notebook.build_notebook()
    source = "\n".join(cell.source for cell in notebook.cells)
    assert "compute_all_features" in source
    assert "apply_labels" in source
    assert "assign_splits" in source
    assert "run_selection" in source
    assert "export_bundle" in source
    assert ".rolling(" not in source
    assert "split_idx" not in source
    assert "shutil.copy2" not in source
