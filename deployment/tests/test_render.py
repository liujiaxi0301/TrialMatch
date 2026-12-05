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
    api_config = next(item for item in config["configMapGenerator"] if item["name"] == "api-config")
    assert "REDIS_URL=redis://rag-redis:6379/0" in api_config["literals"]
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


def test_queue_is_stable_for_the_same_release_and_changes_with_model_or_data(tmp_path):
    release = json.loads((ROOT / "deployment/release.json").read_text())

    def queue_name(value):
        render(value, {}, tmp_path)
        config = yaml.safe_load((tmp_path / "kustomization.yaml").read_text())
        literals = next(
            item["literals"]
            for item in config["configMapGenerator"]
            if item["name"] == "api-config"
        )
        return next(item for item in literals if item.startswith("TRIALMATCH_QUEUE_NAME="))

    initial = queue_name(release)
    assert queue_name(dict(reversed(list(release.items())))) == initial
    assert queue_name({**release, "release_uri": "gs://new-data/release.json"}) != initial
    encoder = {**release["encoder"], "checkpoint_sha256": "b" * 64}
    assert queue_name({**release, "encoder": encoder}) != initial


def test_worker_shares_release_and_redis_remains_private_and_persistent():
    base = ROOT / "deployment/k8s/base"
    api = list(yaml.safe_load_all((base / "api.yaml").read_text()))[1]
    worker = yaml.safe_load((base / "worker.yaml").read_text())
    api_container = api["spec"]["template"]["spec"]["containers"][0]
    worker_container = worker["spec"]["template"]["spec"]["containers"][0]
    assert worker_container["image"] == api_container["image"]
    assert worker_container["envFrom"] == api_container["envFrom"]
    assert worker_container["env"] == api_container["env"]
    assert worker["spec"]["replicas"] == 1
    assert worker["spec"]["strategy"]["type"] == "Recreate"
    service, redis = yaml.safe_load_all((base / "redis.yaml").read_text())
    assert service["spec"].get("type", "ClusterIP") == "ClusterIP"
    assert redis["spec"]["volumeClaimTemplates"][0]["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert redis["spec"]["template"]["spec"]["containers"][0]["command"][1:3] == [
        "--appendonly",
        "yes",
    ]
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert "ports" not in compose["rag-redis"]
    assert compose["rag-redis"]["volumes"] == ["rag-redis-data:/data"]
    assert compose["rag-worker"]["image"] == compose["rag-api"]["image"]
    assert compose["rag-worker"]["environment"] == compose["rag-api"]["environment"]
