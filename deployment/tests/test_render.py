"""Deployment contracts: immutable images, versioned model config, persistent vectors."""

import json
from pathlib import Path

import pytest
import yaml

from deployment.render import render

ROOT = Path(__file__).resolve().parents[2]


def test_immutable_model_and_images(tmp_path):
    release = json.loads((ROOT / "deployment/release.json").read_text())
    images = {name: f"registry/{name}@sha256:" + "a" * 64 for name in ("api", "frontend", "chroma")}
    render(release, images, tmp_path)
    config = yaml.safe_load((tmp_path / "kustomization.yaml").read_text())
    assert config.get("generatorOptions", {}).get("disableNameSuffixHash") is not True
    assert len(config["images"]) == 3
    assert json.loads((tmp_path / "encoder.json").read_text()) == release["encoder"]
    with pytest.raises(ValueError, match="immutable"):
        render(release, {"api": "registry/api:latest"}, tmp_path)


def test_only_frontend_has_external_route():
    objects = list(yaml.safe_load_all((ROOT / "deployment/k8s/gke/gateway.yaml").read_text()))
    route = next(item for item in objects if item["kind"] == "HTTPRoute")
    assert route["spec"]["rules"][0]["backendRefs"] == [{"name": "frontend", "port": 8080}]
    chroma = list(yaml.safe_load_all((ROOT / "deployment/k8s/base/chroma.yaml").read_text()))[-1]
    assert chroma["kind"] == "StatefulSet"
    assert chroma["spec"]["replicas"] == 1
    assert chroma["spec"]["volumeClaimTemplates"][0]["spec"]["accessModes"] == ["ReadWriteOnce"]
