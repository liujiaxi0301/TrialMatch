#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG=/workspace/artifacts/deployment/kubeconfig
if [[ -f /secrets/google-credentials.json ]]; then
  export GOOGLE_APPLICATION_CREDENTIALS=/secrets/google-credentials.json
  export CLOUDSDK_AUTH_CREDENTIAL_FILE_OVERRIDE="$GOOGLE_APPLICATION_CREDENTIALS"
fi
exec "$@"
