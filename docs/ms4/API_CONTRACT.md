# API contract

The local browser entry point is `http://localhost:8080`; Nginx proxies requests
to FastAPI. Direct API access is `http://localhost:8081`. `/docs` and
`/openapi.json` expose the generated schema.

## Endpoints

| Method and path | Input | Output |
| --- | --- | --- |
| `GET /health` | None | Mode and available patient/trial counts; checks data, not model access. |
| `GET /metadata` | None | Synthetic-data flag, source hashes, counts and reference dates. |
| `GET /patients` | None | Patient IDs and demographic summaries. |
| `GET /patients/{patient_id}` | Built-in patient ID | Normalized patient information; unknown ID returns 404. |
| `GET /ready` | Optional `retrieval_model=gemini` or `finetuned` | Data/index checks; 200 when ready, 503 otherwise. No inference call. |
| `POST /screen/jobs` | Screening request below | 202 with a `ScreenJob` and a `Location` header for polling. |
| `GET /screen/jobs/{job_id}` | Job ID | Current `ScreenJob`; 404 if unknown or expired. |
| `POST /screen/jobs/{job_id}/cancel` | Job ID, no body | 202 while cancellation is pending; otherwise 200 with the current job. |
| `POST /screen` | Screening request below | Deprecated synchronous compatibility route for existing CLI/integration clients. |

## Screening request

```json
{
  "patient_id": "060e72d3-912e-55cd-0c92-5faa6cb7a6db",
  "question": "Find trials about blood pressure management in type 2 diabetes.",
  "top_k": 3,
  "retrieval_model": "gemini"
}
```

- Supply exactly one of `patient_id` or `patient`. Inline `patient` must follow
  [patient schema 0.3](../../services/patient_processing/SCHEMA.md), not raw FHIR.
- `question` is a nonblank string of at most 2,000 characters.
- `top_k` is 1–5, default 3. It is a maximum candidate count.
- `retrieval_model` accepts `gemini`, `finetuned`, null or omission. Explicit model
  selection requires live mode. Omission follows server settings.
- Unknown top-level fields and invalid input return HTTP 422.

Gemini and the trained encoder both retain Gemini for assessment. The trained
option resolves the active checkpoint for the current Chroma backend. Job submission
pins the encoder settings and source-file hashes. A later model switch applies to
new submissions; the worker rejects a source-data mismatch.

## Asynchronous screening

The browser submits a job, then polls its status once per second. Redis holds the
queue and job state shared by API replicas; a separate worker performs screening.
The initial response is:

```json
{
  "job_id": "b8a2f1ec806e42aba9e8da79779db553",
  "status": "queued",
  "result": null,
  "error": null
}
```

| Field | Meaning |
| --- | --- |
| `job_id` | Shared job identity, readable through any API replica. |
| `status` | `queued`, `running`, `cancelling`, `succeeded`, `failed` or `cancelled`. |
| `result` | `ScreenResponse` below, or null. A failed screening can retain a partial/error response. |
| `error` | Null or `{code, message, status_code}` describing failure. |

`GET` returns HTTP 200 for an existing job, including a failed job. Check `status`
first, then `result.result_status` and `result.errors`. `succeeded` means execution
completed; it can contain `PARTIAL` or `NO_CANDIDATES`, not just `OK`.

| Condition | Job API behavior |
| --- | --- |
| Invalid input, model selector or job ID format | HTTP 422. |
| Unknown patient | HTTP 404 at submission. |
| Redis or a worker is unavailable | HTTP 503 with `QUEUE_UNAVAILABLE` or `WORKER_UNAVAILABLE`. |
| Missing screening data/model at submission | HTTP 503 with `SCREENING_UNAVAILABLE`. |
| Queue wait or execution exceeds its 300-second limit | Job becomes `failed`, with `JOB_TIMEOUT` and `error.status_code=504`. |
| Screening cannot complete | Job becomes `failed` with a safe error code/message; this is not a patient assessment. |
| Job is unknown or its retained state has expired | HTTP 404. |

Cancellation removes a queued job. For a running job, the API first reports
`cancelling`; the worker terminates its screening process before confirming
`cancelled`. A Gemini request already sent to Google cannot be recalled. Cancelling
an already terminal job returns its existing state and does not erase its result.
The UI waits for the server's terminal state rather than treating a stopped browser
request as proof of cancellation.

Queue wait and execution each have a 300-second limit. Terminal results and errors
remain in Redis for one hour. A job orphaned by a worker failure is marked timed out
on a later status read after its deadline; jobs are not automatically resubmitted.
Provider-level bounded retries remain part of screening.

## Screening result

| Field | Meaning |
| --- | --- |
| `run_id`, `patient_id`, `question` | Request/result identity. |
| `mode`, `result_status` | Execution mode and `OK`, `PARTIAL`, `ERROR` or `NO_CANDIDATES`. |
| `candidate_trials[]` | Trial IDs, titles, screening status, retrieval scores and source links. |
| `criteria_assessments[]` within each trial | Original criterion, `MET` / `NOT_MET` / `UNKNOWN`, reason, evidence IDs and missing information. |
| `evidence` within each trial | Patient facts referenced by the assessments. |
| `assessment_coverage` | Total, known, unknown and barrier counts. |
| `provenance`, `metrics` | Source/model identity, timing and model-call counts. |
| `warnings`, `errors` | Data limitations, inference problems and error codes. |

`MET` means the criterion is true. For an **exclusion** criterion it is a barrier;
`NOT_MET` means false. `UNKNOWN` is unresolved, not a negative decision.
Trial statuses are `SCREENING_BARRIER`, `NEEDS_MORE_INFORMATION` and
`POTENTIAL_MATCH_FOR_REVIEW`. All require human review. `match_score` is a fraction
of satisfied criteria, not a probability of eligibility.

## Compatibility route and readiness

The deprecated `POST /screen` waits for the complete `ScreenResponse`. Existing
CLI and integration clients retain the following behavior; the browser no longer
calls this route. It does not provide the job API's cancellation or execution deadline.

| Condition | HTTP / response |
| --- | --- |
| Invalid input or model selector | 422, validation details. |
| Unknown patient with a valid configuration | 404. |
| Missing data/manifest | 503, `detail.code=ARTIFACT_UNAVAILABLE`. |
| Corrupt active-encoder selection | 503, `detail.code=ENCODER_SELECTION_INVALID`. |
| Missing, corrupt or unavailable index | 503 with `result_status=ERROR` and `errors[]` if caught inside the workflow. |
| Some assessments or the explanation fail | 200 with `result_status=PARTIAL`, preserved assessments and `errors[]`. |
| No retrieved candidates, without dependency errors | 200 with `result_status=NO_CANDIDATES`. |

An uncaught backend `TimeoutError` returns 504 with `SCREENING_TIMEOUT`.
Provider timeout failures caught inside the workflow follow the dependency/partial
response rules above. See the [job sequence and timeout boundaries](APPLICATION_DESIGN.md#4-screening-request-sequence).

Consumers must check `result_status` and `errors`, not only HTTP 200. Dependencies
never masquerade as an unknown patient or invalid clinical input. Error details
omit raw credentials, provider payloads and internal parser messages.

Every readiness request resolves the current encoder. A changed selection or an
observed rollback replaces its cached probe; stable settings retain a 30-second
report cache. Corrupt selections return `ready=false`,
`checks.encoder_selection.code=ENCODER_SELECTION_INVALID` and a zero cache TTL.
Readiness does not establish model permissions or inference availability.

## Implementation and tests

- [HTTP adapter](../../services/rag_workflow/api.py),
  [workflow](../../services/rag_workflow/workflow.py),
  [schemas](../../services/rag_workflow/schemas.py),
  [job store](../../services/rag_workflow/jobs.py) and
  [worker](../../services/rag_workflow/worker.py).
- `test_jobs.py`: shared job state, execution, cancellation, deadlines and failures.
- `test_api_dependency_failures.py`: index failures, malformed query hits,
  provider/assessment failures and preserved input error semantics.
- `test_api_model_selection.py`: default and explicit model choices, index
  isolation and no silent fallback.
- `test_api_selection_lifecycle.py`: switch/rollback, corrupt record recovery,
  selection during a request and matching completion logs.

`make coverage` discovers these tests automatically. They use the actual API,
workflow and local Chroma with deterministic model adapters. Live quality
measurements are documented separately; passing these tests is not evidence of
model accuracy.
