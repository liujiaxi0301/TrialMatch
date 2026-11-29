# Second quality iteration

Baseline: published commit `8a894469a5f0eccb3ddfdf838fbed769fc0b953e`.
Its valid-input predictions match the first comparison's refined policy. Preserve
that archive unchanged. This iteration follows inspection of the remaining 20
reference-answerable UNKNOWN cases; it is development on a known benchmark,
not an unseen test. Labels and source patient/trial files remain unchanged.

Before new live predictions, freeze source and input hashes. Changes are bounded:
expand patient-evidence search terms and preserve BP components; compare explicit
renal thresholds in matching units; check confirmed diagnosis dates; interpret
an explicit latest smoking-status category for unwindowed wording. An explicit
failed HbA1c clause can reject the conjunction without inferring severity.
Do not infer pregnancy from gender, adherence from an order, missing units, CKD
stages, unspecified BP logic, or later smoking abstinence from an older record.

The eGFR unit spelling map is limited to the supplied `mL/min/{1.73_m2}` and
`mL/min/1.73m2` forms. It is not a general UCUM conversion. Type-2 code 44054006
is documented by [HL7](https://www.hl7.org/fhir/us/registry-protocols/2023May/ValueSet-DiabetesMellitus.html).
Annotations are described in the [UCUM specification](https://ucum.org/ucum).

Acceptance: preserve the prior topic-retrieval improvement; reduce unnecessary
UNKNOWN against the previous refined policy without increasing wrong or
reference-UNKNOWN-to-definite judgments. Make two fresh Vertex repetitions on
all 115 criteria. Compare with both frozen previous repetitions and identify
the time-separated baseline. Record generation calls/cache hits and inference errors.
Measure source-fact context recall separately; citation presence is not semantic proof.

Broaden live HTTP checks to all 25 patients, five fixed question topics rotated
by sorted patient ID, both encoders, top_k=1 (50 requests). Record HTTP status,
completion, latency, cache use, and patient/trial/criterion/evidence consistency.
These unlabeled requests assess operation and traceability, not model accuracy.
Existing offline tests exercise failure responses, cancellation, timeout and
index rollback. Keep each evidence archive tied to its source hashes. Do not
tune again after reviewing this iteration's scores.

Revision 2: the first 50-request HTTP batch exposed one model response that called
absence of evidence NOT_MET without citations, even after a generic repair prompt.
The application correctly kept that criterion UNKNOWN and returned PARTIAL. Preserve
this first attempt under source commit `0c153c2`. Give the existing single retry
the invalid prior judgment and its exact validation error; do not add calls, relax
evidence checks, or hide persistent failures. This is an output-validation fix,
not a response to reference labels. Freeze again, repeat the fresh paired criterion
checks and all 50 HTTP requests. The HTTP rerun may reuse model caches; record cache
use separately from the initial live batch and do not call it a latency improvement.
