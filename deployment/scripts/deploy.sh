#!/usr/bin/env bash
set -Eeuo pipefail
cd /workspace
release=${1:-deployment/release.json}
gcloud container clusters get-credentials trialmatch-ms5 --zone us-east1-b --project trialmatch-ac215-yixiao
python deployment/render.py --release "$release"
kubectl kustomize artifacts/deployment/rendered > artifacts/deployment/app.yaml
# Start storage first; one preparation job initializes new collections before replicas start.
kubectl apply -f deployment/k8s/base/namespace.yaml
# Save the complete previous application configuration, not only an API revision.
kubectl -n trialmatch get configmap,serviceaccount,service,statefulset,deployment,gateway,httproute,gcpbackendpolicy,healthcheckpolicy \
  -o json > artifacts/deployment/previous.json
python - <<'PYBACKUP'
import json
from pathlib import Path
path=Path('artifacts/deployment/previous.json')
previous=json.loads(path.read_text())
for item in previous['items']:
    item.pop('status', None)
    for key in ('resourceVersion', 'uid', 'creationTimestamp', 'managedFields', 'generation'):
        item['metadata'].pop(key, None)
path.write_text(json.dumps(previous))
PYBACKUP
rollback() {
  code=$?
  trap - ERR
  echo 'Deployment failed; restoring the previous application configuration.' >&2
  for component in rag-api rag-worker frontend; do
    kubectl -n trialmatch logs "deployment/$component" --tail=100 \
      > "artifacts/deployment/failed-$component.log" 2>&1 || true
  done
  if python -c 'import json; import sys; sys.exit(not any(x["kind"] == "Deployment" and x["metadata"]["name"] == "rag-api" for x in json.load(open("artifacts/deployment/previous.json"))["items"]))'; then
    kubectl apply -f artifacts/deployment/previous.json || true
    kubectl -n trialmatch rollout status deployment/rag-api --timeout=900s || true
    kubectl -n trialmatch rollout status deployment/frontend --timeout=300s || true
    if python -c 'import json; import sys; sys.exit(not any(x["kind"] == "Deployment" and x["metadata"]["name"] == "rag-worker" for x in json.load(open("artifacts/deployment/previous.json"))["items"]))'; then
      kubectl -n trialmatch rollout status deployment/rag-worker --timeout=900s || true
    else
      kubectl -n trialmatch delete deployment rag-worker --ignore-not-found || true
    fi
  else
    # A first deployment has no previous release; do not leave a failed candidate serving.
    kubectl -n trialmatch delete deployment rag-api frontend rag-worker --ignore-not-found || true
  fi
  exit "$code"
}
trap rollback ERR
python - <<'PY'
import yaml
from pathlib import Path
items=list(yaml.safe_load_all(Path('artifacts/deployment/app.yaml').read_text()))
keep=[item for item in items if item['kind'] in ('ConfigMap','ServiceAccount','Service','StatefulSet')]
Path('artifacts/deployment/storage.yaml').write_text(yaml.safe_dump_all(keep))
backend=[item for item in items if not (item['kind']=='Deployment' and item['metadata']['name']=='frontend')]
Path('artifacts/deployment/backend.yaml').write_text(yaml.safe_dump_all(backend))
api=next(item for item in items if item['kind']=='Deployment' and item['metadata']['name']=='rag-api')
spec=api['spec']['template']['spec']
spec['restartPolicy']='Never'
container=spec['containers'][0]
container['command']=['python','-m','cloud.tasks','prepare']
container['resources']={'requests':{'cpu':'1','memory':'3Gi'},'limits':{'cpu':'2','memory':'4Gi'}}
for key in ('startupProbe','readinessProbe','livenessProbe','lifecycle'):
    container.pop(key,None)
job={'apiVersion':'batch/v1','kind':'Job','metadata':{'generateName':'prepare-','namespace':'trialmatch'},'spec':{'backoffLimit':0,'activeDeadlineSeconds':1800,'ttlSecondsAfterFinished':86400,'template':{'spec':spec}}}
Path('artifacts/deployment/prepare.yaml').write_text(yaml.safe_dump(job))
PY
kubectl apply -f artifacts/deployment/storage.yaml
kubectl -n trialmatch rollout status statefulset/rag-chromadb --timeout=300s
kubectl -n trialmatch rollout status statefulset/rag-redis --timeout=300s
job=$(kubectl create -f artifacts/deployment/prepare.yaml -o name)
if ! kubectl -n trialmatch wait --for=condition=complete "$job" --timeout=1800s; then
  kubectl -n trialmatch logs "$job" --all-containers
  false
fi
kubectl -n trialmatch logs "$job" > artifacts/deployment/prepare.log
kubectl apply -f artifacts/deployment/backend.yaml
kubectl -n trialmatch rollout status deployment/rag-api --timeout=900s
kubectl -n trialmatch rollout status deployment/rag-worker --timeout=900s
# rollout status can finish while old API pods are still draining requests.
kubectl -n trialmatch get pods -l app=rag-api -o json > artifacts/deployment/api-pods.json
python - <<'PYPODS' > artifacts/deployment/retiring-api-pods.txt
import json
from pathlib import Path
for pod in json.loads(Path('artifacts/deployment/api-pods.json').read_text())['items']:
    if pod['metadata'].get('deletionTimestamp'):
        print('pod/' + pod['metadata']['name'])
PYPODS
while IFS= read -r pod; do
  kubectl -n trialmatch wait --for=delete "$pod" --timeout=360s
done < artifacts/deployment/retiring-api-pods.txt
kubectl apply -f artifacts/deployment/app.yaml
kubectl -n trialmatch rollout status deployment/frontend --timeout=300s
kubectl -n trialmatch wait --for=condition=Programmed gateway/public --timeout=900s
bash deployment/scripts/verify.sh
kubectl -n trialmatch get pods,services,gateway -o wide
trap - ERR
