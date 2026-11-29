"""Independent synthetic boundaries; no benchmark labels or case-specific IDs."""

import copy
from types import SimpleNamespace

import pytest

from services.rag_workflow.refinements import QuestionRetriever, refined_evidence_rule
from services.rag_workflow.judge import judge_batch
from services.rag_workflow.providers import ProviderError
from services.rag_workflow.schemas import LLMJudgments
from services.rag_workflow.tests.test_workflow import criterion, patient_fixture


def measurement(value, unit="%", date="2021-11-20", id_="lab"):
    return {
        "fact_id": id_,
        "resource_type": "Observation",
        "code": {"text": "Hemoglobin A1c"},
        "event_date": date,
        "raw_status": "final",
        "value": {"type": "Quantity", "data": {"value": value, "unit": unit}},
    }


@pytest.mark.parametrize(
    "text,age,expected",
    [
        ("Age 18 or above", 18, "MET"),
        ("Age 18 or above", 17, "NOT_MET"),
        ("Patients ≥18 years of age", 18, "MET"),
        ("Patients >18 years of age", 18, "NOT_MET"),
        ("Age 65 or younger", 65, "MET"),
        ("Age 65 or younger", 66, "NOT_MET"),
        ("Age 18 or above", None, "UNKNOWN"),
    ],
)
def test_age_boundaries(text, age, expected):
    patient = patient_fixture()
    patient["demographics"]["age_years_at_reference"] = age
    row = refined_evidence_rule(criterion(text), patient)
    assert row.decision == expected
    assert row.criterion_text == text


@pytest.mark.parametrize(
    "text",
    [
        "18 or above",
        "Patients ≥18 years of age and willing to consent",
        "A1C ≤8.5% while on stable treatment for 3 months",
        "HbA1c ≤9.0% or 74.9 mmol/mol and no heart disease",
    ],
)
def test_qualified_clauses_are_not_partially_passed(text):
    patient = patient_fixture()
    patient["observations"] = [measurement(7)]
    row = refined_evidence_rule(criterion(text), patient)
    assert row is None or row.decision == "UNKNOWN"


@pytest.mark.parametrize(
    "facts,expected",
    [
        ([measurement(8.5)], "MET"),
        ([measurement(8.6)], "NOT_MET"),
        ([measurement(7, "mg/dL")], "UNKNOWN"),
        ([measurement(7, date="2022-01-01")], "UNKNOWN"),
        ([measurement(7), measurement(10, id_="lab2")], "UNKNOWN"),
        ([], "UNKNOWN"),
    ],
)
def test_a1c_alias_keeps_units_dates_and_conflict_checks(facts, expected):
    patient = patient_fixture()
    patient["observations"] = facts
    assert refined_evidence_rule(criterion("A1C ≤8.5%"), patient).decision == expected


@pytest.mark.parametrize(
    "facts,expected",
    [
        ([measurement(9)], "MET"),
        ([measurement(75, "mmol/mol")], "NOT_MET"),
        ([measurement(74.9, "mmol/mol")], "MET"),
        ([measurement(7), measurement(90, "mmol/mol", id_="lab2")], "UNKNOWN"),
        (
            [measurement(7), measurement(10, id_="lab2"), measurement(50, "mmol/mol", id_="lab3")],
            "UNKNOWN",
        ),
        ([], "UNKNOWN"),
    ],
)
def test_explicit_alternate_units(facts, expected):
    patient = patient_fixture()
    patient["observations"] = facts
    row = refined_evidence_rule(criterion("HbA1c ≤9.0% or 74.9 mmol/mol"), patient)
    assert row.decision == expected


def test_gender_does_not_establish_pregnancy_or_history():
    patient = patient_fixture()
    patient["demographics"]["gender"] = "male"
    assert refined_evidence_rule(criterion("Male or female"), patient).decision == "MET"
    for text in ("Pregnancy", "History of cancer", "No cardiovascular disease"):
        row = refined_evidence_rule(criterion(text, "exclusion"), patient)
        assert row is None or row.decision == "UNKNOWN"


def test_question_is_not_diluted_by_unrelated_patient_facts():
    patient = patient_fixture()
    noisy = copy.deepcopy(patient)
    noisy["conditions"] = [{"code": {"text": "insulin diabetes weight"}}] * 40
    titles = {
        "bp": "Blood pressure management",
        "insulin": "Insulin diabetes",
        "weight": "Weight loss",
    }
    store = SimpleNamespace(
        trials={key: {"brief_title": value} for key, value in titles.items()},
        criteria={key: [] for key in titles},
    )
    retriever = QuestionRetriever(store, {"trial_ids": list(titles)})
    for information in (patient, noisy):
        hits = retriever.retrieve(information, "blood pressure", 3)
        assert [hit["trial_id"] for hit in hits] == ["bp"]
        assert hits[0]["bm25_score"] > 0


@pytest.mark.parametrize("retry", ["fixed", "invalid", "provider_error"])
def test_bad_judgment_does_not_discard_valid_sibling(retry):
    patient = patient_fixture()
    items = [
        {
            "criterion": criterion("Age 18-65", id_="age"),
            "patient_evidence": [patient["demographics"]],
        },
        {"criterion": criterion("Written informed consent", id_="consent"), "patient_evidence": []},
    ]
    calls = []
    for item in items:
        item["criterion"] = {
            key: item["criterion"][key]
            for key in ("criterion_id", "criterion_type", "criterion_text")
        }

    def generate(system, payload, schema):
        ids = [item["criterion"]["criterion_id"] for item in payload["items"]]
        calls.append(ids)
        if len(calls) == 2:
            feedback = payload["invalid_judgments"]
            assert len(feedback) == 1
            assert feedback[0]["criterion_id"] == "consent"
            assert feedback[0]["previous_judgment"]["decision"] == "MET"
            assert "cite supporting patient evidence" in feedback[0]["validation_error"]
        if len(calls) == 2 and retry == "provider_error":
            raise ProviderError("GCP_503", "Synthetic failure")
        rows = []
        for key in ids:
            fixed = key == "consent" and len(calls) == 2 and retry == "fixed"
            rows.append(
                {
                    "criterion_id": key,
                    "decision": "UNKNOWN" if fixed else "MET",
                    "reason": "Consent is missing" if fixed else "Synthetic test judgment",
                    "evidence_fact_ids": ["F0"] if key == "age" else [],
                    "missing_information": ["Written consent"] if fixed else [],
                }
            )
        return LLMJudgments.model_validate({"assessments": rows})

    output = judge_batch(
        SimpleNamespace(generate=generate),
        patient,
        "test",
        {"trial_id": "T"},
        items,
        isolate_invalid=True,
    )
    assert calls == [["age", "consent"], ["consent"]]
    assert output[0].decision == "MET"
    assert output[0].evidence_fact_ids == [patient["demographics"]["fact_id"]]
    assert output[1].decision == "UNKNOWN"
    assert (
        output[1].error_code
        == {"fixed": None, "invalid": "INVALID_LLM_OUTPUT", "provider_error": "GCP_503"}[retry]
    )


def test_isolated_validation_still_rejects_foreign_and_duplicate_criteria():
    patient = patient_fixture()
    item = {"criterion": criterion(id_="expected"), "patient_evidence": [patient["demographics"]]}
    for ids in (["foreign"], ["expected", "expected"], []):
        response = LLMJudgments.model_validate(
            {
                "assessments": [
                    {
                        "criterion_id": key,
                        "decision": "MET",
                        "reason": "Test",
                        "evidence_fact_ids": ["F0"],
                        "missing_information": [],
                    }
                    for key in ids
                ]
            }
        )
        provider = SimpleNamespace(generate=lambda *args: response.model_copy(deep=True))
        output = judge_batch(
            provider, patient, "test", {"trial_id": "T"}, [item], isolate_invalid=True
        )
        assert output[0].decision == "UNKNOWN"
        assert output[0].error_code == "INVALID_LLM_OUTPUT"
