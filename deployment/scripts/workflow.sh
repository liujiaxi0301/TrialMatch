#!/usr/bin/env bash
set -euo pipefail
cd /workspace
image=$(cat artifacts/deployment/workflow.image)
docker run --rm \
  -v "${HOST_WORKSPACE:?}:/app" \
  -v "${HOST_CREDENTIAL:?}:/secrets/google-credentials.json:ro" \
  -e GOOGLE_APPLICATION_CREDENTIALS=/secrets/google-credentials.json \
  -e GCP_PROJECT=trialmatch-ac215-yixiao -e GCP_LOCATION=global \
  -w /app --entrypoint python "$image" "$@"
