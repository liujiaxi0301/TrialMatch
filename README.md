# TrialMatch

Team: **Orange Chicken**.

[API contract](docs/ms4/API_CONTRACT.md) · [Quality comparison](evaluation/ms4/README.md)

MS4 slides: [PowerPoint](docs/ms4/TrialMatch-MS4.pptx) · [Google Slides](https://docs.google.com/presentation/d/14TWtOi_9_TbMdI7WwqRYNEIe5nsN7cjQFqC4sPjfW3U/edit)

TrialMatch uses synthetic patient records to find type 2 diabetes trials and review
eligibility criteria. Responses include source evidence, screening barriers and missing
information. This is a research demo, not a clinical eligibility decision.

## MS5 deployment

Public demo: [TrialMatch on GKE](http://8.233.3.109) · [API docs](http://8.233.3.109/docs).
This HTTP demo contains synthetic patients only.

The MS5 deployment uses GKE, with isolated frontend/API deployments and a persistent
Chroma StatefulSet. Pulumi creates the cloud infrastructure; GitHub Actions calls
the same deployment container and scripts used locally. API/backend line coverage
must reach **70%**. Main-branch application changes deploy only after CI passes;
training/data changes also run the Vertex pipeline and a model performance gate.

See [Kubernetes setup, deployment and rollback](docs/ms5/DEPLOYMENT.md) and
[tests and release validation](docs/ms5/VALIDATION.md).
The validation document distinguishes direct cloud/local checks from remote
GitHub Actions evidence.

## New in MS4

- Criterion-level human review with reasons, restore and JSON export; original model output stays visible.
- Fine-tuned index switching and rollback with checkpoint checks and immediate readiness refresh.
- Data/provenance validation, browser review tests and application design documentation.
- Separate frontend and API containers, with one-command local startup.
- Python and JavaScript lint, shared formatting checks and service dependency locks.
- Independent frontend JavaScript unit tests for request handling, evidence rendering and human reviews.
- GitHub Actions builds changed component images, reuses unchanged images and runs all checks, including the real browser-to-API flow.
- MS4 introduced the 50% backend coverage gate (raised to 70% for MS5); test failures also fail CI. Reports are saved as CI artifacts.
- A container recreation test verifies Chroma persistence.
- Question-focused trial retrieval, better patient-evidence selection, bounded numeric/date rules and isolated judgment retries, with before/after quality evaluation.

See [local setup and CI](docs/ms4/INFRASTRUCTURE.md),
[application design](docs/ms4/APPLICATION_DESIGN.md) and
[test documentation](docs/ms4/TEST_DOCUMENTATION.md).

## System

The app supports Gemini and a fine-tuned encoder for hybrid retrieval, followed
by rules and Gemini for criterion assessment. The MS5 deployment uses GKE and GCS.
The earlier Cloud Run and private Chroma VM deployment remains available during
migration. Vertex Pipelines automates data processing, training and evaluation.
Each Python service has its own Dockerfile and locked dependencies.

- [Cloud pipeline](cloud/README.md) and [serving encoder](docs/training/README.md).
- [API and monitoring](docs/API_MONITORING.md).
- [Retrieval and eligibility evaluation](evaluation/ms3/README.md).

## Modules

| Directory | Purpose |
| --- | --- |
| `services/trial_ingestion/` | ClinicalTrials.gov data and eligibility criteria. |
| `services/patient_processing/` | Synthea FHIR records converted into patient facts. |
| `services/rag_workflow/` | Retrieval, criterion assessment and evidence validation. |
| `services/frontend/` | Static web page, JavaScript unit/browser tests and the application API adapter. |
| `deployment/` | Pulumi, Kubernetes manifests and shared release scripts. |
| `cloud/`, `docker/` | Training, Vertex pipeline, containers and deployment. |
| `evaluation/ms3/` | Frozen retrieval and eligibility benchmarks. |
| `evaluation/ms4/` | Paired quality comparison, protocol and reproducible evidence. |

## Quick Start

For the curated video example, see the [local product demo](services/rag_workflow/examples/product_demo/README.md).
It uses a separate fictional patient and the real screening pipeline without changing the benchmark cohort.

Install Docker and make, start Docker, then run from the repository root:

```bash
make up
```

Open http://localhost:8080. Select a patient and click **Run screening**.
The page submits a background job and shows its progress. **Cancel** requests
server-side cancellation; the page confirms it after the task stops.
Offline mode uses the included data, BM25 and Python rules; it needs no Google
credentials. Unsupported or missing information remains UNKNOWN.

| Command | Purpose |
| --- | --- |
| `make up` | Start the offline app, screening worker, Redis and Chroma. |
| `make live` | Restore the Gemini index, prepare the trained encoder index and start online screening. |
| `make down` | Stop the containers and keep the saved database. |
| `make reproduce` | Restore raw trials with DVC, rebuild and verify processed files, then start the offline app. |
| `make hooks` | Install the local pre-commit hook (requires uv). |
| `make check` | Run lint, format checks, Python coverage and frontend JavaScript unit tests. |
| `make fmt` | Format maintained Python and frontend source; see development prerequisites below. |
| `make ci` | Build, repeat pre-commit checks, start the app, verify Chroma persistence and run browser tests (requires uv). |
| `make coverage` | Run backend/API tests and enforce the 70% coverage gate. |
| `make frontend-unit` | Run JavaScript unit tests without starting the API or browser. |
| `make e2e` | Test the running local app in Chromium. Run `make up` first. |

Compose defines six services: `trial-processing`, `rag-api`, `rag-worker`,
`frontend`, `rag-chromadb` and `rag-redis`. The API and worker share the backend
image; Redis uses a pinned upstream image. Nginx serves port 8080 and proxies API
requests. API/worker startup waits for processing, Chroma and Redis; the frontend
waits for the API and worker. Direct API docs are at http://localhost:8081/docs.
Chroma vectors and Redis jobs persist in `rag-chroma-data` and `rag-redis-data`.

Application dependencies and DVC run in Docker. Local Compose mounts module source
read-only and reloads backend changes; cloud images contain the code. Each service
installs only its own locked dependencies. The static frontend uses pinned Nginx;
its browser-test image has a separate npm lockfile. `docker/workflow/`, `docker/trainer/` and
`docker/retrieval/` provide the separate cloud job environments.
Processed data stays in `services/`; generated files stay in ignored `artifacts/`.
For source editing, install uv and run `npm ci --prefix docker/frontend` before
`make fmt`. Startup and CI format checks use Docker; Node is not needed on the host.

## Online Screening

1. Sign in with `gcloud auth application-default login`.
2. Copy the ADC file reported by that command to `secrets/google-credentials.json`.
3. Copy `.env.example` to `.env` and set `GCP_PROJECT=trialmatch-ac215-yixiao`.
4. Run `make live`.

Your account needs access to the shared DVC/model storage and Vertex AI. `.env`,
credentials, model weights and local caches stay out of Git.

Choose **Gemini** or **Fine-tuned BioClinical** under **Retrieval**. Both combine
BM25 and vector search. The choice changes the embedding model and its Chroma
collection; Gemini still assesses criteria in both cases. The response identifies
the model actually used. Offline mode remains BM25 only.

By default, the trained option uses the evaluated November 10 checkpoint at
`gs://trialmatch-ac215-yixiao-ms3/training/train-20261110-t4-r3/model`.
Its SHA256 is pinned in `services/rag_workflow/encoders.py`. It runs on CPU without
retraining. The first local start downloads the model and builds its index; later
starts reuse the files. Initial model loading can make the first request slower.
Index switching and rollback are described in the [index guide](services/rag_workflow/INDEX_VERSIONING.md).
Both screening and readiness follow the selected encoder without a restart.

Both live choices were verified through the local browser, including evidence
review and JSON export. See the [live demo results and screenshots](docs/ms4/TEST_DOCUMENTATION.md#local-live-demo-and-quality-checks).

## API

Interactive documentation: http://localhost:8080/docs. The deployed contract is
on the [GKE app](http://8.233.3.109/docs); see [validation status](docs/ms5/VALIDATION.md)
for verification of the current asynchronous update.

| Endpoint | Purpose |
| --- | --- |
| `GET /health`, `GET /metadata` | Service mode and data information. |
| `GET /ready` | Check data/index readiness; no model calls. |
| `GET /patients`, `GET /patients/{patient_id}` | List patients or load a patient record. |
| `POST /screen/jobs` | Submit screening; return HTTP 202 and a job ID. |
| `GET /screen/jobs/{job_id}` | Poll status, screening result or error. |
| `POST /screen/jobs/{job_id}/cancel` | Request server-side cancellation. |
| `POST /screen` | Deprecated synchronous route for existing CLI/integration clients. |

```bash
curl http://localhost:8080/screen/jobs -H 'Content-Type: application/json' -d \
  '{"patient_id":"060e72d3-912e-55cd-0c92-5faa6cb7a6db","question":"Which type 2 diabetes trials may suit this patient?","top_k":3}'
```

In live mode, add `"retrieval_model":"gemini"` or `"retrieval_model":"finetuned"`.
Omitting it uses the configured default, Gemini. `top_k` is 1–5. The request accepts
either `patient_id` or one normalized `patient` object, not both.

Poll the returned job ID until `succeeded`, `failed` or `cancelled`. A completed
job's `result` contains `mode`, `result_status`, `candidate_trials`, `errors`,
`provenance` and `metrics`. Each candidate includes criterion assessments and evidence.
Queue wait and execution each have a five-minute limit; results expire after one hour.
`OK` means the request completed, not that the patient is eligible. UNKNOWN is not
negative evidence, and `match_score` is not an enrollment probability.
Use `/ready?retrieval_model=finetuned` to check the trained index specifically.
See the [API contract](docs/ms4/API_CONTRACT.md) for job states and response details.

## Data Reproduction

With the credentials above and access to the DVC bucket, run `make reproduce`.
It restores 1,385 fixed raw trial files and rebuilds 1,313 trials and 18,456 criteria.
Both processed files must match the recorded checksums before replacing existing
files. It does not fetch new registry data or regenerate the patient cohort.

The demo uses 50 fixed trials and 25 Synthea patients. Trial snapshot:
`2026-10-11`; patient reference date: `2021-11-30`.
See the [trial data guide](services/trial_ingestion/README.md),
[patient data guide](services/patient_processing/README.md) and
[index versioning guide](services/rag_workflow/INDEX_VERSIONING.md).

## Earlier Cloud Run Deployment

Project: `trialmatch-ac215-yixiao`. Region: `us-east1`.
Configuration: `cloud/config.env`.

These commands document the earlier Cloud Run/VM deployment. The current browser
requires Redis and a screening worker, supplied by Compose and GKE; the old
single-service Cloud Run setup does not supply them. For current deployment,
follow [the GKE guide](docs/ms5/DEPLOYMENT.md).

The [cloud app](https://trialmatch-15733748057.us-east1.run.app) and API are public;
no login or local setup is needed. Screening requests use the project's model
quota. Storage buckets and cloud administration remain private. Cloud services
use attached service accounts.

Cloud Run hosts the API and page with 2 CPUs, 4 GiB memory, zero minimum instances
and one maximum instance. Chroma runs on a separate VM with a persistent data disk;
only the TrialMatch subnet can reach its port. The app restores the Gemini snapshot
and the trained encoder's separate index. Its snapshot is stored beside the model;
`cloud/setup.sh` grants creation only within that checkpoint's `indexes/` prefix.

Install Docker, the Google Cloud CLI and Python 3. Set up ADC as above, then:

```bash
gcloud auth login
bash cloud/setup.sh
make live
bash cloud/deploy.sh build
bash cloud/deploy.sh publish
bash cloud/deploy.sh database
bash cloud/deploy.sh pipeline
bash cloud/deploy.sh app
```

`setup.sh` is the one-time resource setup. `make live` obtains the saved input index.
Build records exact image digests and input hashes; publication and the pipeline use
that record. The full deployment command requires a successful matching pipeline.
The app deployment allows unauthenticated access and disables IAP login.

The default pipeline restores raw data with DVC, processes it, checks its output,
and produces BM25/Gemini rankings. Each task passes versioned files through GCS.
[Successful run](https://console.cloud.google.com/vertex-ai/locations/us-east1/pipelines/runs/trialmatch-data-pipeline-20261112024908?project=trialmatch-ac215-yixiao).
Use `bash cloud/deploy.sh pipeline --compile-only` to compile without submitting.
Training and evaluation are optional branches documented in the
[cloud workflow guide](cloud/README.md).

For an application-only change, build the image, then update the app using the
command below. This keeps the currently deployed data release; use the full sequence
above when data or its processing changes.

```bash
API_IMAGE=$(python3 -c 'import json; print(json.load(open("artifacts/cloud/release_target.json"))["api_image"])')
gcloud run services update trialmatch --project=trialmatch-ac215-yixiao \
  --region=us-east1 --image="$API_IMAGE" --cpu=2 --memory=4Gi
```

The Chroma VM incurs charges while it is on. Use `gcloud compute instances stop
trialmatch-chroma --zone=us-east1-b --project=trialmatch-ac215-yixiao` when it is not
needed, and `instances start` before the next demo. Stored data remains on disk.

## Training and Evaluation

MS3 fine-tunes BioClinical-ModernBERT with InfoNCE using 5,137 training pairs and
476 validation pairs. All 50 benchmark trials are excluded. The successful Vertex
job used one T4, three epochs, batch size 8, learning rate 2e-5 and seed 0.
[W&B run](https://forge.coreweave.com/wandb/jennyyang-harvard-university/trialmatch-ms3/runs/26xhkrre).

To reproduce that run, use its frozen pair files and exact trainer image. The
launcher generates a new run ID when omitted:

```bash
export GOOGLE_APPLICATION_CREDENTIALS="$PWD/secrets/google-credentials.json"
export GOOGLE_CLOUD_QUOTA_PROJECT=trialmatch-ac215-yixiao
uv run --project docker/workflow --locked python -m cloud.train_job \
  --image us-east1-docker.pkg.dev/trialmatch-ac215-yixiao/trialmatch/trainer@sha256:97c872638eabbf681d020d6bb1c1f534a707e3798b997d57ad435d7bd964fea9 \
  --pairs gs://trialmatch-ac215-yixiao-ms3/training/pairs/20261110/pairs.jsonl gs://trialmatch-ac215-yixiao-ms3/training/pairs/20261110/pairs_llm.jsonl \
  --batch-size 8 --evidence artifacts/training/reproduction
```

This launcher uses host `uv` and Python. Add `--dry-run` to inspect the job without
submitting. Vertex needs T4 quota and the pipeline service account needs access to
the `wandb-api-key` Secret Manager secret. Verify `experiment.mode=online` in the
manifest; without the key, tracking falls back to offline mode.
[Training configuration and limitations](docs/training/README.md).

The submitted retrieval report compares 14 saved methods using eight queries and
182 judgments. Reproduce its scores without training, cloud access or model calls:

```bash
MS3_REPORT_DIR=$(mktemp -d)
python3 evaluation/ms3/retrieval/evaluate_retrieval_complete.py \
  --output-dir "$MS3_REPORT_DIR/results"
```

The [report](evaluation/ms3/retrieval/RETRIEVAL_EVALUATION_REPORT.md) applies to its
original model, labels and query settings. The current default searches the question
topic and keeps patient facts for criterion assessment; the [MS4 comparison](evaluation/ms4/README.md)
measures this change. Neither benchmark establishes quality for every new request.
The later seven-task pipeline generated a different checkpoint and stopped scoring
on ten unjudged pairs. Its failed status remains recorded separately. Training queries
are generated, the saved model is the last epoch, and no clinician validated the system.
Eligibility evaluation is separate; see [evaluation modules](evaluation/ms3/README.md).

## Monitoring and Tests

Cloud Logging records request IDs, status codes, latency, screening status and model
usage. For GKE, open Logs Explorer in the TrialMatch project and filter:

```text
resource.type="k8s_container"
resource.labels.cluster_name="trialmatch-ms5"
resource.labels.namespace_name="trialmatch"
resource.labels.container_name="api"
jsonPayload.message="http_request"
```

Use `resource.labels.container_name="worker"` with
`jsonPayload.message="screening_completed"` for queued model summaries, or add
`jsonPayload.status_code>=400` for HTTP errors. For the earlier service, replace the
resource filters with `resource.type="cloud_run_revision"` and
`resource.labels.service_name="trialmatch"`.
[Logging fields and HTTP verification](docs/API_MONITORING.md).

Run the backend/API tests and coverage check in the test container:

```bash
make coverage
```

For development, install uv and run `make hooks` once per clone. Commits then
check credentials, configuration, Python/JavaScript lint, formatting and tests.
`make fmt` fixes formatting; `make pre-commit` checks all tracked files. Python
tests run through pytest; frontend unit tests use Node's test runner and jsdom.
ESLint checks all frontend JavaScript, including the unit and browser tests.
CI uploads the JavaScript JUnit report alongside Python coverage and Playwright reports.

Other module tests and protocols are linked from their READMEs. Local tests and
HTTP success do not establish clinical accuracy.

## Submission history

MS4 development builds on the frozen [milestone3 submission](https://github.com/liujiaxi0301/TrialMatch/tree/milestone3).
Previous slides, screenshots and execution logs remain there; this branch keeps
current code, reusable evaluation assets and operational documentation.
The MS4 submission is on the [milestone4 branch](https://github.com/liujiaxi0301/TrialMatch/tree/milestone4).
Its [GitHub Actions runs](https://github.com/liujiaxi0301/TrialMatch/actions?query=branch%3Amilestone4)
contain the build, test and coverage reports for each submitted commit.
