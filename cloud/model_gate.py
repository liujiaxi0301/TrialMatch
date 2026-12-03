"""Approve a trained encoder only after its held-out validation meets fixed floors."""

import argparse
import hashlib
import json
import math

from cloud.tasks import blob, write_json
from cloud.training_inputs import verify_training_manifest

# Rounded release floors based on the existing Nov 10 encoder's held-out metrics
# (Recall@10 0.802, MRR@10 0.488, loss 0.999). These are NOT clinical benchmarks.
THRESHOLDS = {"recall_at_10": 0.75, "mrr_at_10": 0.45, "max_loss": 1.2, "min_queries": 50}


def assess(manifest):
    validation = manifest["validation"]
    baseline = validation["baseline_frozen"]
    final = validation["epochs"][-1]  # The saved checkpoint is the final epoch.
    metrics = {key: float(final[key]) for key in ("val/recall@10", "val/mrr@10", "val/loss")}
    if not all(math.isfinite(value) for value in metrics.values()):
        raise ValueError("Non-finite validation metrics")
    checks = {
        "recall_floor": THRESHOLDS["recall_at_10"] <= metrics["val/recall@10"] <= 1,
        "mrr_floor": THRESHOLDS["mrr_at_10"] <= metrics["val/mrr@10"] <= 1,
        "loss_ceiling": 0 <= metrics["val/loss"] <= THRESHOLDS["max_loss"],
        "sample_size": final["val/queries"] >= THRESHOLDS["min_queries"],
        "same_validation_pool": all(
            final[key] == baseline[key] for key in ("val/queries", "val/pool")
        ),
        "recall_not_worse_than_frozen": metrics["val/recall@10"] >= baseline["val/recall@10"],
        "mrr_not_worse_than_frozen": metrics["val/mrr@10"] >= baseline["val/mrr@10"],
        "loss_not_worse_than_frozen": metrics["val/loss"] <= baseline["val/loss"],
        "benchmark_trials_excluded": manifest["config"]["held_out_trials"] == 50,
    }
    return {
        "status": "PASSED" if all(checks.values()) else "REJECTED",
        "scope": "Held-out training trials; not clinical validation or an unseen retrieval benchmark.",
        "thresholds": THRESHOLDS,
        "metrics": metrics,
        "checks": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True)
    parser.add_argument("--training", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--trainer-image", required=True)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--expected-pairs", default="{}")
    args = parser.parse_args()
    report = json.loads(blob(args.report.rstrip("/") + "/validation.json").download_as_bytes())
    if report["status"] != "PASSED":
        raise ValueError("Source data did not pass validation")
    uri = args.training.rstrip("/") + "/training_manifest.json"
    raw = blob(uri).download_as_bytes()
    manifest = json.loads(raw)
    verify_training_manifest(
        manifest,
        report["release_uri"],
        args.training,
        args.trainer_image,
        args.batch_size,
        json.loads(args.expected_pairs),
    )
    decision = assess(manifest)
    decision.update(
        training_manifest_uri=uri, training_manifest_sha256=hashlib.sha256(raw).hexdigest()
    )
    write_json(args.output.rstrip("/") + "/model_decision.json", decision)
    if decision["status"] != "PASSED":
        raise RuntimeError("Model rejected; the active deployment is unchanged")
    encoder = {
        "name": manifest["artifact_sha256"][:20],
        "checkpoint": manifest["artifact_uri"],
        "checkpoint_sha256": manifest["artifact_sha256"],
        "base_model": manifest["base_model"]["name"],
        "revision": manifest["base_model"]["revision"],
        "dimension": 768,
        "max_tokens": 2048,
        "evaluated": True,
        "note": "Passed the MS5 internal validation gate; see model_decision.json.",
    }
    write_json(args.output.rstrip("/") + "/encoder.json", encoder)
    print(json.dumps(decision))


if __name__ == "__main__":
    main()
