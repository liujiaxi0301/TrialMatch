# Product demonstration

A curated, fictional patient for the six-minute product video. The application
performs real retrieval and screening; no response is prerecorded or forced.
This case is separate from the Synthea cohort and all evaluation benchmarks.

## Start locally

Start Docker and put your own Google credentials in `secrets/google-credentials.json`.
You need access to Vertex AI and the project's DVC and model buckets. From the
repository root, with Python 3 and Make installed, run

```bash
make demo
```

For a different filename in `secrets/`, set `DEMO_CREDENTIALS_FILE`. Open
http://localhost:18090. The patient, question and one-result selection are ready;
click **Run screening**. Both Gemini and Fine-tuned BioClinical retrieval work.
The trained option uses the existing November 10 MS3 checkpoint; no model is retrained.
First startup fetches the Gemini snapshot through DVC if missing and prepares
both indexes. Later starts reuse the local files.
`make demo-down` stops only this demo and retains its local state.

## Story to demonstrate

1. **Patient:** DEMO-001, a 56-year-old woman with documented type 2 diabetes
   since 2018. Her dated history explicitly denies heart failure and ischemic
   heart disease; absence of a record is not being treated as a negative finding.
2. **Question:** “Find studies on biomarkers that predict heart failure in people
   with type 2 diabetes.” The search still covers the original 50 trials.
3. **Result:** NCT04941794, an observational study of heart-failure biomarkers.
   The diagnosis and age requirements are met; neither history-based exclusion
   applies. All four source criteria have supporting facts. The status remains
   **Potential match · review required**, not confirmed enrollment eligibility.
4. **Evidence:** Expand the age or heart-failure row, compare the requirement
   with the dated patient fact, then open its original record.
5. **Human review:** Confirm the history assessment with a short reason and
   export the review. The original system judgment remains unchanged.

Both live retrieval options returned the same study with **4/4 supported criteria,
0 UNKNOWN and no request errors** during local verification on December 11, 2026.
This describes one deliberately complete fictional case, not benchmark accuracy
or clinical validation. Keep the synthetic-patient label visible in the video.
Normal content-addressed caching applies on repeated requests; do not present a
warmed request's timing as first-request performance.

## Verify

```bash
python3 scripts/check_product_demo.py
```

This calls the real async job API for both models and checks the study, decisions
and evidence IDs. Receipts stay in ignored `artifacts/product-demo/validation/`.
`test_product_demo.py` also checks that a younger patient fails the age condition,
a missing history stays UNKNOWN, and positive heart-failure history triggers an
exclusion. No special case is added to the screening or evidence-guard code.

`patient.json` is the authored source. The preparation script derives an isolated
JSONL file and manifest under `artifacts/product-demo/`, preserving the original
trial IDs and trial/criterion hashes. API, worker, Redis and Chroma run in a
separate Compose project. This command does not change the deployed app.
