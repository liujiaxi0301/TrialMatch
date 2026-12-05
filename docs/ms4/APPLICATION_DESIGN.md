# TrialMatch — Application Design

**Team:** Orange Chicken  
**Milestone:** MS4  
**Scope:** MS4 application design, updated for the MS5 asynchronous screening flow.

## 1. Purpose and user experience

TrialMatch is a research application for exploring type 2 diabetes clinical trials using **synthetic patient records**. A user selects a patient, asks a screening question, reviews candidate trials and criterion-level assessments, and traces the supporting evidence. It supports pre-screening review; it does **not** determine clinical eligibility or predict enrollment.

The reproducible demonstration contains **25 synthetic patients** and a selected subset of **50 trial records**. Offline mode uses BM25 retrieval and deterministic evidence rules without external model calls. Live mode can use Gemini or the fine-tuned BioClinical retrieval encoder with a configured vector index, with Gemini available for criterion interpretation.

### Interface design and primary user flow

The desktop interface follows the MS2 concept of keeping patient context separate from the screening workspace. It supports patient selection, screening questions, candidate-trial review, and criterion-level evidence inspection. The implemented MS4 application also provides loading indicators and visible error and empty states.

**Historical UI design (MS2).**

![Original TrialMatch UI mock-up from MS2](images/ms2-original-ui-mockup.jpg)

*Figure 1. Original MS2 interface mock-up, showing patient selection, a screening question, and the planned trial and evidence review workflow.*

**Primary user flow (MS4).** The browser interface is available at `http://localhost:8080` in the Docker Compose setup. A user selects a synthetic patient and reviews the patient context, enters or selects a screening question, chooses the number of candidate trials, and submits screening. The page shows queued/running status, polls for completion and offers server-side cancellation. The application returns candidate trials with criterion-level `MET`, `NOT_MET`, or `UNKNOWN` decisions. The user can expand **Criteria & evidence** to review supporting patient facts and inspect the structured JSON response. A criterion can receive a human assessment with a reason, be restored to its original judgment, and be exported as review JSON. Reviews stay in the current page session; they do not overwrite backend scores or evidence.

![Actual MS4 screening result with expanded criteria and evidence](images/ms4-screening-results-evidence.jpg)

*Figure 2. Local live-mode evidence review, captured in Chrome on December 1, 2026. The expanded BMI criterion shows the rule-based assessment, dated patient fact and source reference.* Open the image at full size to read the evidence details.

**Live model integration.** The same browser flow was also verified locally with
both Gemini and the trained BioClinical encoder, including actual Vertex AI calls,
evidence inspection, human review and JSON export. The [live demo evidence](TEST_DOCUMENTATION.md#local-live-demo-and-quality-checks)
contains screenshots, model identities and observed outcomes.

## 2. System architecture

Local development uses six Docker Compose services: `trial-processing`, `rag-chromadb`, `rag-redis`, `rag-worker`, `rag-api`, and `frontend`. Nginx serves static assets at `http://localhost:8080` and forwards API requests to FastAPI; the API is also exposed at `http://localhost:8081`. Source validation, healthy Chroma and Redis precede the API/worker. The frontend waits for a healthy API and worker. Chroma and Redis each have a persistent named volume.

```mermaid
flowchart LR
    user[Browser] --> nginx[Nginx frontend]
    nginx --> api[FastAPI backend]
    processing[Source validation job] -. startup prerequisite .-> api
    api --> redis[(Redis jobs and queue)]
    redis --> worker[Screening worker]
    worker --> workflow[Screening workflow]
    worker --> redis
    workflow --> data[Validated DataStore]
    workflow --> bm25[BM25 retrieval and evidence rules]
    workflow -. live retrieval .-> chroma[(Chroma vector index)]
    workflow -. live inference .-> model[Gemini / Vertex AI]
    chroma --> volume[(Persistent volume)]
```

| Component | Responsibility | Implementation |
| --- | --- | --- |
| Frontend / proxy | Patient selection, screening form, trial and evidence display; route proxying | `services/frontend/static/`, `docker/frontend/` |
| FastAPI | HTTP endpoints, schema validation, errors, health/readiness | `services/frontend/app.py`, `services/rag_workflow/api.py` |
| Job queue / worker | Shared task state, bounded screening execution and cancellation | `services/rag_workflow/jobs.py`, `worker.py` |
| Screening | Retrieval, assessment, status aggregation and provenance inside the worker child process | `services/rag_workflow/workflow.py` |
| Data | Load normalized files; validate identities, patient facts and checksums | `services/rag_workflow/data.py` |
| Retrieval / index | Offline BM25; hybrid retrieval, versioned snapshots, validated encoder switching and rollback | `retrieve.py`, `index.py`, `index_versions.py`, `encoders.py`, `index_switching.py` under `services/rag_workflow/` |
| Assessment | Evidence rules, equivalent numeric wording, optional model judgments and explicit uncertainty | `evidence_rules.py`, `refinements.py`, `judge.py`, `rules.py` |
| Runtime | Independent containers, dependency locks and persistent Chroma and Redis storage | `docker/`, `docker-compose.yml`, `Makefile` |

**Technology choices.** The frontend uses HTML, CSS and vanilla JavaScript served by Nginx; the backend uses Python, FastAPI and Pydantic. Retrieval uses BM25 with optional Chroma-backed vector search and Gemini-based assessment in live mode. Docker Compose runs independently locked service environments. Pytest and Node's test runner with jsdom cover components, Playwright covers browser flows, and GitHub Actions runs these alongside Ruff, ESLint and formatting checks.

The current manifests use the same API/Redis/worker pattern in GKE, with Redis accessible only inside the cluster. The earlier Cloud Run deployment uses a separate single-service configuration. See [deployment instructions and verified release status](../ms5/DEPLOYMENT.md).

The [index architecture](EMBEDDING_INDEX.md) covers checkpoint isolation, switching
and rollback. The evaluated November 10 checkpoint remains the local default; GKE pins the approved model release. Both
screening and readiness resolve the current selection without a restart; malformed
selection records return 503. Human-review behavior is described in the
[frontend guide](FRONTEND.md).

## 3. Data flow and provenance

ClinicalTrials.gov trial snapshots and Synthea FHIR records are normalized into trial, criterion and patient JSONL files. The selected demo manifest records 50 trial IDs, 25 patient IDs and source SHA-256 hashes. `DataStore` rejects duplicate or orphan identifiers and invalid patient facts, and verifies that the manifest matches the input files before screening.

```mermaid
flowchart TD
    subgraph Preparation["Data preparation"]
        CTG["ClinicalTrials.gov snapshot"] --> ING["Trial ingestion"]
        FHIR["Synthea FHIR records"] --> PP["Patient processing"]
        ING --> TC["Trials and criteria JSONL"]
        PP --> P["Patient JSONL"]
        TC --> CHECK["Validate records and source SHA-256"]
        P --> CHECK
        MAN["Demo manifest"] --> CHECK
    end
    subgraph Runtime["Local screening request"]
        USER["User"] --> UI["Browser UI"]
        UI --> NGINX["Nginx proxy"]
        NGINX --> API["FastAPI job submission and polling"]
        API --> QUEUE["Redis job state and queue"]
        QUEUE --> WORKER["Screening worker"]
        WORKER --> WF["Screening workflow"]
        STORE["Validated DataStore"] --> WF
        WF --> RET["BM25 retrieval / optional vector search"]
        RET --> JUDGE["Evidence rules / optional Gemini"]
        JUDGE --> RESULT["ScreenResponse: trials, criteria, evidence, provenance"]
        RESULT --> QUEUE
        QUEUE --> API
        API --> NGINX
        NGINX --> UI
    end
    CHECK --> STORE
```

The default query contains the requested topic; patient facts are retained for criterion
assessment rather than appended to topical retrieval. Invalid model judgments are retried
once without discarding valid siblings. See the [paired quality comparison](../../evaluation/ms4/README.md).

Screening responses preserve patient identity/reference date, trial IDs/snapshot dates, criterion IDs/text/types, evidence `fact_id`s and source-file hashes. These allow results to be traced back to the selected input records. The synthetic patient reference date (**2021-11-30**) differs from the trial snapshot date (**2026-10-11**); the output is a historical research demonstration, not a current recruitment recommendation.

## 4. Screening request sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as Browser / Nginx
    participant API as FastAPI
    participant Queue as Redis
    participant Worker as Screening worker
    participant Task as Screening process
    participant RET as Retrieval
    participant Model as Gemini

    User->>UI: Select patient and enter question
    UI->>API: POST /screen/jobs
    API->>API: Validate input and pin model settings and source hashes
    API->>Queue: Save job and enqueue its ID
    API-->>UI: 202 with job ID and status queued
    par Worker execution
        Worker->>Queue: Claim next job and set running
        Worker->>Task: Spawn one bounded screening process
        Task->>RET: Stage 1: BM25 and optional matching vector index
        RET-->>Task: Candidate trial IDs and scores
        loop Each candidate trial
            Task->>Task: Stage 2: evidence rules against patient facts
            opt Live mode and unresolved criteria
                Task->>Model: Batch criteria with selected evidence
                Note over Task,Model: 45 s per provider HTTP attempt with bounded retries
                Model-->>Task: Proposed judgments with evidence IDs
                Task->>Task: Guard validates IDs, citations and evidence support
                Note over Task: Preserve valid entries, retry invalid output once, retain persistent errors
            end
            Task->>Task: Aggregate status and evidence
        end
        Task->>Queue: Save result or error if still running
    and Browser polling
        loop Until succeeded, failed or cancelled
            UI->>API: GET /screen/jobs/{id}
            API->>Queue: Read shared job state
            Queue-->>API: Status, result and error
            API-->>UI: ScreenJob
        end
    and Optional cancellation
        opt User cancels before completion
            UI->>API: POST /screen/jobs/{id}/cancel
            API->>Queue: Cancel queued job or mark running job cancelling
            opt Running screening process
                Worker->>Task: Terminate process
                Worker->>Queue: Confirm cancelled after the process exits
            end
        end
    end
    UI-->>User: Display trials and evidence or terminal task status
```

The browser sends short submission/status requests instead of holding one screening
request open. API replicas share Redis job IDs. A separate worker starts one Python
process per job, following the L18/L19 Redis-and-worker pattern. Rules, retrieval and
the abstention guard execute in that child process; Gemini calls remain synchronous
within it. Criterion judgments may be batched, not one HTTP call per criterion.

The diagram's cancellation branch can occur while a task is queued or running.
Queued jobs are removed from the queue. A running job becomes `cancelling`, then
`cancelled` only after the worker stops its child process. An already-sent Gemini
request cannot be recalled. A finished task keeps its original terminal state.

| Boundary | Limit and behavior |
| --- | --- |
| Queue wait | 300 seconds before execution begins. An expired job fails instead of starting inference. |
| Screening process | 300 seconds from execution start. The worker terminates the child on timeout or cancellation. |
| Gemini SDK | 45 seconds per HTTP attempt, with bounded transport retries inside the job deadline. |
| Judgment validation | At most one repair attempt for invalid output, preserving valid sibling judgments. |
| Browser | Polls once per second and waits for a terminal server status. It requests cancellation after 610 seconds. A network error does not prove the task stopped. |
| Retention | Terminal results/errors remain in Redis for one hour. Unknown or expired IDs return 404. |

If a worker dies, status reads mark an orphaned job failed after its deadline.
There is no automatic job resubmission. Source hashes and encoder settings are pinned
at submission; release-specific queues prevent a new model worker from consuming
an old release's queued requests. Redis persists its append-only log on a volume.

The deprecated `POST /screen` remains synchronous for existing CLI/integration
clients. It does not provide the job API's hard deadline or cancellation. The browser
uses only the job endpoints. See the [API contract](API_CONTRACT.md) for job states,
HTTP errors and the `ScreenResponse` nested inside a completed job.

Each criterion may be `MET`, `NOT_MET`, or `UNKNOWN`. Trial-level outcomes include `SCREENING_BARRIER`, `NEEDS_MORE_INFORMATION`, and `POTENTIAL_MATCH_FOR_REVIEW`. Missing evidence is not interpreted as a negative clinical finding. A candidate's match score summarizes assessed criteria and is not an enrollment probability.

## 5. API contract

| Method | Endpoint | Request | Response |
| --- | --- | --- | --- |
| GET | `/health` | None | Service status, mode and data counts |
| GET | `/ready` | Optional `retrieval_model` | Readiness status and data/index checks |
| GET | `/metadata` | None | Dataset counts, source hashes and metadata |
| GET | `/patients` | None | Synthetic patient summaries |
| GET | `/patients/{patient_id}` | Path `patient_id` | Normalized patient record |
| POST | `/screen/jobs` | `ScreenRequest` | 202 with `ScreenJob` and polling URL |
| GET | `/screen/jobs/{job_id}` | Job ID | Status, result and error |
| POST | `/screen/jobs/{job_id}/cancel` | Job ID | Cancellation state, 202 while pending or 200 otherwise |
| POST | `/screen` | `ScreenRequest` | Deprecated synchronous `ScreenResponse` |

`ScreenRequest` requires exactly one of `patient_id` or an inline normalized `patient`, a nonblank `question` and `top_k` from 1–5. In live mode, `retrieval_model` can select `gemini` or `finetuned`. `ScreenResponse` includes `run_id`, `result_status`, patient identity/reference date, `candidate_trials`, `warnings`, `errors`, `provenance` and `metrics`; each candidate includes criterion assessments and cited evidence. Input errors return HTTP 422, missing patients/jobs 404 and unavailable queue/worker dependencies 503. A job timeout appears in its failed job record with `error.status_code=504`; polling the existing record still returns HTTP 200. A successful HTTP response is **not** a clinical eligibility determination.

The schema source is [`schemas.py`](../../services/rag_workflow/schemas.py); routes are implemented in [`api.py`](../../services/rag_workflow/api.py) and [`app.py`](../../services/frontend/app.py). Interactive OpenAPI documentation is available at `http://localhost:8081/docs` when running locally.

## 6. Design decisions and limitations

| Decision | Reason |
| --- | --- |
| Separate browser frontend and API | Tests the actual HTTP boundary and isolates presentation from screening logic |
| Default offline mode | Reproducible local operation without model credentials or paid calls |
| Preserve source IDs, timestamps and hashes | Detect stale inputs and support evidence audit |
| Keep persistent Chroma and Redis volumes | Retain vectors and short-lived job state across container recreation |
| Separate API and worker | Return job IDs promptly and enforce cancellation/execution deadlines without tying inference to one HTTP connection |
| Return uncertainty and source evidence | Support human review instead of asserting clinical eligibility |
| Use automated CI and browser tests | Check integration and reproducibility beyond unit tests |

**Limitations:** The demonstration uses synthetic, historical data and a heuristic 50-trial subset. Offline CI does not validate live Gemini inference, external cloud availability, clinical correctness or current enrollment status. Results must be reviewed rather than treated as medical recommendations.

## 7. Implementation and reproduction

```text
services/trial_ingestion/       Clinical trial ingestion and processed trial records
services/patient_processing/    Synthea patient normalization
services/rag_workflow/          Data store, retrieval, assessment, job queue/worker, API and tests
services/frontend/              UI, API adapter, JavaScript unit and browser tests
cloud/                          Vertex pipeline, training and release tools
docker/                         Service images and locked dependencies
scripts/ms4/                    Coverage, Chroma persistence and index-switch checks
docs/ms4/                       Design, testing and infrastructure documentation
```

From the repository root, run `make up` and open `http://localhost:8080` for the credential-free offline demo. `make down` stops services while preserving the Chroma and Redis volumes. For test evidence and commands, see [Test Documentation](TEST_DOCUMENTATION.md); for dependency, runtime and live-mode instructions, see [Infrastructure](INFRASTRUCTURE.md) and the [project README](../../README.md).
