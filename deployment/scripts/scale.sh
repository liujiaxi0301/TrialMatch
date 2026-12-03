#!/usr/bin/env bash
set -euo pipefail
cd /workspace
mkdir -p artifacts/deployment
gcloud container clusters get-credentials trialmatch-ms5 --zone us-east1-b --project trialmatch-ac215-yixiao
for replicas in 1 2 1; do
  printf '\n%s: replicas=%s\n' "$(date -u +%FT%TZ)" "$replicas"
  kubectl -n trialmatch scale deployment/rag-api --replicas="$replicas"
  kubectl -n trialmatch rollout status deployment/rag-api --timeout=900s
  kubectl -n trialmatch get deployment/rag-api
  kubectl -n trialmatch get pods -l app=rag-api -o wide
done
