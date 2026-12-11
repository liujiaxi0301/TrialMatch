"""Verify the curated case through the real local job API; never supply model answers."""

import argparse
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:18090")
    args = parser.parse_args()

    def request(path, data=None):
        call = Request(
            args.url.rstrip("/") + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(call, timeout=30) as response:
            return json.load(response)

    metadata = request("/metadata")
    patients = request("/patients")["patients"]
    assert [p["patient_id"] for p in patients] == ["DEMO-001"]
    assert metadata["screening_subset_count"] == 50
    output = Path("artifacts/product-demo/validation")
    output.mkdir(parents=True, exist_ok=True)
    for model in ("gemini", "finetuned"):
        assert request(f"/ready?retrieval_model={model}")["ready"]
        started = time.monotonic()
        job = request(
            "/screen/jobs",
            {"patient_id": "DEMO-001", "retrieval_model": model, **metadata["product_demo"]},
        )
        while job["status"] in {"queued", "running"}:
            if time.monotonic() - started > 360:
                raise TimeoutError("Screening exceeded six minutes")
            time.sleep(1)
            job = request(f"/screen/jobs/{job['job_id']}")
        (output / f"{model}.json").write_text(json.dumps(job, indent=2) + "\n")
        assert job["status"] == "succeeded", job
        result = job["result"]
        assert result["mode"] == "live" and result["result_status"] == "OK"
        assert not result["errors"], result["errors"]
        (trial,) = result["candidate_trials"]
        assert trial["trial_id"] == "NCT04941794", trial["trial_id"]
        assert trial["screening_status"] == "POTENTIAL_MATCH_FOR_REVIEW"
        assert {a["criterion_id"]: a["decision"] for a in trial["criteria_assessments"]} == {
            "NCT04941794_inc_001": "MET",
            "NCT04941794_inc_002": "MET",
            "NCT04941794_exc_001": "NOT_MET",
            "NCT04941794_exc_002": "NOT_MET",
        }
        for assessment in trial["criteria_assessments"]:
            assert assessment["evidence_fact_ids"]
            assert all(
                ref.startswith("demo:DEMO-001:") and ref in trial["evidence"]
                for ref in assessment["evidence_fact_ids"]
            )
        print(f"{model}: 4/4 criteria supported; no UNKNOWN; {time.monotonic() - started:.1f}s")


if __name__ == "__main__":
    main()
