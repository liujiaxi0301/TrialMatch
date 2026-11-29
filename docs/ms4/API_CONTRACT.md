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
| `POST /screen` | Screening request below | Ranked trials, criterion assessments, evidence and warnings. |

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
option resolves the active checkpoint for the current Chroma backend. The HTTP
adapter resolves it once per request and shares that selection with screening and
logging; a concurrent switch affects subsequent requests.

## Response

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

## Failure and readiness behavior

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
response rules above. The browser has a five-minute wait limit; cancellation does
not guarantee backend cancellation. [Call sequence and timeout boundaries](APPLICATION_DESIGN.md#4-screening-request-sequence).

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
  [schemas](../../services/rag_workflow/schemas.py).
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
