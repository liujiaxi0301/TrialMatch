#!/usr/bin/env bash
set -euo pipefail
cd /workspace
bash deployment/scripts/build-images.sh ml
version=$(cat artifacts/deployment/source-version.txt)
workflow=$(cat artifacts/deployment/workflow.image)
trainer=$(cat artifacts/deployment/trainer.image)
release="gs://trialmatch-ac215-yixiao-ms3/ms5/releases/$version"
# A clean Git checkout has the DVC pointer, not the index bytes required by publication.
bash deployment/scripts/workflow.sh -m dvc --cd services/rag_workflow config --local core.no_scm true
bash deployment/scripts/workflow.sh -m dvc --cd services/rag_workflow pull index_snapshots/current.json.dvc
bash deployment/scripts/workflow.sh -m cloud.tasks publish --output "$release" --image "$workflow"
bash deployment/scripts/workflow.sh -m cloud.pipeline \
  --project trialmatch-ac215-yixiao --region us-east1 --bucket trialmatch-ac215-yixiao-ms3 \
  --image "$workflow" --trainer-image "$trainer" --release "$release/release.json" \
  --model-gate
approval=$(cat artifacts/cloud/model_approval_uri.txt)
gcloud storage cp "$approval/encoder.json" artifacts/deployment/approved-encoder.json
gcloud storage cp "$approval/model_decision.json" artifacts/deployment/model-decision.json
python - <<'PY'
import json
from pathlib import Path
root=Path('artifacts')
report=json.loads((root/'cloud/validation.json').read_text())
decision=json.loads((root/'deployment/model-decision.json').read_text())
if decision['status'] != 'PASSED':
    raise SystemExit('No approved model; keeping the current release')
release={'release_uri':report['release_uri'], 'encoder':json.loads((root/'deployment/approved-encoder.json').read_text()), 'approval_uri':(root/'cloud/model_approval_uri.txt').read_text().strip()}
(root/'deployment/candidate.json').write_text(json.dumps(release,indent=2)+'\n')
PY
bash deployment/scripts/deploy.sh artifacts/deployment/candidate.json
# Publish the active pointer only after the pods pass readiness. Deployments are serialized in CI.
gcloud storage cp artifacts/deployment/candidate.json gs://trialmatch-ac215-yixiao-ms3/ms5/active-release.json
