#!/usr/bin/env bash
set -euo pipefail
cd /workspace
if [[ "${1:-}" == retrain ]]; then
  exec bash deployment/scripts/ml.sh
fi
bash deployment/scripts/build-images.sh
active=gs://trialmatch-ac215-yixiao-ms3/ms5/active-release.json
if [[ "${1:-}" == bootstrap ]]; then
  # An explicit initial deployment; never silently substitute this for a missing active pointer.
  bash deployment/scripts/deploy.sh deployment/release.json
  gcloud storage cp deployment/release.json "$active"
  exit 0
fi
if gcloud storage objects describe "$active" --format='value(name)' >/dev/null; then
  gcloud storage cp "$active" artifacts/deployment/active-release.json
else
  # First deployment only; later authentication/read failures must not silently roll back models.
  echo 'Active release is unavailable. For first deployment run release.sh bootstrap explicitly.' >&2
  exit 1
fi
bash deployment/scripts/deploy.sh artifacts/deployment/active-release.json
