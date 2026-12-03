#!/usr/bin/env bash
set -euo pipefail
cd /workspace/deployment/infra
pulumi login "$PULUMI_BACKEND_URL"
pulumi stack select dev --create --non-interactive
pulumi "${1:-preview}" --stack dev --non-interactive "${@:2}"
