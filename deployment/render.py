"""Render an immutable app/model release with Kustomize's hashed ConfigMaps."""

import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml


def render(release, images, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "encoder.json").write_text(json.dumps(release["encoder"], indent=2) + "\n")
    for image in images.values():
        if not re.fullmatch(r"[a-z0-9./_-]+@sha256:[a-f0-9]{64}", image):
            raise ValueError("Deploy only immutable image digests")
    config = {
        "TRIALMATCH_MODE": "live",
        "TRIALMATCH_SCREENING_POLICY": "refined",
        "TRIALMATCH_SERVE_UI": "false",
        "GCP_PROJECT": "trialmatch-ac215-yixiao",
        "GCP_LOCATION": "global",
        "RELEASE_URI": release["release_uri"],
        "CHROMADB_HOST": "rag-chromadb",
        "CHROMADB_PORT": "8000",
        "REDIS_URL": "redis://rag-redis:6379/0",
        "TRIALMATCH_QUEUE_NAME": "screening-"
        + hashlib.sha256(json.dumps(release, sort_keys=True).encode()).hexdigest()[:12],
        "TRIALMATCH_ARTIFACTS": "/app/artifacts",
        "INDEX_SNAPSHOT_PREFIX": "gs://trialmatch-ac215-yixiao-ms3/ms5/indexes",
    }
    document = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "namespace": "trialmatch",
        "resources": ["../../../deployment/k8s/gke"],
        "configMapGenerator": [
            {"name": "encoder-config", "files": ["encoder.json"]},
            {"name": "api-config", "literals": [f"{k}={v}" for k, v in config.items()]},
        ],
        "images": [
            {
                "name": f"trialmatch-{name}",
                "newName": image.split("@")[0],
                "digest": image.split("@")[1],
            }
            for name, image in images.items()
        ],
    }
    (output / "kustomization.yaml").write_text(yaml.safe_dump(document, sort_keys=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, default=Path("deployment/release.json"))
    args = parser.parse_args()
    render(
        json.loads(args.release.read_text()),
        {
            name: Path(f"artifacts/deployment/{name}.image").read_text().strip()
            for name in ("api", "frontend", "chroma")
        },
        Path("artifacts/deployment/rendered"),
    )
