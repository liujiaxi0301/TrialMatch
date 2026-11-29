"""Paired quality evaluation. Predictions precede scoring; historical labels stay frozen."""

import argparse
import hashlib
import json
import time
from collections import Counter
from dataclasses import replace
from functools import partial
from pathlib import Path
from statistics import mean, median
from unittest.mock import patch

from evaluation.ms3.eligibility import run_eligibility as eligibility
from evaluation.ms3.retrieval import evaluate_retrieval_complete as retrieval
from services.rag_workflow.api import create_app
from services.rag_workflow.config import ROOT, Settings
from services.rag_workflow.data import DataStore, patient_facts
from services.rag_workflow.embedding_providers import create_embedding_provider, encoder_identity
from services.rag_workflow.evidence_rules import evidence_rule
from services.rag_workflow.index import VectorIndex
from services.rag_workflow.judge import judge_batch
from services.rag_workflow.providers import GeminiProvider
from services.rag_workflow.refinements import QuestionRetriever, refined_evidence_rule
from services.rag_workflow.retrieve import Retriever


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as handle:
        if path.suffix == ".jsonl":
            for row in value:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        else:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")


def source_hashes():
    paths = [
        *sorted((ROOT / "services/rag_workflow").glob("*.py")),
        *sorted((ROOT / "services/rag_workflow/prompts").glob("*.txt")),
        *sorted((ROOT / "evaluation/ms4").glob("*.py")),
        ROOT / "evaluation/ms4/protocol.md",
    ]
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def freeze(output, settings):
    metadata = {
        "baseline_commit": "350814c04ea276fa5fd6f0566bafc0a6e55971de",
        "integrated_backend_commit": "62bfac3",
        "source_sha256": source_hashes(),
        "data_sha256": DataStore(settings).hashes,
        "generation_model": settings.generation_model,
        "temperature": 0,
        "max_facts_per_criterion": settings.max_facts_per_criterion,
        "llm_batch_size": settings.llm_batch_size,
        "interpretation": "Historical retrieval benchmark and in-sample eligibility reference; not unseen or clinical validation.",
    }
    save(output / "manifest.json", metadata)


def verify_freeze(output, settings):
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["source_sha256"] == source_hashes(), "Code changed after the evaluation freeze"
    assert manifest["data_sha256"] == DataStore(settings).hashes, "Source inputs changed"
    assert manifest["generation_model"] == settings.generation_model


def retrieval_predictions(output, settings):
    store = DataStore(settings)
    manifest = store.manifest()
    queries = read_rows(retrieval.BASE / "retrieval_queries.jsonl")
    rows = []
    for model in ("bm25", "gemini", "finetuned"):
        selected = settings if model == "bm25" else settings.for_retrieval(model)
        provider = None if model == "bm25" else create_embedding_provider(selected)
        try:
            index = None if provider is None else VectorIndex(selected, store, manifest, provider)
            for policy, cls in (("legacy", Retriever), ("refined", QuestionRetriever)):
                engine = cls(store, manifest, index)
                for query in queries:
                    start = time.monotonic()
                    hits = engine.retrieve(store.patient(query["patient_id"]), query["question"], 5)
                    rows.append(
                        {
                            **query,
                            "model": model,
                            "policy": policy,
                            "hits": hits,
                            "encoder": encoder_identity(selected),
                            "latency_seconds": round(time.monotonic() - start, 3),
                        }
                    )
                    print(
                        model, policy, query["query_id"], [h["trial_id"] for h in hits], flush=True
                    )
        finally:
            if provider is not None:
                provider.close()
    save(output / "retrieval.jsonl", rows)


def replay_predictions(output, settings):
    store = DataStore(settings)
    original = read_rows(eligibility.RESULTS / "all_developer_baseline_predictions.jsonl")
    rows = []
    for row in original:
        criterion = next(
            c for c in store.criteria[row["trial_id"]] if c["criterion_id"] == row["criterion_id"]
        )
        revised = refined_evidence_rule(criterion, store.patient(row["patient_id"]))
        prediction = dict(row)
        if revised is not None:
            prediction.update(
                {
                    ("pred_decision" if k == "decision" else k): v
                    for k, v in revised.model_dump(mode="json").items()
                }
            )
        rows.extend([{**row, "policy": "legacy"}, {**prediction, "policy": "refined"}])
    save(output / "replay.jsonl", rows)


def eligibility_predictions(output, settings, repetitions):
    store = DataStore(settings)
    cases = eligibility.load_cases(store)
    for repeat in range(1, repetitions + 1):
        for number, case in enumerate(cases):
            # Alternate execution order to avoid always placing one policy later.
            order = ("legacy", "refined") if (number + repeat) % 2 else ("refined", "legacy")
            for policy in order:
                path = output / "eligibility" / f"r{repeat}-{case['case_id']}-{policy}.jsonl"
                if path.exists():
                    continue  # Resume only under an unchanged frozen manifest.
                selected = replace(
                    settings,
                    mode="live",
                    screening_policy=policy,
                    artifacts=output / "model-cache" / f"r{repeat}" / policy,
                )
                provider = GeminiProvider(selected)
                checker = evidence_rule if policy == "legacy" else refined_evidence_rule
                started = time.monotonic()
                try:
                    with (
                        patch.object(eligibility, "evidence_rule", checker),
                        patch.object(
                            eligibility,
                            "judge_batch",
                            partial(judge_batch, isolate_invalid=policy == "refined"),
                        ),
                    ):
                        rows = eligibility.predict_case(case, store, selected, provider)
                    elapsed = round(time.monotonic() - started, 3)
                    save(
                        path,
                        [
                            {
                                **row,
                                "policy": policy,
                                "repeat": repeat,
                                "case_latency_seconds": elapsed,
                            }
                            for row in rows
                        ],
                    )
                    save(path.with_suffix(".json"), dict(provider.metrics))
                    print(
                        "eligibility",
                        repeat,
                        case["case_id"],
                        policy,
                        Counter(row["pred_decision"] for row in rows),
                        elapsed,
                        flush=True,
                    )
                finally:
                    provider.close()


def e2e_predictions(output, settings):
    # The actual FastAPI adapter + workflow + Chroma + live providers. TestClient
    # supplies HTTP transport only; browser and network behavior are checked separately.
    from fastapi.testclient import TestClient

    store = DataStore(settings)
    queries = read_rows(retrieval.BASE / "retrieval_queries.jsonl")
    with TestClient(
        create_app(replace(settings, mode="live", screening_policy="refined"))
    ) as client:
        for model in ("gemini", "finetuned"):
            for query in queries:
                path = output / "e2e" / f"{model}-{query['query_id']}.json"
                if path.exists():
                    continue
                start = time.monotonic()
                response = client.post(
                    "/screen",
                    json={
                        "patient_id": query["patient_id"],
                        "question": query["question"],
                        "retrieval_model": model,
                        "top_k": 1,
                    },
                )
                body = response.json()
                facts = {f["fact_id"] for f in patient_facts(store.patient(query["patient_id"]))}
                invalid = []
                for trial in body.get("candidate_trials", []):
                    known = {c["criterion_id"] for c in store.criteria[trial["trial_id"]]}
                    for row in trial["criteria_assessments"]:
                        if (
                            row["criterion_id"] not in known
                            or not set(row["evidence_fact_ids"]) <= facts
                        ):
                            invalid.append(row["criterion_id"])
                save(
                    path,
                    {
                        **query,
                        "model": model,
                        "status_code": response.status_code,
                        "latency_seconds": round(time.monotonic() - start, 3),
                        "invalid_citations": invalid,
                        "response": body,
                    },
                )
                print(
                    "e2e",
                    model,
                    query["query_id"],
                    response.status_code,
                    body.get("result_status"),
                    "invalid citations",
                    len(invalid),
                    flush=True,
                )


def eligibility_score(rows, gold):
    scored = []
    for row in rows:
        key = (row["patient_id"], row["trial_id"], row["criterion_id"])
        scored.append({**row, "gold_decision": gold[key]["gold_decision"]})
    assert len(scored) == 115
    assert len({(r["case_id"], r["criterion_id"]) for r in scored}) == 115
    return {
        **eligibility.score_table(scored),
        "accuracy_counting_failures_wrong": sum(
            r["gold_decision"] == r["pred_decision"] and not r.get("error_code") for r in scored
        )
        / len(scored),
        "unnecessary_unknown": sum(
            r["gold_decision"] != "UNKNOWN" and r["pred_decision"] == "UNKNOWN" for r in scored
        ),
        "correct_definite": sum(
            r["gold_decision"] != "UNKNOWN" and r["pred_decision"] == r["gold_decision"]
            for r in scored
        ),
        "wrong_definite": sum(
            r["gold_decision"] != "UNKNOWN"
            and r["pred_decision"] != "UNKNOWN"
            and r["pred_decision"] != r["gold_decision"]
            for r in scored
        ),
        "unsupported_definite": sum(
            r["gold_decision"] == "UNKNOWN" and r["pred_decision"] != "UNKNOWN" for r in scored
        ),
        "inference_errors": sum(bool(r.get("error_code")) for r in scored),
    }


def score(output, settings):
    # This is the first point at which any new prediction reads reference labels.
    summary = {"retrieval": [], "eligibility": {}, "replay": {}}
    ranks = read_rows(output / "retrieval.jsonl")
    labels = retrieval.load_labels()
    for model in ("bm25", "gemini", "finetuned"):
        for policy in ("legacy", "refined"):
            for scope, ids in retrieval.SCOPES.items():
                subset = [
                    r
                    for r in ranks
                    if r["model"] == model and r["policy"] == policy and r["query_id"] in ids
                ]
                missing = [
                    (r["query_id"], h["trial_id"])
                    for r in subset
                    for h in r["hits"]
                    if h["trial_id"] not in labels[r["query_id"]]
                ]
                entry = {
                    "model": model,
                    "policy": policy,
                    "scope": scope,
                    "n": len(subset),
                    "unjudged": missing,
                }
                if not missing:
                    values = [
                        retrieval.score(r["query_id"], [h["trial_id"] for h in r["hits"]], labels)
                        for r in subset
                    ]
                    entry.update(
                        {
                            metric: mean(v[metric] for v in values)
                            for metric in ("p_at_3", "ndcg_at_5")
                        }
                    )
                summary["retrieval"].append(entry)
    gold, hashes = eligibility.load_gold(eligibility.load_cases(DataStore(settings)))
    summary["label_sha256"] = hashes
    summary["retrieval_label_sha256"] = retrieval.sha256(retrieval.BASE / "retrieval_labels.csv")
    replay = read_rows(output / "replay.jsonl")
    for policy in ("legacy", "refined"):
        summary["replay"][policy] = eligibility_score(
            [r for r in replay if r["policy"] == policy], gold
        )
    live = [r for p in sorted((output / "eligibility").glob("*.jsonl")) for r in read_rows(p)]
    for repeat in sorted({r["repeat"] for r in live}):
        for policy in ("legacy", "refined"):
            rows = [r for r in live if r["repeat"] == repeat and r["policy"] == policy]
            summary["eligibility"][f"r{repeat}-{policy}"] = eligibility_score(rows, gold)
    e2e = [json.loads(p.read_text()) for p in sorted((output / "e2e").glob("*.json"))]
    if e2e:
        summary["e2e"] = {
            "requests": len(e2e),
            "distinct_patients": len({r["patient_id"] for r in e2e}),
            "http_success": sum(r["status_code"] == 200 for r in e2e),
            "complete": sum(r["response"].get("result_status") == "OK" for r in e2e),
            "invalid_citations": sum(len(r["invalid_citations"]) for r in e2e),
            "median_seconds": median(r["latency_seconds"] for r in e2e),
            "max_seconds": max(r["latency_seconds"] for r in e2e),
        }
    save(output / "metrics.json", summary)
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument(
        "stage", choices=("freeze", "retrieval", "replay", "eligibility", "e2e", "score")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=2)
    args = parser.parse_args()
    settings = Settings()
    if args.stage == "freeze":
        freeze(args.output, settings)
        return
    verify_freeze(args.output, settings)
    if args.stage == "eligibility":
        eligibility_predictions(args.output, settings, args.repetitions)
    else:
        {
            "retrieval": retrieval_predictions,
            "replay": replay_predictions,
            "e2e": e2e_predictions,
            "score": score,
        }[args.stage](args.output, settings)


if __name__ == "__main__":
    main()
