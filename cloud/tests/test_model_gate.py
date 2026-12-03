"""Release gate rejects weak or invalid model metrics instead of changing the app."""

from copy import deepcopy

import pytest

from cloud.model_gate import assess


def manifest():
    return {
        "config": {"held_out_trials": 50},
        "validation": {
            "baseline_frozen": {
                "val/recall@10": 0.25,
                "val/mrr@10": 0.15,
                "val/loss": 3.3,
                "val/queries": 386,
                "val/pool": 1046,
            },
            "epochs": [
                {
                    "val/recall@10": 0.80,
                    "val/mrr@10": 0.49,
                    "val/loss": 1.0,
                    "val/queries": 386,
                    "val/pool": 1046,
                }
            ],
        },
    }


def test_passed_gate():
    assert assess(manifest())["status"] == "PASSED"


@pytest.mark.parametrize(
    "metric,value",
    [
        ("val/recall@10", 0.74),
        ("val/mrr@10", 0.44),
        ("val/loss", 1.21),
        ("val/queries", 10),
        ("val/pool", 2),
        ("val/recall@10", 1.1),
    ],
)
def test_rejects_failed_checks(metric, value):
    candidate = manifest()
    candidate["validation"]["epochs"][-1][metric] = value
    assert assess(candidate)["status"] == "REJECTED"


def test_final_epoch_not_best_epoch_is_gated():
    candidate = manifest()
    worse = deepcopy(candidate["validation"]["epochs"][0])
    worse["val/recall@10"] = 0.2
    candidate["validation"]["epochs"].append(worse)
    assert assess(candidate)["status"] == "REJECTED"


def test_nonfinite_metrics_are_invalid():
    candidate = manifest()
    candidate["validation"]["epochs"][-1]["val/loss"] = float("nan")
    with pytest.raises(ValueError, match="Non-finite"):
        assess(candidate)


def test_no_regression_against_same_run_frozen_baseline():
    candidate = manifest()
    candidate["validation"]["baseline_frozen"]["val/recall@10"] = 0.9
    assert assess(candidate)["status"] == "REJECTED"
