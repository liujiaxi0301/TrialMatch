"""Exercise real HTTP screening jobs, cancellation and health responsiveness."""

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

TERMINAL = {"succeeded", "failed", "cancelled"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify(base_url, retrieval_model=None, timeout=630):
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "base_url": base_url.rstrip("/"),
        "retrieval_model": retrieval_model,
        "scope": "HTTP job lifecycle and responsiveness, not clinical accuracy",
        "health": {"checks": 0, "while_pending": 0, "max_latency_ms": 0},
        "screening": {},
        "cancellation": {},
        "passed": False,
    }
    opener = build_opener(NoRedirect())

    def request(path, payload=None, expected=(200,), request_timeout=10):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        started = time.monotonic()
        try:
            response = opener.open(
                Request(report["base_url"] + path, data=data, headers=headers),
                timeout=request_timeout,
            )
        except HTTPError as exc:
            response = exc
        with response:
            body = json.load(response)
            if response.status not in expected:
                raise ValueError(
                    f"{path}: expected HTTP {expected}, received {response.status}: "
                    f"{body.get('detail', 'no detail')}"
                )
            if not isinstance(body, dict):
                raise ValueError(f"{path}: expected a JSON object")
            return body, response.status, round((time.monotonic() - started) * 1000, 2)

    def health(during_job=False):
        body, _, latency = request("/health", request_timeout=3)
        if body.get("status") != "ok":
            raise ValueError("Health failed during the job check")
        report["health"]["checks"] += 1
        report["health"]["while_pending"] += int(during_job)
        report["health"]["max_latency_ms"] = max(report["health"]["max_latency_ms"], latency)
        report["mode"] = body.get("mode")

    def submit(payload, row):
        job, status, latency = request("/screen/jobs", payload, expected=(202,))
        UUID(job["job_id"])
        if job.get("status") != "queued" or job.get("result") is not None:
            raise ValueError("Submission must return a queued ticket, without a screening result")
        row.update(job_id=job["job_id"], submit_http_status=status, submit_latency_ms=latency)
        row["states"] = [job["status"]]
        return job

    def wait(job, row):
        started = time.monotonic()
        while job["status"] not in TERMINAL:
            health(during_job=True)
            if time.monotonic() - started > timeout:
                raise TimeoutError("Screening job did not reach a terminal state")
            time.sleep(1)
            job, _, _ = request(f"/screen/jobs/{row['job_id']}")
            if job.get("job_id") != row["job_id"]:
                raise ValueError("Polling returned a different job")
            if row["states"][-1] != job["status"]:
                row["states"].append(job["status"])
        row.update(final_status=job["status"], elapsed_seconds=round(time.monotonic() - started, 2))
        return job

    def successful_result(job, row, patient_id):
        result = job.get("result") or {}
        trials = result.get("candidate_trials", [])
        if not (
            job["status"] == "succeeded"
            and job.get("error") is None
            and result.get("result_status") == "OK"
            and result.get("patient_id") == patient_id
            and isinstance(trials, list)
            and len(trials) == 1
        ):
            code = (job.get("error") or {}).get("code", "INVALID_SCREENING_RESULT")
            raise ValueError(f"Screening did not return the expected successful result: {code}")
        row.update(run_id=result.get("run_id"), result_status="OK", candidate_count=len(trials))

    try:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("Provide an HTTP origin without credentials, query or fragment")
        health()
        patients, _, _ = request("/patients")
        patient_id = patients["patients"][0]["patient_id"]
        payload = {
            "patient_id": patient_id,
            "question": "Which type 2 diabetes trials may suit this patient, and what information needs review?",
            "top_k": 1,
            **({"retrieval_model": retrieval_model} if retrieval_model else {}),
        }
        row = report["screening"]
        job = wait(submit(payload, row), row)
        successful_result(job, row, patient_id)

        row = report["cancellation"]
        job = submit(payload, row)
        job, status, _ = request(f"/screen/jobs/{job['job_id']}/cancel", {}, expected=(200, 202))
        acknowledged = job["status"]
        if status != (202 if acknowledged == "cancelling" else 200):
            raise ValueError("Cancellation HTTP status does not match its job state")
        row.update(cancel_http_status=status, cancel_acknowledged_status=acknowledged)
        row["states"].append(acknowledged)
        job = wait(job, row)
        if acknowledged == "succeeded":
            successful_result(job, row, patient_id)
            row["outcome"] = "completed_before_cancel"
        elif acknowledged in {"cancelled", "cancelling"}:
            if job["status"] != "cancelled" or job.get("result") is not None:
                raise ValueError("Acknowledged cancellation was overwritten by a result")
            confirmed, _, _ = request(f"/screen/jobs/{row['job_id']}")
            if confirmed["status"] != "cancelled" or confirmed.get("result") is not None:
                raise ValueError("Cancelled job did not remain cancelled")
            row["outcome"] = "cancelled_without_result"
        else:
            raise ValueError(f"Unexpected cancellation outcome: {acknowledged}")
        health()
        report["passed"] = True
    except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        report["error"] = str(exc)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--retrieval-model", choices=["gemini", "finetuned"])
    parser.add_argument("--timeout", type=float, default=630)
    args = parser.parse_args()
    report = verify(args.base_url, args.retrieval_model, args.timeout)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "output": str(args.output)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
