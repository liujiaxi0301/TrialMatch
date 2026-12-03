# MS5 technical validation

## Verified evidence

[GitHub Actions run 47084151895](https://github.com/liujiaxi0301/TrialMatch/actions/runs/47084151895)
passed all **5 CI jobs** on `yixiao/ms5-infra` for commit
`1a9f0b6e80799fc8d022033545980c0a55b99c7b`. The December 3 evidence below records
local tests and direct cloud execution. The main-branch automatic release workflow
is separate and has not been exercised.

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
pipeline, build source and image digests. Branch CI has passed; the MS5 changes
remain on `yixiao/ms5-infra`, so automatic deployment from `main` remains unverified.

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
lines in the December 3 report; most already have tests for other branches.

| Module | Functions with uncovered lines |
| --- | --- |
| `frontend/app.py` | `create_app`, `create_app.metadata`, `create_app.english_alias` |
| `rag_workflow/api.py` | `create_app`, `create_app.health` |
| `rag_workflow/cli.py` | `main` |
| `rag_workflow/config.py` | `Settings.for_retrieval`, `Settings.validate` |
| `rag_workflow/data.py` | `parse_date`, `validate_patient`, `complexity_flags`, `DataStore.manifest`, `DataStore.create_manifest` |
| `rag_workflow/embedding_providers.py` | `resolve_checkpoint`, `BioClinicalProvider._load`, `BioClinicalProvider.embed_many`, `BioClinicalProvider.close` |
| `rag_workflow/encoders.py` | `load_selection` |
| `rag_workflow/evidence_rules.py` | `history_terms`, `negative_history_rule`, `consent_rule`, `pregnancy_rule`, `dose_time`, `medication_window_rule` |
| `rag_workflow/index.py` | `VectorIndex.fragments`, `VectorIndex.verify`, `VectorIndex.build`, `VectorIndex.restore` |
| `rag_workflow/index_switching.py` | `smoke_check`, `switch_encoder`, `selection_status` |
| `rag_workflow/index_versions.py` | `read_records` |
| `rag_workflow/judge.py` | `evidence_guard`, `validate_judgments`, `judge_batch`, `explain_trial` |
| `rag_workflow/observability.py` | `RequestLoggingMiddleware.__call__` |
| `rag_workflow/providers.py` | `GeminiProvider.__init__`, `GeminiProvider._call`, `GeminiProvider.embed`, `GeminiProvider.generate`, `GeminiProvider.generate.request` |
| `rag_workflow/readiness.py` | `ReadinessProbe.check` |
| `rag_workflow/refinements.py` | `diabetes_duration_rule`, `smoking_status_rule`, `refined_evidence_rule` |
| `rag_workflow/retrieve.py` | `patient_query`, `ContextSelector.select`, `Retriever.query_text` |
| `rag_workflow/rules.py` | `numeric_rule`, `parse_measurement`, `evaluate_measurement` |
| `rag_workflow/verify_grounding.py` | `RecordingProvider.__init__`, `RecordingProvider.generate`, `fixed_trial`, `main` |
| `rag_workflow/workflow.py` | `ScreeningWorkflow.screen`, `screen_patient` |

The main gaps are CLI/report entry points, model download/device paths, external
SDK calls and selected error branches. Cloud IAM, GPU kernels, GKE provisioning and
Gemini service behavior also need live checks; Python line coverage cannot verify
them. Exact missing line numbers are available in the CI coverage HTML report.

See [test strategy and tools](../ms4/TEST_DOCUMENTATION.md) for the retained
application test matrix and [deployment instructions](DEPLOYMENT.md) for cloud commands.
