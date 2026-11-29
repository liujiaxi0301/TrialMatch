# Screening quality comparison

This comparison checks the three MS3 follow-ups: more relevant retrieval, fewer
unnecessary `UNKNOWN` judgments, and broader testing of answers, evidence and
failures. Software test coverage is a separate measure.

## Latest follow-up

The second iteration improves patient-evidence selection and bounded numeric/date
checks. It keeps the first iteration's trial rankings unchanged. On the 33 criteria
with definite reference answers, mean recall of reference-cited facts in the model
context rises from **73.64% to 88.79%**. This measures fact selection, not whether
every reference judgment is clinically sound.

Two fresh Vertex repetitions on the same 115 criteria agree:

| Measure | Previous refined policy | Current policy |
| --- | ---: | ---: |
| Correct definite judgments | 13 | **19** |
| Unnecessary UNKNOWN against the frozen references | 20 | **14** |
| Wrong or reference-UNKNOWN-to-definite judgments | 0 | **0** |
| Inference-error criteria | 0 | **0** |
| Macro F1 | 0.66409 | **0.79430** |

This is a further **30% reduction** in unnecessary UNKNOWN, or **44%** relative
to the original 25. The current paired checks made **44 fresh generation calls,
zero cache hits**. The baseline is the earlier saved pair of repetitions, not a
simultaneous new run. These are known, non-clinician reference cases inspected
during development; no unseen-test or clinical-validation claim is made.

All **25 patients**, five rotated question topics and both encoders were tested
through the live HTTP API: **50/50 completed**, with zero patient/source/model/
criterion/evidence identity errors. The first attempt completed 49/50: one model
called missing evidence NOT_MET without citations. The API correctly abstained
and reported PARTIAL. Passing the prior invalid judgment and its exact validation
error into the existing single retry fixed that case; the call limit and evidence
checks are unchanged. Persistent malformed judgments still produce explicit errors.

The initial HTTP batch made 159 generation requests; median/max latency was
7.406/21.797 seconds. The final batch reused model caches and made 12 generation
requests (181 provider cache hits, including query embeddings). Its 0.272/5.231
second median/max is a warm-cache observation, **not a speed improvement estimate**.

The remaining 14 reference-answerable UNKNOWN cases are retained explicitly:

| Required clarification or evidence | Criteria |
| --- | ---: |
| Pregnancy/lactation conclusions based only on recorded male demographics | 4 |
| CKD stage, albuminuria definition or intended-use population rules | 3 |
| Meaning of currently prescribed therapy versus actual use | 1 |
| Definition of uncontrolled hypertension | 1 |
| Smoking absence after the date of the recorded assessment | 1 |
| Whether BP `>160/90` means either or both components | 1 |
| Missing units and ambiguous `HbA1>10` wording | 1 |
| Whether drug misuse establishes illicit drug use | 1 |
| Whether an education certificate establishes literacy | 1 |

These require clearer source criteria, patient evidence or an approved operational
definition. They are not silently relabeled or forced into definite judgments.
The individual criteria and reasons are included in
[followup_results.json](followup_results.json).

[Follow-up protocol](followup_protocol.md) and [runner](followup.py) describe the
fixed acceptance checks. [followup_evidence.zip](followup_evidence.zip) includes
initial/final predictions, HTTP responses, hashes, metrics and source versions;
it excludes model caches and debug logs. Initial source: `0c153c2`; final inference
source: `f841e82`. The original evidence below remains unchanged.

To repeat the follow-up with prepared live indexes and a running live API:

```bash
for stage in freeze retrieval eligibility http score; do
  docker compose run --rm --no-deps -T \
    -v "$PWD/evaluation:/app/evaluation:ro" rag-api \
    python -m evaluation.ms4.followup "$stage" \
    --output artifacts/ms4/followup-new
done
```

Choose a new output directory. Eligibility uses separate generation-cache directories
for each repetition; resuming an interrupted run retains that repetition's cache.
HTTP tests use the running app's cache and report its usage. Online stages incur
model usage. Extract the evidence archive and run only `score` on its `final/`
directory at the recorded source revision to re-score without model calls. Move
the extracted `metrics.json` aside first; the evaluator never overwrites results.

## First comparison: changes

- Search the requested topic instead of appending a long patient history. Patient
  facts remain available for criterion assessment. BM25, embeddings, Chroma
  collections, trained weights and reciprocal rank fusion are unchanged.
- Recognize complete equivalent age and HbA1c expressions, explicitly supplied
  alternative units and unrestricted demographic inclusion criteria. Unit,
  date, conflict and evidence checks remain; partial compound statements and
  missing history are not guessed.
- Preserve valid judgments when a sibling judgment is invalid. Retry only the
  invalid entries once, retaining the original two-call limit. Persistent errors
  remain explicit; foreign or duplicate criterion IDs still fail validation.

The application, direct Python callers and deployment script default to
`TRIALMATCH_SCREENING_POLICY=refined`. Set it to `legacy` to reproduce the earlier
behavior. No cloud deployment was performed for this comparison.

## Retrieval

Same 50 trials, eight questions and 182 frozen relevance labels. Q01–Q02 are
reported separately as development questions. The table uses Q03–Q08. No top-five
result lacks a reference label. Higher values are better.

| Retrieval | P@3 before → after | nDCG@5 before → after |
| --- | ---: | ---: |
| BM25 | 0.0556 → **0.5000** | 0.1033 → **0.6511** |
| BM25 + Gemini | 0.1111 → **0.3889** | 0.1226 → **0.5988** |
| BM25 + trained encoder | 0.0000 → **0.5556** | 0.1520 → **0.6200** |

P@3 measures the proportion of the first three trials labeled relevant. nDCG@5
also accounts for order and graded relevance, relative to the judged pool.
These questions and earlier reporting scores were already known: this is a
historical benchmark comparison, **not an unseen test or clinical validation**.
No model was retrained and no reference label was changed. General requests
without an explicit topic are outside this quality benchmark.

## Criterion judgments

Eight fixed patient–trial pairs contain 115 criteria: 33 have definite reference
judgments and 82 are legitimately unresolved. Both policies were tested twice with
`gemini-3.1-flash-lite` on Vertex AI, temperature 0, separate fresh generation caches,
identical source inputs and alternating execution order.
Both arms include C's dependency and encoder-selection fixes; `legacy` retains the
earlier search and judgment policy. The paired criterion evaluation made 105 fresh
generation calls, with no generation-cache hits.

| Measure, per 115 judgments | Before, both repetitions | After, both repetitions |
| --- | ---: | ---: |
| Correct definite judgments out of 33 | 8 | **13** |
| Unnecessary UNKNOWN out of 33 | 25 | **20** |
| Wrong opposite definite judgments | 0 | **0** |
| Definite answers where reference is UNKNOWN | 0 | **0** |
| Total UNKNOWN | 107 | **102** |
| Macro F1 on returned decision labels | 0.54956 | **0.66409** |

Unnecessary UNKNOWN fell **20%**, with no observed increase in definite-answer
errors. This is improvement, not resolution of all missing or unsupported evidence.
Twenty reference-answerable criteria still remain unresolved.

Inference failures are not successful abstentions. The two baseline repetitions
each had six affected criteria; the final policy had zero in both repetitions.
Decision-label agreement was 78.26% before and 82.61% after. Counting every
inference failure as wrong gives 76.52% before and 82.61% after in both repetitions.

A separate replay of the saved MS3 predictions isolates the rule changes from new
model output: correct definite judgments increase from 8 to 14, and unnecessary
UNKNOWN falls from 25 to 19, with zero added definite errors. This replay is **not**
the live improvement estimate; the live comparison above is primary.

References are non-clinician judgments on synthetic patients. Cases are purposive,
criteria within a trial are correlated, and the set has been inspected during
development. These results do not establish clinical accuracy or generalization.

## Broader application checks

The final candidate processed all eight questions for seven distinct patients
through both retrieval choices: **16/16 API calls completed**, with zero invalid
patient/criterion citation IDs. The actual API, workflow, Chroma and model providers
were exercised; TestClient supplied transport for this integration batch.

An earlier candidate completed 12/16 calls. Inspecting its failures exposed the
whole-batch validation problem; those measurements are retained in
[initial_attempt_metrics.json](initial_attempt_metrics.json). The correction was
based on invalid output handling, not altered eligibility labels or thresholds.

The final integration batch had median latency 0.262 seconds and maximum 1.459
seconds with warm model caches. A separate Chromium check submitted two new
questions, one per retrieval option: both completed with three fresh generation
calls and zero cache hits each, in 8.126 and 16.808 seconds from the browser.
These are observed timings, **not a speed comparison**.
Identifier checks establish traceability, not whether every
cited passage clinically proves a judgment. Independent synthetic tests cover age
boundaries, missing/wrong units, future/conflicting measurements, compound criteria,
no pregnancy inference from gender, invalid judgments and bounded retry behavior.

Browser-to-Nginx verification and the full local CI results are recorded in
[testing documentation](../../docs/ms4/TEST_DOCUMENTATION.md).

## Evidence and reproduction

The saved measurements correspond to source commit `90be70a`. Later changes restore
the API documentation title, validate nested patient fields and isolate negative
sampling for future training. Valid cohort inputs, serving model weights and
prediction rules are unchanged.
Re-score archived predictions at that revision to satisfy the exact source hashes.

- [results.json](results.json): all development/reporting metrics, both live
  repetitions, saved-prediction replay and API outcomes.
- [evidence.zip](evidence.zip): frozen source/input hashes, rankings, criterion
  predictions, call counts, API responses and browser verification. It excludes credentials,
  model caches and debug logs.
- [protocol.md](protocol.md): decisions recorded before scoring, including the
  malformed-output correction. [compare.py](compare.py) runs the comparison.

For a fresh comparison, prepare the live indexes with `make live`, then choose a
new output directory. From the repository root:

```bash
for stage in freeze retrieval replay eligibility e2e score; do
  docker compose run --rm --no-deps -T \
    -v "$PWD/evaluation:/app/evaluation:ro" rag-api \
    python -m evaluation.ms4.compare "$stage" \
    --output artifacts/ms4/quality-new
done
```

The eligibility stage makes two repetitions by default. Online stages incur model
usage; offline CI does not run them. Existing files are never overwritten. An
interrupted eligibility or API batch resumes only under unchanged source/input
hashes. Scoring reads labels after predictions have been saved and refuses to
silently score unjudged retrieval results as irrelevant.

To inspect and re-score saved predictions without model calls, extract the archive
into a new `artifacts/ms4/quality-review` directory and run only the `score` stage
against that directory. The same source/input hashes must match; historical artifacts
must not be relabeled as inference from changed code.
