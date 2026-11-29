"""Question-focused retrieval and fully parsed evidence rules.

Legacy behavior remains selectable for controlled comparisons. These refinements
never consume labels or benchmark identifiers.
"""

import re

from .data import event_date, label, parse_date
from .evidence_rules import evidence_rule
from .retrieve import ContextSelector, Retriever
from .rules import assessment, canonical_unit, evaluate_measurement, normalized, shift_back, unknown
from .schemas import Decision


class QuestionRetriever(Retriever):
    """Keep the requested topic separate from patient eligibility evidence."""

    def query_text(self, patient, question):
        return question.strip()


class EvidenceContextSelector(ContextSelector):
    """Expand search terms only; never invent facts or rewrite the criterion."""

    def query_text(self, criterion):
        text = criterion["criterion_text"]
        aliases = (
            (r"\bbp\b|blood pressure", "blood pressure systolic diastolic"),
            (r"\b(?:hba1c?|a1c)\b", "hemoglobin a1c"),
            (r"\b(?:egfr|glomerular)\b", "estimated glomerular filtration rate"),
            (r"\bacr\b|albumin", "urinary microalbumin creatinine ratio"),
            (r"\bsmok\w*", "tobacco smoking smoker"),
            (r"\b(?:illicit|drug usage)\b", "drug misuse misuses DAST"),
            (r"\b(?:illiterate|literacy)\b", "literacy education school certificate"),
            (r"diabetic therapy", "diabetes insulin medication metformin"),
        )
        return " ".join(
            [text, *[terms for pattern, terms in aliases if re.search(pattern, text, re.I)]]
        )


def renal_measurement_rule(criterion, patient):
    """Only explicitly named measurements, numeric thresholds and source units."""
    text = normalized(criterion["criterion_text"])
    measures = (
        (
            "egfr",
            r"(?:eGFR|estimated glomerular filtration rate)",
            r"mL/min/(?:1\.73\s*m(?:2|²|\^2)|\{1\.73_m2\})",
        ),
        (
            "uacr",
            r"(?:UACR|urinary albumin[- /]creatinine ratio|urine albumin[- /]creatinine ratio|a ratio of urinary albumin \(in mg/L\) to urinary creatinine \(in g/L\) \(ACR\))",
            r"mg/g",
        ),
    )
    for kind, name, units in measures:
        match = re.fullmatch(
            name + rf"\s*(?P<op>>=|<=|>|<)\s*(?P<low>\d+(?:\.\d+)?)\s*(?P<units>{units})",
            text,
            re.I,
        )
        if match:
            return evaluate_measurement(
                criterion,
                patient,
                {
                    **match.groupdict(),
                    "kind": kind,
                    "measure": kind.upper(),
                    "units": canonical_unit(match["units"]),
                },
            )
    return None


def diabetes_duration_rule(criterion, patient):
    text = normalized(criterion["criterion_text"])
    disease = r"(?:type 2 diabetes(?: mellitus)?|DM type 2)"
    duration = re.fullmatch(
        rf"(?:patients? with )?{disease} (?:of )?(more than|at least) (\d+|one|two)[- ]years? duration",
        text,
        re.I,
    )
    recent = re.fullmatch(
        rf"{disease} diagnosed within the last (\d+|one|two) years?(?: according to the American Diabetes Association \(ADA\) criteria)?",
        text,
        re.I,
    )
    if not duration and not recent:
        return None
    anchor = parse_date(patient.get("reference_date"))
    if anchor is None:
        return unknown(criterion, "A reference date is needed for diagnosis duration.")
    raw_count = duration[2] if duration else recent[1]
    count = {"one": 1, "two": 2}.get(raw_count.lower())
    cutoff = shift_back(anchor, count if count is not None else int(raw_count), "year")
    refs = []
    for fact in patient.get("conditions", []):
        codes = (fact.get("code") or {}).get("coding", [])
        confirmed = (fact.get("raw_verification_status") or {}).get("coding", [])
        if not any(
            c.get("system") == "http://snomed.info/sct" and c.get("code") == "44054006"
            for c in codes
        ):
            continue
        if not any(c.get("code") == "confirmed" for c in confirmed):
            continue
        when = parse_date(fact.get("recorded_date") if recent else fact.get("onset_date"))
        if (
            when
            and when <= anchor
            and (
                when < cutoff or (duration and duration[1].lower() == "at least" and when == cutoff)
            )
        ):
            refs.append(fact["fact_id"])
    if refs:
        return assessment(
            criterion,
            Decision.MET if duration else Decision.NOT_MET,
            f"Confirmed type 2 diabetes is documented before the {cutoff} boundary relative to {anchor}. "
            + (
                "This establishes the stated minimum duration."
                if duration
                else "The recent-diagnosis condition is not met; no interpretation of ADA diagnostic criteria was added."
            ),
            refs,
        )
    return unknown(
        criterion,
        "No confirmed, dated diagnosis establishes the requested duration; a recent entry does not prove the first diagnosis date.",
    )


def smoking_status_rule(criterion, patient):
    if normalized(criterion["criterion_text"]).lower() not in {"smoker", "smokers"}:
        return None  # A dated status cannot prove absence throughout a later time window.
    anchor = parse_date(patient.get("reference_date"))
    rows = []
    for fact in patient.get("observations", []):
        if "smoking status" not in label(fact).lower() or fact.get("raw_status") not in {
            "final",
            "amended",
            "corrected",
        }:
            continue
        when = parse_date(event_date(fact))
        value = fact.get("value") or {}
        if (
            not when
            or not anchor
            or when > anchor
            or value.get("type") != "CodeableConcept"
            or not isinstance(value.get("data"), dict)
        ):
            continue
        status = label({"code": value["data"]}).lower()
        decision = (
            Decision.NOT_MET
            if status == "never smoker"
            else Decision.MET
            if status in {"current every day smoker", "current some day smoker"}
            else Decision.UNKNOWN
        )
        rows.append((when, decision, fact["fact_id"]))
    if rows:
        latest = max(r[0] for r in rows)
        current = [r for r in rows if r[0] == latest]
        if len({r[1] for r in current}) == 1 and current[0][1] != Decision.UNKNOWN:
            return assessment(
                criterion,
                current[0][1],
                f"The latest documented smoking status at {latest} explicitly states the category; no later or windowed absence is inferred.",
                [r[2] for r in current],
            )
    return unknown(
        criterion, "An explicit, dated and non-conflicting smoking status is unavailable."
    )


def refined_evidence_rule(criterion, patient):
    """Recognize complete equivalent wordings; preserve the original criterion."""
    text = normalized(criterion["criterion_text"])
    for checker in (renal_measurement_rule, diabetes_duration_rule, smoking_status_rule):
        result = checker(criterion, patient)
        if result is not None:
            return result
    canonical = None
    age = re.fullmatch(
        r"(?:age[d]?\s*)?(\d+)\s*(?:years?\s*)?or (above|older|below|younger)",
        text,
        re.IGNORECASE,
    )
    patient_age = re.fullmatch(
        r"patients?\s*(>=|<=|>|<)\s*(\d+)\s*years?\s*(?:of age)?",
        text,
        re.IGNORECASE,
    )
    if age and re.search(r"\bage[d]?\b|\byears?\b", text, re.IGNORECASE):
        operator = ">=" if age[2].lower() in {"above", "older"} else "<="
        canonical = f"Age {operator} {age[1]} years"
    elif patient_age:
        canonical = f"Age {patient_age[1]} {patient_age[2]} years"
    elif re.match(r"^A1C\b", text, re.IGNORECASE):
        canonical = re.sub(r"^A1C\b", "HbA1c", text, flags=re.IGNORECASE)
    qualified_a1c = re.fullmatch(
        r"poor control of blood glucose,\s*(HbA1c\s*[<>]=?\s*\d+(?:\.\d+)?\s*%)", text, re.I
    )
    if qualified_a1c:
        result = evidence_rule({**criterion, "criterion_text": qualified_a1c[1]}, patient)
        if result is not None and result.decision == Decision.NOT_MET:
            return result.model_copy(update={"criterion_text": criterion["criterion_text"]})
    if canonical:
        result = evidence_rule({**criterion, "criterion_text": canonical}, patient)
        if result is not None:
            return result.model_copy(update={"criterion_text": criterion["criterion_text"]})

    # The registry explicitly supplies both thresholds. No unit conversion or
    # normal reference range is inferred; each comparison uses matching source units.
    dual = re.fullmatch(
        r"(?:HbA1c|A1c|hemoglobin A1c)\s*(<=|>=|<|>)\s*(\d+(?:\.\d+)?)\s*%"
        r"\s+or\s+(\d+(?:\.\d+)?)\s*mmol/mol",
        text,
        re.IGNORECASE,
    )
    if dual:
        branches = []
        for value, unit in ((dual[2], "%"), (dual[3], "mmol/mol")):
            # The legacy parser intentionally does not support mmol/mol. For
            # this explicit alternate unit, retain the source value and compare
            # through the same date/conflict validator with a matching-unit spec.
            from .rules import evaluate_measurement

            branches.append(
                evaluate_measurement(
                    criterion,
                    patient,
                    {
                        "measure": "HbA1c",
                        "kind": "hba1c",
                        "op": dual[1],
                        "low": value,
                        "units": unit,
                    },
                )
            )
        if any("Conflicting" in row.reason for row in branches):
            return unknown(criterion, "Conflicting HbA1c evidence in supplied units.")
        known = [row for row in branches if row.decision != Decision.UNKNOWN]
        if known and len({row.decision for row in known}) == 1:
            return assessment(
                criterion,
                known[0].decision,
                "Checked the explicitly supplied HbA1c threshold in the source measurement's unit. "
                + " ".join(row.reason for row in known),
                list(dict.fromkeys(key for row in known for key in row.evidence_fact_ids)),
            )
        return unknown(criterion, "HbA1c evidence is missing or conflicting across supplied units.")

    if criterion["criterion_type"] == "inclusion" and text.lower() in {
        "male or female",
        "irrespective of sex",
    }:
        demo = patient["demographics"]
        if demo.get("gender") in {"male", "female"}:
            return assessment(
                criterion,
                Decision.MET,
                "The recorded demographic category is included by this unrestricted criterion; "
                "no anatomical or pregnancy status is inferred.",
                [demo["fact_id"]],
            )
        return unknown(
            criterion, "The demographic category needed for this wording is unavailable."
        )
    return evidence_rule(criterion, patient)
