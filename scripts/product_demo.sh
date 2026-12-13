#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

export COMPOSE_PROJECT_NAME=trialmatch-product-demo
export COMPOSE_FILE=docker-compose.yml:docker-compose.demo.yml
export APP_PORT=${DEMO_APP_PORT:-18090}
export API_PORT=${DEMO_API_PORT:-18091}
export LOCAL_UID=$(id -u)
export LOCAL_GID=$(id -g)

if [[ ${1:-} == down ]]; then
  docker compose down
  exit 0
fi

credentials="secrets/${DEMO_CREDENTIALS_FILE:-google-credentials.json}"
if [[ ! -f "$credentials" ]]; then
  echo "Provide local Google credentials at $credentials, or set DEMO_CREDENTIALS_FILE to a filename in secrets/." >&2
  exit 1
fi

python3 scripts/prepare_product_demo.py
if [[ ! -f services/rag_workflow/index_snapshots/current.json ]]; then
  docker compose run --rm --no-deps -T -e "GOOGLE_APPLICATION_CREDENTIALS=/$credentials" \
    trial-processing dvc --cd services/rag_workflow pull index_snapshots/current.json.dvc
fi
docker compose up --wait --wait-timeout 180
docker compose exec -T rag-api python -m services.rag_workflow.cli restore-index \
  --input services/rag_workflow/index_snapshots/current.json
docker compose exec -T rag-api python -m services.rag_workflow.cli --retrieval-model finetuned build-index
docker compose exec -T rag-api python -m services.rag_workflow.cli index-status
echo "Product demo: http://localhost:$APP_PORT"
