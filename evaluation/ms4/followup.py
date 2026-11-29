"""Reproducible second quality iteration; keep the first comparison immutable."""

import argparse
import hashlib
import json
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from statistics import mean, median
from unittest.mock import patch

from evaluation.ms4 import compare
from services.rag_workflow.config import ROOT, Settings
from services.rag_workflow.data import DataStore, patient_facts
from services.rag_workflow.judge import judge_batch
from services.rag_workflow.providers import GeminiProvider
from services.rag_workflow.refinements import EvidenceContextSelector, refined_evidence_rule
from services.rag_workflow.retrieve import ContextSelector

BASELINE = ROOT / "evaluation/ms4/evidence.zip"
PROTOCOL = ROOT / "evaluation/ms4/followup_protocol.md"
QUESTIONS = (
    "Find type 2 diabetes trials about blood pressure treatment.",
    "Find type 2 diabetes trials about weight loss.",
    "Find type 2 diabetes trials about kidney function.",
    "Find type 2 diabetes trials about insulin treatment.",
    "Find type 2 diabetes trials about exercise.",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identities(settings):
    return {
        "source_sha256": {
            **compare.source_hashes(),
            str(PROTOCOL.relative_to(ROOT)): digest(PROTOCOL),
        },
        "data_sha256": DataStore(settings).hashes,
        "baseline_archive_sha256": digest(BASELINE),
        "generation_model": settings.generation_model,
    }


def frozen(output, settings):
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["identities"] == identities(settings), "Source or inputs changed after freeze"
    return manifest


def predict(output, settings):
    store = DataStore(settings)
    cases = compare.eligibility.load_cases(store)
    for repeat in (1, 2):
        selected = replace(
            settings,
            mode="live",
            screening_policy="refined",
            artifacts=output / "model-cache" / f"r{repeat}",
        )
        for case in cases:
            path = output / "eligibility" / f"r{repeat}-{case['case_id']}.jsonl"
            if path.exists():
                continue
            provider = GeminiProvider(selected)
            started = time.monotonic()
            try:
                with (
                    patch.object(compare.eligibility, "ContextSelector", EvidenceContextSelector),
                    patch.object(compare.eligibility, "evidence_rule", refined_evidence_rule),
                    patch.object(
                        compare.eligibility,
                        "judge_batch",
                        partial(judge_batch, isolate_invalid=True),
                    ),
                ):
                    rows = compare.eligibility.predict_case(case, store, selected, provider)
                compare.save(path, [{**r, "repeat": repeat} for r in rows])
                compare.save(
                    path.with_suffix(".json"),
                    {"metrics": provider.metrics, "seconds": round(time.monotonic() - started, 3)},
                )
                print("eligibility", repeat, case["case_id"], provider.metrics, flush=True)
            finally:
                provider.close()


def http_checks(output, settings, api_url):
    store = DataStore(settings)
    patients = sorted(store.patients)
    assert len(patients) == 25
    tasks = [
        (i, patient, model)
        for i, patient in enumerate(patients)
        for model in ("gemini", "finetuned")
    ]

    def request(task):
        number, patient_id, model = task
        path = output / "http" / f"{number:02d}-{model}.json"
        if path.exists():
            return
        payload = {
            "patient_id": patient_id,
            "question": QUESTIONS[number % len(QUESTIONS)],
            "retrieval_model": model,
            "top_k": 1,
        }
        request_ = urllib.request.Request(
            api_url.rstrip("/") + "/screen",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request_, timeout=180) as response:
                status, body = response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            status, body = exc.code, json.loads(exc.read())
        except (TimeoutError, urllib.error.URLError) as exc:
            status, body = 0, {"transport_error": type(exc).__name__}
        issues = []
        if status == 200:
            if (
                body.get("patient_id") != patient_id
                or body.get("provenance", {}).get("source_sha256") != store.hashes
            ):
                issues.append("patient_or_source_identity")
            if body.get("provenance", {}).get("retrieval_model") != model:
                issues.append("retrieval_model")
            fact_ids = {f["fact_id"] for f in patient_facts(store.patient(patient_id))}
            for trial in body.get("candidate_trials", []):
                expected = {c["criterion_id"] for c in store.criteria[trial["trial_id"]]}
                actual = [c["criterion_id"] for c in trial["criteria_assessments"]]
                if set(actual) != expected or len(actual) != len(expected):
                    issues.append("criterion_identity")
                for row in trial["criteria_assessments"]:
                    if (
                        not set(row["evidence_fact_ids"]) <= fact_ids
                        or not set(row["context_fact_ids"]) <= fact_ids
                    ):
                        issues.append("foreign_fact")
                if not set(trial["evidence"]) <= fact_ids:
                    issues.append("foreign_evidence")
        compare.save(
            path,
            {
                **payload,
                "status_code": status,
                "seconds": round(time.monotonic() - started, 3),
                "identity_errors": issues,
                "response": body,
            },
        )
        print("http", number, model, status, body.get("result_status"), issues, flush=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(request, tasks))


def baseline_rows(repeat):
    with zipfile.ZipFile(BASELINE) as archive:
        return [
            json.loads(line)
            for name in sorted(archive.namelist())
            if name.startswith(f"eligibility/r{repeat}-") and name.endswith("-refined.jsonl")
            for line in archive.read(name).decode().splitlines()
            if line
        ]


def score(output, settings):
    store = DataStore(settings)
    cases = compare.eligibility.load_cases(store)
    gold, hashes = compare.eligibility.load_gold(cases)
    previous = json.loads((ROOT / "evaluation/ms4/results.json").read_text())
    assert hashes == previous["label_sha256"], "Historical reference labels changed"
    summary = {
        "baseline": {},
        "candidate": {},
        "label_sha256": hashes,
        "remaining_unknown": [],
        "context": {},
    }
    for repeat in (1, 2):
        old = baseline_rows(repeat)
        new = [
            r
            for path in sorted((output / "eligibility").glob(f"r{repeat}-*.jsonl"))
            for r in compare.read_rows(path)
        ]
        summary["baseline"][str(repeat)] = compare.eligibility_score(old, gold)
        summary["candidate"][str(repeat)] = compare.eligibility_score(new, gold)
        if repeat == 1:
            summary["remaining_unknown"] = [
                {
                    "case_id": r["case_id"],
                    "criterion_id": r["criterion_id"],
                    "text": r["criterion_text"],
                    "reason": r["reason"],
                    "reference_reason": gold[(r["patient_id"], r["trial_id"], r["criterion_id"])][
                        "reason"
                    ],
                }
                for r in new
                if r["pred_decision"] == "UNKNOWN"
                and gold[(r["patient_id"], r["trial_id"], r["criterion_id"])]["gold_decision"]
                != "UNKNOWN"
            ]
    for name, selector_type in (("before", ContextSelector), ("after", EvidenceContextSelector)):
        recalls = []
        for case in cases:
            selector = selector_type(
                store.patient(case["patient_id"]), settings.max_facts_per_criterion
            )
            for criterion in store.criteria[case["trial_id"]]:
                reference = gold[(case["patient_id"], case["trial_id"], criterion["criterion_id"])]
                expected = set(reference["supporting_fact_ids"])
                if reference["gold_decision"] != "UNKNOWN" and expected:
                    offered = {r["fact_id"] for r in selector.select(criterion)}
                    recalls.append(len(expected & offered) / len(expected))
        summary["context"][name] = {
            "criteria": len(recalls),
            "mean_support_fact_recall": mean(recalls),
        }
    # Trial-ranking behavior must remain identical to the previous refined policy.
    with zipfile.ZipFile(BASELINE) as archive:
        old_ranks = [
            json.loads(line) for line in archive.read("retrieval.jsonl").decode().splitlines()
        ]

    def ranks(rows):
        return {
            (r["model"], r["query_id"]): [h["trial_id"] for h in r["hits"]]
            for r in rows
            if r["policy"] == "refined"
        }

    summary["retrieval_unchanged"] = ranks(old_ranks) == ranks(
        compare.read_rows(output / "retrieval.jsonl")
    )
    requests = [json.loads(p.read_text()) for p in sorted((output / "http").glob("*.json"))]
    assert len(requests) == 50
    summary["http"] = {
        "requests": len(requests),
        "patients": len({r["patient_id"] for r in requests}),
        "question_topics": len({r["question"] for r in requests}),
        "http_success": sum(r["status_code"] == 200 for r in requests),
        "complete": sum(r["response"].get("result_status") == "OK" for r in requests),
        "identity_errors": sum(len(r["identity_errors"]) for r in requests),
        "median_seconds": median(r["seconds"] for r in requests),
        "max_seconds": max(r["seconds"] for r in requests),
        "provider_metrics": {
            key: sum(r["response"].get("metrics", {}).get(key, 0) for r in requests)
            for key in ("generation_requests", "cache_hits")
        },
    }
    summaries = [json.loads(p.read_text()) for p in sorted((output / "eligibility").glob("*.json"))]
    summary["fresh_eligibility_calls"] = {
        key: sum(r["metrics"].get(key, 0) for r in summaries)
        for key in ("generation_requests", "cache_hits")
    }
    summary["accepted"] = (
        summary["retrieval_unchanged"]
        and all(
            summary["candidate"][str(i)]["unnecessary_unknown"]
            < summary["baseline"][str(i)]["unnecessary_unknown"]
            and summary["candidate"][str(i)]["wrong_definite"]
            <= summary["baseline"][str(i)]["wrong_definite"]
            and summary["candidate"][str(i)]["unsupported_definite"]
            <= summary["baseline"][str(i)]["unsupported_definite"]
            and summary["candidate"][str(i)]["inference_errors"] == 0
            for i in (1, 2)
        )
        and summary["http"]["complete"] == 50
        and summary["http"]["identity_errors"] == 0
    )
    compare.save(output / "metrics.json", summary)
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("stage", choices=("freeze", "retrieval", "eligibility", "http", "score"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--api-url", default="http://rag-api:8080")
    args = parser.parse_args()
    settings = Settings()
    if args.stage == "freeze":
        compare.save(
            args.output / "manifest.json",
            {
                "identities": identities(settings),
                "baseline_commit": "8a894469a5f0eccb3ddfdf838fbed769fc0b953e",
                "questions": QUESTIONS,
                "repetitions": 2,
            },
        )
        return
    frozen(args.output, settings)
    if args.stage == "http":
        http_checks(args.output, settings, args.api_url)
    else:
        {"retrieval": compare.retrieval_predictions, "eligibility": predict, "score": score}[
            args.stage
        ](args.output, settings)


if __name__ == "__main__":
    main()
