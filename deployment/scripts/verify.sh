#!/usr/bin/env bash
set -euo pipefail
cd /workspace
kubectl -n trialmatch port-forward --address 127.0.0.1 service/frontend 8090:8080 \
  > artifacts/deployment/port-forward.log 2>&1 &
forward=$!
trap 'kill "$forward" 2>/dev/null || true' EXIT
for _ in {1..30}; do
  if curl --silent --fail http://127.0.0.1:8090/health >/dev/null; then break; fi
  kill -0 "$forward"
  sleep 1
done
for model in gemini finetuned; do
  python scripts/verify_api.py --base-url http://127.0.0.1:8090 \
    --require-operations --retrieval-model "$model" \
    --output "artifacts/deployment/http-$model.json"
  python scripts/ms5/check_jobs.py --base-url http://127.0.0.1:8090 \
    --retrieval-model "$model" --output "artifacts/deployment/async-$model.json"
done
