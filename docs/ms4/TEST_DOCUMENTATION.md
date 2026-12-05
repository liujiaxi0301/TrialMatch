# TrialMatch — Test Documentation

**Team:** Orange Chicken  
**Milestone:** MS4  
**MS4 baseline:** December 1, 2026. The dated results below are historical. Runtime
and reproduction instructions include the current asynchronous implementation;
[MS5 validation](../ms5/VALIDATION.md) records current results and deployment status.

## 1. Testing approach

TrialMatch uses automated tests at the component, API, system, and browser levels. The checks focus on reproducible screening, input integrity, evidence traceability, error handling, and a working browser-to-backend path. The application uses synthetic patient records and historical trial data; passing software tests does not establish clinical eligibility or model accuracy.

| Layer | Coverage | Tools and location |
| --- | --- | --- |
| Component | Evidence rules, retrieval, assessment aggregation, embedding interfaces, index snapshots | `pytest` / `unittest`; `services/rag_workflow/tests/` |
| Frontend unit | Request retries/errors, evidence rendering, patient selection and review state | Node `node:test` + jsdom; `services/frontend/unit/` |
| API integration | Request validation, HTTP errors, readiness, offline screening, job state and returned evidence | FastAPI `TestClient`; `services/rag_workflow/tests/`, `services/frontend/tests/` |
| Data/component | Invalid source records and identifier integrity | `test_ms4_system_validation.py` |
| Workflow integration | Multi-patient screening and evidence provenance without HTTP | `test_ms4_provenance.py` |
| System | Real Chroma persistence/switching and HTTP jobs through Redis/worker | `make system-test`, `make async-test` |
| Browser E2E | Real Chromium → Nginx → FastAPI screening, evidence inspection and input errors | Playwright; `services/frontend/e2e/` |
| CI regression | Container startup, Ruff/ESLint/format, JS unit tests, Python coverage, pipeline checks and retrieval runtime | `.github/workflows/pipeline-checks.yml` |

The current Python coverage gate is **70%** (`COVERAGE_MIN=70`), raised from the
MS4 baseline of 50%. Any test failure or coverage below the configured threshold fails
the check.

## 2. Test matrix

The matrix records the December 1 MS4 baseline. A row denotes a **test area**, not a separate test count.

| Level / area | Acceptance condition | Automated test or command | Result |
| --- | --- | --- | --- |
| Unit — screening rules | Criteria with supported evidence are assessed consistently; unsupported information remains `UNKNOWN` | `test_evidence_rules.py`, `test_evidence_support.py` | Passed |
| Unit — retrieval and index | Embedding interfaces, snapshot identities, checksums and restoration reject incompatible or corrupted data | `test_embedding_providers.py`, `test_index_versions.py` | Passed |
| Unit — patient processing | FHIR normalization preserves source links and handles reference dates, missing values and unresolved medications | `services/patient_processing/tests/test_process_patients.py` | 6 passed |
| Unit — retrieval metrics | Known ranks, duplicate fragments, empty labels and rank-fusion ties produce the expected metrics | `evaluation/retrieval/test_benchmark.py` | 3 passed |
| Unit — frontend JavaScript | Requests retry only when appropriate; rendered evidence stays text; stale selections/reviews cannot overwrite another session | `services/frontend/unit/`, `make frontend-unit` | 18 passed |
| Static checks — JavaScript | Frontend source and unit/browser tests pass ESLint's recommended correctness rules with no warnings | `make lint` | Passed |
| Integration — API | Invalid inputs, missing patients, dependency failures and readiness states produce appropriate HTTP responses | `test_api_operations.py`, `test_application.py` | Passed |
| Integration — screening | Offline retrieval returns criterion assessments and consistent status/response fields | `test_workflow.py`, `test_grounding_case.py` | Passed |
| Component — source integrity | Duplicate trial/patient/criterion IDs and orphan criteria are rejected | `test_ms4_system_validation.py` (SV-01) | Passed |
| Workflow integration — provenance | Selected patient, trial, criterion and evidence references agree with the source records | `test_ms4_provenance.py` (SV-02) | Passed |
| System — vector persistence | A Chroma test collection remains queryable after container recreation | `make system-test` | Passed |
| E2E — browser/API | Chromium screens patients, inspects evidence, edits/exports reviews and handles empty/error/cancel/timeout states | `services/frontend/e2e/` | 15 passed |
| Pipeline regression | Versioned data, pipeline regressions and frozen evaluations pass offline checks | Same test suites as the Actions `pipeline` job | Passed locally |
| Retrieval runtime | CPU retrieval and checkpoint interfaces pass without model-service calls | Same suite as the Actions `retrieval-runtime` job | Passed locally |

Index tests additionally cover failed builds, model/version isolation, rollback and
malformed selection records. API regressions verify that readiness follows a
switch/rollback without restarting and returns 503 for an invalid selection record.
The HTTP Chroma cycle is included in `make system-test`.

### System-validation cases

**SV-01 — Source-data integrity.** `test_ms4_system_validation.py` constructs temporary JSONL files and verifies that `DataStore` raises `ValueError` for four mutations: duplicate `trial_id`, duplicate `patient_id`, duplicate `criterion_id`, and a criterion referencing a nonexistent trial. All four `unittest.subTest` scenarios passed; pytest reports them as **one collected test**.

**SV-02 — Multi-patient provenance.** `test_ms4_provenance.py` screens the three manifest demo patients in offline mode with `top_k=2`. For each returned trial, it checks patient identity/reference date, source SHA-256 mapping, trial membership/snapshot date, the complete original criterion-ID set and criterion text/type, and evidence/context fact IDs belonging to that patient. All three patient scenarios passed; pytest reports them as **one collected test**. This is a six-result-position referential-integrity sample, not a clinical accuracy evaluation.

## 3. Historical MS4 execution and results

The integrated checks cover the frontend, screening API, index switching,
data preparation and evaluation tools. Local verification uses `make ci` plus
the pipeline and CPU retrieval suites from GitHub Actions.

| Check | Local result |
| --- | --- |
| Backend / frontend Python tests | 205 + 4 passed; 0 failures, 0 skipped |
| Combined Python statement coverage | **89.73%** (2009 / 2239); threshold 50% |
| Browser E2E through Nginx and FastAPI | **15 passed** |
| Frontend JavaScript unit tests | **18 passed**; no backend or browser required |
| Chroma persistence and HTTP index switching | Passed; failed switches preserved the active index and rollback made no encoder calls |
| Pipeline, frozen evaluation and patient-processing suites | 152 passed |
| CPU retrieval/checkpoint and retrieval utility suites | 17 passed |
| Build, lint, format and dependency-lock checks | Passed |

Coverage includes Python source in `services/rag_workflow/` and `services/frontend/`,
excluding tests. It does not measure browser JavaScript, cloud training code or model
quality. Test counts across the last two suites overlap in shared retrieval tests;
they are not an additive repository-wide count.

In that baseline, JavaScript units are separate from the 209 Python tests and the 15 browser tests.
They execute the shipped `app.js` and `review.js` in jsdom, with mocked HTTP
responses and retry timers. They check HTML escaping, inclusion/exclusion status,
source URL validation, missing evidence, retry limits, no POST or cancelled-request
retries, malformed responses, control readiness, patient filtering/selection races,
required review reasons, source immutability, trial identity, restore history and
session reset. ESLint checks all four static JS files plus unit/browser test code;
Prettier remains the separate formatting check.

The repository audit also verified offline startup and all 15 browser tests from
a clean source archive with no `.env`, credentials or existing Docker volume.
The then-current standalone image served the UI/API and completed offline screening with
networking disabled and only input-data mounts; no source code was mounted.
All 25 valid patient inputs passed validation without modification. Fifteen
malformed-input scenarios now return 422, including invalid coding entries,
fact IDs, observation values and periods. Both training-pair generators were
tested to keep negative trials in the positive example's split; the historical
model and validation limitations are documented in [Training](../training/README.md).

The latest frontend checks reproduce and fix two user-flow failures: a valid
kidney-function question rejected by a keyword filter, and a failed patient read
without a retry button. Both regressions failed before the fixes and passed after
them. The full local `make ci` sequence passed in a separate clean source copy.
These local results do not imply a new GitHub Actions run or cloud deployment.

Reports are generated under ignored `artifacts/ms4/`; CI uploads them as
`ms4-application-reports`. For remote verification, open
[MS4 submission Actions runs](https://github.com/liujiaxi0301/TrialMatch/actions?query=branch%3Amilestone4)
and select the run matching the commit being reviewed. The `application`, `pipeline`
and `retrieval-runtime` jobs must all pass. Application builds are conditional on
component image hashes; component checks and the full integration suite always run.
Cache-scope verification checks every runtime/test Dockerfile `COPY` input.
Simulated edits to retrieval, frontend assets/tests, the API adapter, dependency
locks and Compose configuration invalidate the expected image groups; documentation
edits leave the image keys unchanged. Patient-processing and retrieval-metric
tests have separate steps with counts in the logs. This MS4 CI did not redeploy the cloud app.

In the matching Actions run, scroll to **Artifacts**, download
`ms4-application-reports`, extract it and open `coverage_html/index.html` for missing
lines or `coverage.txt` for the summary. Retention is 14 days. Current MS5 CI adds
deployment checks and a workflow/retrieval/trainer container matrix; its results
are linked from [MS5 validation](../ms5/VALIDATION.md).

### Local live demo and quality checks

The final live HTTP batch covers **all 25 patients**, five rotated question topics
and both encoders: **50/50 completed**, with zero identity/citation errors. The first
attempt was 49/50; an uncited model judgment was correctly rejected as UNKNOWN/PARTIAL.
Adding its specific validation error to the existing single repair prompt resolved
that case. Both attempts remain in the [quality evidence](../../evaluation/ms4/README.md#latest-follow-up).
The first batch made 159 generation requests; the final rerun made 12 and reused
caches. It does not demonstrate a latency improvement. Two separate fresh criterion
repetitions made 44 model calls with zero cache hits and measured 20 → 14 unnecessary
UNKNOWN, with no added definite-answer errors.

Earlier on **November 29, 2026**, Chromium exercised all eight benchmark questions for
seven patients through both retrieval choices: **16/16 browser requests completed**.
The path was Chromium → Nginx → FastAPI → Chroma/model adapters. Screenshots and
exported JSON agree on patient, selected encoder, trial and source run. No browser
JavaScript errors occurred. These browser requests reused model responses cached
by the preceding live integration batch; they did not make new generation calls.
Two additional browser requests used new question wording and made three fresh
generation calls each, with zero cache hits. Both returned `OK`; browser latency
was 8.126 seconds for Gemini retrieval and 16.808 seconds for the trained encoder.

The separate quality comparison makes two fresh Vertex inference repetitions per
policy on 115 fixed criteria. It measures retrieval relevance, unnecessary UNKNOWN,
wrong definite judgments and inference failures, independently of software coverage.
See the [before/after report and evidence](../../evaluation/ms4/README.md).

C's 30 integration tests now run in the existing coverage job. They cover dependency
errors, model selection and encoder switch/rollback during requests. New synthetic
regressions additionally cover strict age/lab wording and preserving valid sibling
judgments when one model output is invalid.

![Local live screening with Gemini retrieval](images/ms4-live-gemini.jpg)

![Local live screening with the trained BioClinical encoder](images/ms4-live-finetuned.jpg)

The screenshots were retaken in Chrome on **December 1, 2026**, using the same two
demo questions as the earlier browser check for patient `56cfe6a5…`. The screenshots
focus on the results; open each image at full size to read the details. This refresh
does not repeat the fresh-call measurements recorded on November 29.
Gemini retrieves `NCT04432025` (2 known, 8 UNKNOWN); the trained encoder retrieves
`NCT03821636` (2 known, 9 UNKNOWN, including one screening barrier). The questions
differ, so these screenshots demonstrate operation, not a controlled model comparison.
Browser verification is included in the quality evidence archive; local debug
output remains ignored.

### Current CI verification path

```mermaid
flowchart TD
    trigger[Push or pull request] --> checks[GitHub Actions]
    checks --> app[Application]
    checks --> ml[Workflow, retrieval and trainer containers]
    checks --> deployment[Deployment checks]
    app --> images[Build changed image groups or load exact cached images]
    images --> quality[Component checks, Ruff/ESLint, JS units and Python coverage]
    quality --> services[Start offline services]
    services --> persistence[Verify Chroma persistence]
    persistence --> jobs[Verify HTTP jobs through Redis and worker]
    jobs --> browser[Run Playwright E2E]
    browser --> reports[Upload test reports]
    ml --> regression[Data, evaluation, training and retrieval checks]
```

## 4. Reproduction

**Requirements:** Docker with Compose v2 and `make`. Local `make ci` additionally requires `uv`. Offline tests do not require Google Cloud credentials; the initial image build requires network access.

From the repository root:

```bash
make coverage      # Python tests, coverage report and 70% gate
make frontend-unit # Independent JavaScript unit tests
make lint          # Python/JavaScript lint and configuration checks
make up            # Start the offline application at localhost:8080
make system-test   # Test Chroma persistence across restart
make async-test    # Real HTTP job lifecycle, cancellation and health responsiveness
make e2e           # Chromium browser-to-API tests
make down          # Stop services and preserve Chroma/Redis volumes
```

Use `make format-check` for formatting, or `make ci` for the broader build, pre-commit, startup, persistence, async jobs and browser sequence. Reports are written to `artifacts/ms4/` (`coverage.txt`, `coverage.xml`, `coverage_html/`, Python JUnit results and `frontend-unit.xml`). CI runs the JavaScript units before starting backend services and uploads their report even if a test fails. See [Infrastructure](INFRASTRUCTURE.md) for service configuration and troubleshooting.

To run the standalone patient-processing and retrieval-metric tests with their CI
environments, install `uv` and run:

```bash
uv run --project docker/workflow --locked python -m pytest -ra --import-mode=importlib services/patient_processing/tests
uv run --project docker/retrieval --locked python -m pytest -ra --import-mode=importlib evaluation/retrieval/test_benchmark.py
```

A manual smoke check follows the same user journey: select a synthetic patient, enter a type 2 diabetes screening question, submit screening, wait through queued/running states, expand criterion/evidence details, and inspect the response JSON. Cancel a pending task and wait for its confirmed terminal state. An empty question should display a validation message without submitting a screening request.

## 5. Scope and limitations

The current suite includes `test_jobs.py` for shared job state, cancellation,
deadlines and worker errors; frontend units exercise submission, polling and
cancel races. `make async-test` calls `scripts/ms5/check_jobs.py` against the actual
frontend/API, Redis and worker, and writes `artifacts/ms4/async-jobs.json`. It checks
completion, health responsiveness and cancellation protocol; an already-completed
job may legitimately win the cancel race.

The December 5 local recheck passed **230 Python tests** (226 backend + 4 adapter,
0 skipped/failed), **27 JavaScript units**, **15 browser tests** and **9 deployment
checks**. Python line coverage was **89.58%** (2,209/2,466). These are local results,
not a claim that a new remote CI run passed. Current cloud evidence remains in
[MS5 validation](../ms5/VALIDATION.md).

Browser success and human-review cases call the real local job API and worker.
Controlled failure cases intercept `/screen/jobs`, status/cancel routes or patient
reads; they test UI behavior, not a real provider outage or process termination.
The backend worker tests and real-container job checks cover the server side.

- Automated browser tests exercise the **offline** application; they do not prove Gemini/Vertex permissions, live model responses or cloud deployment availability.
- The latest live HTTP checks cover 25 synthetic patients and both retrieval choices; the earlier browser batch covers seven patients, and the two fresh browser requests cover one patient and one candidate each. These checks do not establish clinical accuracy or cloud availability.
- The provenance test checks three synthetic patients and two returned trials per patient; the corruption test checks four defined mutations. Neither is exhaustive fuzzing or clinical validation.
- The dataset consists of synthetic patients dated **2021-11-30** and trial snapshots dated **2026-10-11**. Screening results require human review and are not current enrollment decisions.
- `UNKNOWN` means insufficient support, not a negative criterion assessment; match scores are not enrollment probabilities.

Repeat these commands after subsequent integration changes; old reports do not verify new code.
