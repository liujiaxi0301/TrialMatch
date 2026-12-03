#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p artifacts/deployment secrets
export SOURCE_COMMIT="${SOURCE_COMMIT:-$(git rev-parse HEAD)}"
image=trialmatch-deployment:local
docker build -t "$image" deployment
credential="${GOOGLE_APPLICATION_CREDENTIALS:-$PWD/secrets/google-credentials.json}"
mounts=(-v "$PWD:/workspace" -v /var/run/docker.sock:/var/run/docker.sock
  -v trialmatch-deployment-tools:/root/.pulumi)
if [[ -f "$credential" ]]; then
  mounts+=(-v "$credential:/secrets/google-credentials.json:ro")
fi
docker run --rm -i \
  "${mounts[@]}" \
  -e "PULUMI_BACKEND_URL=${PULUMI_BACKEND_URL:-gs://trialmatch-ac215-yixiao-ms3/ms5/pulumi}" \
  -e "CLOUDSDK_CORE_PROJECT=trialmatch-ac215-yixiao" \
  -e SOURCE_COMMIT \
  -e "HOST_WORKSPACE=$PWD" -e "HOST_CREDENTIAL=$credential" \
  -w /workspace "$image" "$@"
