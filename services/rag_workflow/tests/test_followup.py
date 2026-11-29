"""Boundary tests for the second quality iteration; no benchmark IDs or labels."""

import copy

import pytest

from services.rag_workflow.refinements import EvidenceContextSelector, refined_evidence_rule
from services.rag_workflow.tests.test_refinements import measurement
from services.rag_workflow.tests.test_workflow import criterion, patient_fixture


@pytest.mark.parametrize(
    "name,unit,text",
    [
        ("Estimated Glomerular Filtration Rate", "mL/min/{1.73_m2}", "eGFR < 50 ml/min/1.73m2"),
        ("Microalbumin Creatinine Ratio", "mg/g", "urine albumin/creatinine ratio < 50 mg/g"),
    ],
)
@pytest.mark.parametrize("value,expected", [(49.9, "MET"), (50, "NOT_MET"), (50.1, "NOT_MET")])
def test_renal_measurement_boundaries(name, unit, text, value, expected):
    patient = patient_fixture()
    fact = measurement(value, unit)
    fact["code"] = {"text": name}
    patient["observations"] = [fact]
    row = refined_evidence_rule(criterion(text), patient)
    assert row.decision == expected
    assert row.criterion_text == text
    assert row.evidence_fact_ids == ["lab"]


@pytest.mark.parametrize("mutation", ["unit", "future", "conflict", "different_measure"])
def test_renal_measurements_keep_source_guards(mutation):
    patient = patient_fixture()
    fact = measurement(49, "mL/min/{1.73_m2}")
    fact["code"] = {"text": "Estimated Glomerular Filtration Rate"}
    patient["observations"] = [fact]
    if mutation == "unit":
        fact["value"]["data"]["unit"] = "mL/min"  # No unindexed/indexed conversion.
    elif mutation == "future":
        fact["event_date"] = "2022-01-01"
    elif mutation == "different_measure":
        fact["code"] = {"text": "Serum creatinine"}
    else:
        other = copy.deepcopy(fact)
        other.update(fact_id="other")
        other["value"]["data"]["value"] = 60
        patient["observations"].append(other)
    assert (
        refined_evidence_rule(criterion("eGFR < 50 ml/min/1.73m2"), patient).decision == "UNKNOWN"
    )


@pytest.mark.parametrize(
    "text",
    [
        "eGFR < 50",
        "eGFR < 50 ml/min/1.73m2 without albuminuria",
        "urine albumin/creatinine ratio < 50 mg/g on stable treatment",
    ],
)
def test_renal_rules_do_not_drop_qualifiers_or_invent_units(text):
    assert refined_evidence_rule(criterion(text), patient_fixture()) is None


def diagnosis(onset="2018-10-01", recorded="2018-10-01", confirmed=True):
    return {
        "fact_id": "condition",
        "resource_type": "Condition",
        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006"}]},
        "raw_verification_status": {
            "coding": [{"code": "confirmed" if confirmed else "unconfirmed"}]
        },
        "onset_date": onset,
        "recorded_date": recorded,
    }


@pytest.mark.parametrize(
    "fact,text,expected",
    [
        (diagnosis(), "Patients with DM type 2 of more than 2-year duration", "MET"),
        (
            diagnosis(onset="2019-11-30"),
            "Patients with DM type 2 of more than 2-year duration",
            "UNKNOWN",
        ),
        (diagnosis(onset="2019-11-30"), "Type 2 diabetes of at least 2-year duration", "MET"),
        (diagnosis(onset=None), "Type 2 diabetes of more than 2-year duration", "UNKNOWN"),
        (diagnosis(confirmed=False), "Type 2 diabetes of more than 2-year duration", "UNKNOWN"),
        (diagnosis(onset="2022-01-01"), "Type 2 diabetes of more than 2-year duration", "UNKNOWN"),
        (
            diagnosis(),
            "Type 2 diabetes diagnosed within the last two years according to the American Diabetes Association (ADA) criteria",
            "NOT_MET",
        ),
        (
            diagnosis(recorded="2021-10-01"),
            "Type 2 diabetes diagnosed within the last two years",
            "UNKNOWN",
        ),
    ],
)
def test_duration_requires_confirmed_dates_and_never_assumes_first_diagnosis(fact, text, expected):
    patient = patient_fixture()
    patient["conditions"] = [fact]
    assert refined_evidence_rule(criterion(text), patient).decision == expected


def tobacco(status="Never smoker", date="2021-10-01", id_="tobacco"):
    return {
        "fact_id": id_,
        "resource_type": "Observation",
        "raw_status": "final",
        "code": {"text": "Tobacco smoking status NHIS"},
        "effective_date": date,
        "value": {"type": "CodeableConcept", "data": {"text": status}},
    }


@pytest.mark.parametrize(
    "facts,expected",
    [
        ([tobacco()], "NOT_MET"),
        ([tobacco("Current every day smoker")], "MET"),
        ([tobacco("Former smoker")], "UNKNOWN"),
        ([tobacco(date="2022-01-01")], "UNKNOWN"),
        ([tobacco(), tobacco("Current every day smoker", id_="other")], "UNKNOWN"),
        ([], "UNKNOWN"),
    ],
)
def test_smoking_status_is_explicit_dated_and_consistent(facts, expected):
    patient = patient_fixture()
    patient["observations"] = facts
    assert refined_evidence_rule(criterion("Smokers", "exclusion"), patient).decision == expected
    assert (
        refined_evidence_rule(
            criterion("Smoking presently or in the past 6 months", "exclusion"), patient
        )
        is None
    )


def test_context_aliases_find_source_facts_and_preserve_bp_components():
    patient = patient_fixture()
    bp = {
        "fact_id": "bp",
        "resource_type": "Observation",
        "code": {"text": "Blood Pressure"},
        "components": [
            {
                "code": {"text": x},
                "value": {"type": "Quantity", "data": {"value": y, "unit": "mm[Hg]"}},
            }
            for x, y in [("Systolic Blood Pressure", 123), ("Diastolic Blood Pressure", 76)]
        ],
    }
    patient["observations"] = [tobacco(), bp]
    selector = EvidenceContextSelector(patient)
    facts = selector.select(criterion("Smokers"))
    assert "tobacco" in {r["fact_id"] for r in facts}
    result = next(r for r in selector.select(criterion("BP > 140/90")) if r["fact_id"] == "bp")
    assert result["components"] == bp["components"]
    assert all(r["fact_id"] in selector.facts for r in facts)


def test_qualified_a1c_only_rejects_a_failed_explicit_numeric_clause():
    patient = patient_fixture()
    text = "poor control of blood glucose, HbA1c > 11.5%"
    patient["observations"] = [measurement(10)]
    assert refined_evidence_rule(criterion(text, "exclusion"), patient).decision == "NOT_MET"
    patient["observations"] = [measurement(12)]
    assert refined_evidence_rule(criterion(text, "exclusion"), patient) is None
