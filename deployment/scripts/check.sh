#!/usr/bin/env bash
set -euo pipefail
cd /workspace
ruff check --config ruff.toml deployment
ruff format --check --config ruff.toml deployment
bash -n deployment/docker-shell.sh deployment/scripts/*.sh
shellcheck deployment/docker-shell.sh deployment/scripts/*.sh
python -m pytest -q deployment/tests
kubectl kustomize deployment/k8s/gke > /tmp/trialmatch-k8s.yaml
