#!/usr/bin/env bash
set -euo pipefail
cd /workspace
registry=us-east1-docker.pkg.dev/trialmatch-ac215-yixiao/trialmatch
source_hash=$(python deployment/source_version.py)
version="${SOURCE_COMMIT:0:12}-$source_hash-$(date -u +%Y%m%d%H%M%S)"
gcloud auth configure-docker us-east1-docker.pkg.dev --quiet
mkdir -p artifacts/deployment
# BuildKit's content cache reuses unchanged layers; published references use digests.
components=(api frontend chroma)
if [[ "${1:-}" == ml ]]; then components+=(workflow trainer); fi
for component in "${components[@]}"; do
  folder=$component
  target=()
  case "$component" in
    api) folder=rag-api; target=(--target runtime) ;;
    chroma) folder=chromadb ;;
  esac
  tag="$registry/ms5-$component:$version"
  if [[ "$component" == trainer ]]; then
    gcloud builds submit . --project trialmatch-ac215-yixiao --region us-east1 \
      --config deployment/trainer-build.yaml \
      --substitutions="_IMAGE=$tag,_SOURCE_VERSION=${SOURCE_COMMIT:?}-$source_hash" \
      --service-account=projects/trialmatch-ac215-yixiao/serviceAccounts/trialmatch-build@trialmatch-ac215-yixiao.iam.gserviceaccount.com \
      --gcs-source-staging-dir=gs://trialmatch-ac215-yixiao-ms3/builds/source \
      --suppress-logs --format=json > artifacts/deployment/trainer-build.json
  else
    docker buildx build --platform linux/amd64 --push \
      -f "docker/$folder/Dockerfile" "${target[@]}" \
      --build-arg "SOURCE_COMMIT=${SOURCE_COMMIT:?}" \
      -t "$tag" .
  fi
  gcloud artifacts docker images describe "$tag" \
    --format='value(image_summary.fully_qualified_digest)' \
    > "artifacts/deployment/$component.image"
done
[[ "$(python deployment/source_version.py)" == "$source_hash" ]] || { echo "Source changed during build; rebuild before deployment" >&2; exit 1; }
printf '%s\n' "$version" > artifacts/deployment/source-version.txt
