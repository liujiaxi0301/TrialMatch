"""The approved-model stage must depend on this run's checked data and training."""

import os
import subprocess
import sys
from pathlib import Path

import yaml


def test_gate_depends_on_training_and_validated_data(tmp_path):
    # This test is invoked in the workflow environment, which includes KFP.
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "cloud.pipeline",
            "--project",
            "test-project",
            "--bucket",
            "test-bucket",
            "--release",
            "gs://test-bucket/release.json",
            "--image",
            "example/workflow@sha256:" + "a" * 64,
            "--trainer-image",
            "example/trainer@sha256:" + "b" * 64,
            "--model-gate",
            "--compile-only",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(root)},
        check=True,
    )
    pipeline = yaml.safe_load((tmp_path / "artifacts/cloud/pipeline.yaml").read_text())
    task = pipeline["root"]["dag"]["tasks"]["validate-model"]
    assert set(task["dependentTasks"]) == {"train-encoder", "validate-data"}
