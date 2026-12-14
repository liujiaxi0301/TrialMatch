# Kubernetes deployment

## Course alignment

- L18/L19 `cheese-shop-demo`: Redis queue, separate worker and browser status polling.
  API and worker share one image with different entry commands. The project adds
  process cancellation, deadlines and persistent Redis storage.
- L19: separate Deployments and Services, StatefulSet/PVC for Chroma, probes and
  manual replica scaling.
- L20: Python Pulumi program, preview before apply, GCS-backed infrastructure state.
- L21: lint, unit/integration tests and coverage before deployment.
- Dec 1 final review (`cheese-app-v4`): deployment tools in Docker, shared local/CI
  scripts, GKE Workload Identity, Kustomize, and a public GKE Gateway.

Unlike the tutorial's commit-message commands, MS5 requires automatic deployment:
`main` changes trigger the release workflow. Training inputs and training/retrieval
code changes trigger retraining. No GPU is needed in the serving cluster.

## Prerequisites

Docker, Git and an authorized TrialMatch GCP identity. Put local ADC or the dedicated
CI service-account credentials in ignored `secrets/google-credentials.json`, or set
`GOOGLE_APPLICATION_CREDENTIALS` to an absolute file path. Never upload personal ADC
to GitHub. The deployment container includes Pulumi, gcloud, kubectl and build tools;
Python dependencies are locked in `deployment/uv.lock`.

```bash
bash deployment/docker-shell.sh bash deployment/scripts/check.sh
bash deployment/docker-shell.sh bash deployment/scripts/infra.sh preview
bash deployment/docker-shell.sh bash deployment/scripts/infra.sh up --yes
```

The `dev` stack creates a zonal GKE cluster in `us-east1-b`, initially one
`e2-standard-4` node. Node addresses are private, with Cloud NAT for external calls.
The API and worker's Kubernetes service account maps to the existing `trialmatch-api` GCP
identity. Credentials are not mounted into application pods. Cluster deletion is
protected; Chroma's PVC is retained when its StatefulSet is removed.

## Deploy and verify

```bash
# First deployment: the previously evaluated model and existing validated data.
bash deployment/docker-shell.sh bash deployment/scripts/release.sh bootstrap
# Normal deployments: preserve the last approved active model.
bash deployment/docker-shell.sh bash deployment/scripts/release.sh app
```

`bootstrap` builds the images, verifies the baseline deployment, then initializes
`ms5/active-release.json`. Normal releases require this active pointer; a missing
pointer is an error, not a reason to silently revert to the baseline.

The public Gateway sends traffic only to the frontend on port 8080. Nginx proxies
API calls to `rag-api:8080`. The API submits jobs to internal Redis at
`rag-redis:6379`; `rag-worker` performs screening against `rag-chromadb:8000` and
Vertex AI. Chroma, Redis and the API have no public Service. A preparation Job verifies the data release and initializes
version-specific indexes before the API rollout. Image digests and hashed ConfigMaps
pin the model/data version of each pod. Replica-local caches are disposable; vectors
live on the Chroma PVC and immutable snapshots live in GCS. Redis retains its
append-only log on a separate PVC, with `appendfsync everysec`.

The API and worker roll out first. Deployment waits for retiring API pods to exit
before updating the frontend, so the new UI never depends on an old API route.

The browser submits `POST /screen/jobs`, then polls the returned job ID. API pods
share job state; model releases have separate queue names. Each job pins its source
hashes and encoder settings. One worker handles one spawned screening process at a
time. Queue wait and execution each stop after 300 seconds; terminal records expire
after one hour. Cancellation stops a queued job or terminates the running child
before confirming `cancelled`. It cannot recall a Gemini request already sent.
An orphaned job fails on a later status read after its deadline, without automatic
resubmission. See the [API contract](../ms4/API_CONTRACT.md).

The baseline `deployment/release.json` is retained for rollback. A deployment
failure restores the previous application configuration, including the frontend,
API, worker and their ConfigMaps. On a first deployment there is no prior release, so failed
serving Deployments are removed. A failed model gate never modifies the active release.
To deliberately restore the baseline and its active pointer, rerun `release.sh bootstrap`.
Old and new Chroma collections are retained; rollback does not delete data.

```bash
# Inside the deployment container:
kubectl -n trialmatch get pods,services,gateway
kubectl -n trialmatch logs deployment/rag-api --tail=100
kubectl -n trialmatch logs deployment/rag-worker --tail=100
# From the repository root, using the deployment container:
bash deployment/docker-shell.sh bash deployment/scripts/verify.sh
```

The verification script opens a temporary localhost-only port-forward inside its
container, checks both retrieval options and closes the forward. It verifies live
API calls but does not test the external Gateway. Find the public address with
`kubectl -n trialmatch get gateway public`. The public webpage and both retrieval
options also passed [direct HTTP checks](evidence/public-http.json) and
[public Chrome acceptance checks](evidence/browser-checks.json), including model
switching, criteria/evidence expansion and JSON responses. The user manually
accepted Chrome's HTTP-only warning before the browser checks. Those December 3
checks predate the asynchronous job update. Current validation of that update is
tracked separately in [validation status](VALIDATION.md).

## Scaling

```bash
bash deployment/docker-shell.sh bash deployment/scripts/scale.sh \
  | tee artifacts/deployment/scaling.txt
```

This executes `kubectl scale deployment/rag-api --replicas=1`, then `2`, then `1`,
waiting for each rollout and printing pod status. Chroma stays at one replica: a
single-node embedded vector store cannot be scaled by adding independent replicas.
This demonstration verifies replica changes, not high availability or load capacity.
Scaling API replicas does not increase screening worker capacity; workers remain a
separate Deployment with one replica by default.

## Automated ML release

```bash
bash deployment/docker-shell.sh bash deployment/scripts/release.sh retrain
```

The workflow publishes immutable inputs, restores the DVC raw snapshot, processes
trials, validates the processed data, trains the encoder on Vertex AI/T4 and checks
its held-out validation metrics. The 50 retrieval benchmark trials are excluded from
training. All pipeline images are pinned by digest. The large Vertex GPU trainer base is
built and unit-tested natively with the existing Cloud Build service account,
using the same Dockerfile; this avoids ARM emulation and multi-GB laptop downloads.
MS5 runs retain metrics in Cloud Logging and the GCS training manifest. W&B stays
offline by default; no W&B secret is passed by the automatic release script.

`cloud/model_gate.py` requires final-epoch Recall@10 ≥0.75, MRR@10 ≥0.45, loss ≤1.2,
at least 50 validation queries, the same baseline/final validation pool and no
regression against that run's frozen base encoder. These rounded engineering floors
come from the prior encoder's internal metrics (0.802, 0.488, 0.999); they are not
clinical performance thresholds. The saved checkpoint is the final epoch, so the
gate does not cherry-pick the best earlier epoch.

Only a passed decision produces an approved encoder manifest. The deployment
prepares a separate index whose identity includes the checkpoint checksum, rolls
out pods with that immutable manifest, and updates `ms5/active-release.json` only
after readiness and both live API checks succeed. Failed training, validation or deployment leaves the
previous active pointer intact. The Gemini retrieval option remains available;
Gemini still handles the language-model screening steps.

New data must be committed with its DVC pointer/metadata and processed release
inputs. The main-branch path filter then triggers retraining automatically. An
untracked upload to an arbitrary bucket is not an approved dataset update.

## GitHub Actions

`.github/workflows/pipeline-checks.yml` checks PRs and development pushes. On `main`,
`.github/workflows/deploy.yml` calls the same checks and then deploys. Its concurrency
group serializes releases; deployments are not cancelled halfway through a rollout.
A [December 8, 2026 development-branch CI run](https://github.com/liujiaxi0301/TrialMatch/actions/runs/48137380707)
passed all five jobs for commit `3e00e811` on `yixiao/ms5-infra`.
At the time of that run, MS5 had not yet been merged into `main`.
This verifies development CI, not a deployment triggered by `main`.

Under **Settings → Secrets and variables → Actions**, the repository secret
`GOOGLE_APPLICATION_CREDENTIALS` must contain the dedicated project CI account's JSON,
never a personal credential. This is an encrypted Actions secret, not a committed
JSON file. This secret was saved successfully through the GitHub UI for
`trialmatch-ci` on December 3. The branch CI does not access cloud credentials;
the release workflow must still verify this secret in Actions. The CI account
needs image push, data-release publication,
Vertex job submission and Kubernetes deployment permissions; it does not manage
billing or other projects.

See [validation evidence](VALIDATION.md) for branch CI, direct cloud checks and the
remaining automatic-release verification.

## Monitoring

In Cloud Logging, select the TrialMatch project and filter:

```text
resource.type="k8s_container"
resource.labels.cluster_name="trialmatch-ms5"
resource.labels.namespace_name="trialmatch"
resource.labels.container_name="api"
jsonPayload.message="http_request"
```

Change the last line to `jsonPayload.message="screening_completed"` for model
summaries, and set `resource.labels.container_name="worker"` for queued screenings.
API events `screening_job_submitted` and `screening_job_cancel_requested` include
job IDs. The worker retains the submission request ID for completion/error logs.
Application events omit patient text.

## Limitations

Synthetic-patient course demo; not clinically validated. The initial public Gateway
is HTTP, so do not enter private patient information. One GKE node and one Chroma
replica are not a highly available production system. The internal model gate does
not establish improved real-world retrieval or eligibility accuracy. The frozen
human-reviewed retrieval pool is incomplete for arbitrary new model rankings;
unjudged pairs still require review, not invented labels.
