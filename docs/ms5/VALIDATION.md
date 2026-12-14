# MS5 technical validation

## Asynchronous screening update — December 5

The updated application is deployed to GKE at [the public URL](http://8.233.3.109).
Gemini and fine-tuned retrieval both passed the asynchronous job lifecycle and
cancellation checks through the public Gateway and a Kubernetes port-forward.
Submission returned HTTP 202 in about 0.2 seconds during the initial live checks;
the completed screenings took 41 and 62 seconds respectively, while health
requests remained responsive. Cancellation reached `cancelled` without a result.
[Job IDs, timings, image digests and test evidence](evidence/async-screening.json).

Local checks passed: **230 Python API/backend tests**, **27 JavaScript unit tests**,
**15 browser tests**, **16 cloud-task tests** and **9 deployment checks**. Backend/API
coverage is **89.58%** (2,209/2,466 lines). Two real API processes shared Redis jobs;
a running job cancelled from the other API stopped its worker child process.
Five Mermaid diagrams parsed successfully. The worker restores its index manifests
before accepting jobs, and deployment drains old API pods before updating the UI.

The December 5 checks used the working tree recorded in the evidence file; image
tags include its content fingerprint. These results were gathered from
`yixiao/ms5-infra`; [its GitHub Actions history](https://github.com/liujiaxi0301/TrialMatch/actions?query=branch%3Ayixiao%2Fms5-infra)
records later branch checks. At the time of this validation, MS5 had not
been merged into `main`, and automatic main-branch deployment had not been
verified. This is a dated record, not a statement about later submissions.

## Verified evidence

A [December 8 development-branch CI run](https://github.com/liujiaxi0301/TrialMatch/actions/runs/48137380707)
passed all **5 CI jobs** for commit `3e00e811`.

An earlier [December 3 CI run](https://github.com/liujiaxi0301/TrialMatch/actions/runs/47084151895)
also passed all five jobs for commit `1a9f0b6e80799fc8d022033545980c0a55b99c7b`.
The detailed December 3 checks below are retained as historical evidence.
Neither branch CI run verifies the separate automatic `main` release workflow.

| Check | Observed outcome |
| --- | --- |
| API/backend Python tests | 211 backend tests and 4 frontend API-adapter tests passed: **215 passed, 0 skipped, 0 failed**. |
| Backend/API line coverage | 2,020 of 2,248 lines covered: **89.86%**, above the 70% gate. |
| Frontend JavaScript | 18 unit tests passed; ESLint and format checks passed. |
| Browser integration | 15 Playwright tests passed against this branch's local frontend and API. |
| ML runtime containers | 22 trainer tests passed in Cloud Build; 17 retrieval runtime tests passed locally. |
| Pipeline, patient processing and evaluation regressions | 163 tests passed; 3 tensor-runtime tests are handled by the separate retrieval environment. |
| Kubernetes scaling | API replicas changed **1 → 2 → 1**, with each target ready; [actual command output](evidence/scaling.txt). |
| Deployed live API | Gemini and fine-tuned retrieval each passed 8 HTTP checks through a localhost Kubernetes port-forward; [responses and request IDs](evidence/http-checks.json). This checks the deployed application, not public Gateway reachability. |
| Public Gateway | The public webpage and screening requests through both Gemini and fine-tuned retrieval passed at `http://8.233.3.109`; [HTTP evidence](evidence/public-http.json). |
| Public browser acceptance | After the user manually accepted Chrome's HTTP-only site warning, patient selection, both retrieval options, criteria/evidence expansion and JSON response viewing passed. Both screenings returned `OK`; the fine-tuned checkpoint matched the approved MS5 model. [Checks and response IDs](evidence/browser-checks.json), [Gemini evidence view](evidence/browser-gemini-evidence.jpg), [fine-tuned results](evidence/browser-finetuned-result.jpg). |
| Deployment tooling | 6 deployment checks passed. |
| GitHub credentials | The repository Actions secret `GOOGLE_APPLICATION_CREDENTIALS` was saved successfully through the GitHub UI for the dedicated `trialmatch-ci` service account. The branch CI does not exercise this secret or the release workflow. |

The [December 3 Vertex pipeline](https://console.cloud.google.com/vertex-ai/locations/us-east1/pipelines/runs/trialmatch-data-pipeline-20261203070106?project=15733748057)
succeeded with the dedicated CI identity: raw fetch, preprocessing, data validation,
retrieval, T4 encoder training and model validation completed. The final checkpoint passed all
**9 release-gate checks**; see the [saved decision](evidence/model-decision.json).

| Internal validation metric | Frozen base encoder | Final epoch 3 |
| --- | ---: | ---: |
| Recall@10 | 0.2035 | **0.9006** |
| MRR@10 | 0.1299 | **0.5480** |
| Loss | 3.5077 | **1.0650** |

Both evaluations used the same **104 queries and 140-item candidate pool** from
held-out training trials. This is a within-run comparison with the frozen base
encoder, not the separate MS3 retrieval benchmark or a measure of clinical accuracy.
The gate also checked the metric floors, sample size, unchanged pool, no regression
and exclusion of the 50 retrieval benchmark trials from training.

The approved checkpoint was deployed to GKE, with its separate index
`22fde00df0176a026fbb`. The running API reported checkpoint
`306a2de096a0408e961a0e31c229eb222962a1e0bdcdcc6f5b05033d63307a7b` and a verified
index; the GCS active-release pointer matched the deployed candidate. Both retrieval
options passed their live HTTP checks and public Gateway requests after rollout.
Replica scaling **1 → 2 → 1** was repeated on this release. The
[release evidence](evidence/ml-release.json) ties these checks to the model,
pipeline, build source and image digests. This evidence is separate from
verification of an automatic deployment triggered by `main`.

## Automated checks

- API/backend: Python unit and integration tests, with a 70% line-coverage gate.
- Frontend: JavaScript unit tests, ESLint/formatting and Playwright against the actual
  frontend/API containers.
- Trial processing: parser/normalizer unit tests plus committed snapshot validation.
- Chroma: upstream database with no project-owned Python implementation; heartbeat,
  index restore/switch/rollback and container recreation verify its integration.
- ML containers: workflow, trainer and retrieval tests execute in their own locked
  container environments. GPU training itself requires a Vertex run.
- Deployment: manifest rendering, digest enforcement, hashed model configuration,
  shell checks and Kubernetes resource rendering.
- Release gate: reject poor/non-finite metrics, a changed validation pool, insufficient
  validation queries, regressions and a failed final epoch.

```bash
make ci
bash deployment/docker-shell.sh bash deployment/scripts/check.sh
bash scripts/ms4/check_coverage.sh
# After obtaining GKE credentials in the deployment container:
bash deployment/docker-shell.sh bash deployment/scripts/verify.sh
```

Reports retain `artifacts/ms4/` paths for compatibility with the shared coverage
script. CI uploads coverage XML/HTML, test reports and browser evidence. The
selected MS5 deployment evidence above is retained in `docs/ms5/evidence/`.

## Coverage gaps

Coverage includes all Python source in `services/rag_workflow/` and
`services/frontend/`, excluding tests. It does not measure clinical accuracy or the
fraction of possible scenarios tested. The following functions contain uncovered
lines in the December 5 local report; most already have tests for other branches.

| Module | Functions with uncovered lines |
| --- | --- |
| `frontend/app.py` | `create_app.english_alias`, `create_app.metadata` |
| `rag_workflow/api.py` | `create_app.health`, `create_app.submit_screen` |
| `rag_workflow/cli.py` | `main`, `module entry point` |
| `rag_workflow/config.py` | `Settings.for_retrieval`, `Settings.validate` |
| `rag_workflow/data.py` | `DataStore.create_manifest`, `DataStore.manifest`, `complexity_flags`, `parse_date`, `validate_patient` |
| `rag_workflow/embedding_providers.py` | `BioClinicalProvider._load`, `BioClinicalProvider.close`, `BioClinicalProvider.embed_many`, `resolve_checkpoint` |
| `rag_workflow/encoders.py` | `load_selection` |
| `rag_workflow/evidence_rules.py` | `consent_rule`, `dose_time`, `history_terms`, `medication_window_rule`, `negative_history_rule`, `pregnancy_rule` |
| `rag_workflow/index.py` | `VectorIndex.build`, `VectorIndex.fragments`, `VectorIndex.restore`, `VectorIndex.verify` |
| `rag_workflow/index_switching.py` | `smoke_check`, `switch_encoder` |
| `rag_workflow/index_versions.py` | `read_records` |
| `rag_workflow/jobs.py` | `JobStore.claim`, `JobStore.transition` |
| `rag_workflow/judge.py` | `evidence_guard`, `explain_trial`, `judge_batch`, `validate_judgments` |
| `rag_workflow/observability.py` | `RequestLoggingMiddleware.__call__` |
| `rag_workflow/providers.py` | `GeminiProvider.__init__`, `GeminiProvider._call`, `GeminiProvider.embed`, `GeminiProvider.generate`, `GeminiProvider.generate.request` |
| `rag_workflow/readiness.py` | `ReadinessProbe.check` |
| `rag_workflow/refinements.py` | `diabetes_duration_rule`, `refined_evidence_rule`, `smoking_status_rule` |
| `rag_workflow/retrieve.py` | `ContextSelector.select`, `Retriever.query_text`, `patient_query` |
| `rag_workflow/rules.py` | `evaluate_measurement`, `numeric_rule`, `parse_measurement` |
| `rag_workflow/verify_grounding.py` | `RecordingProvider.__init__`, `RecordingProvider.generate`, `fixed_trial`, `main`, `module entry point` |
| `rag_workflow/worker.py` | `main`, `main.stop`, `module entry point`, `process_job` |
| `rag_workflow/workflow.py` | `ScreeningWorkflow.screen`, `screen_patient` |

The main gaps are CLI/report entry points, model download/device paths, external
SDK calls and selected error branches. Cloud IAM, GPU kernels, GKE provisioning and
Gemini service behavior also need live checks; Python line coverage cannot verify
them. The worker loop and process shutdown are also exercised by the real-container
checks, outside Python coverage instrumentation. Exact missing line numbers are
available in the generated coverage HTML report; CI publishes that report after a push.

See [test strategy and tools](../ms4/TEST_DOCUMENTATION.md) for the retained
application test matrix and [deployment instructions](DEPLOYMENT.md) for cloud commands.
