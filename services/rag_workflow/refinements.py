"""Question-focused retrieval and fully parsed evidence rules.

Legacy behavior remains selectable for controlled comparisons. These refinements
never consume labels or benchmark identifiers.
"""

import re

from .evidence_rules import evidence_rule
from .retrieve import Retriever
from .rules import assessment, normalized, unknown
from .schemas import Decision


class QuestionRetriever(Retriever):
    """Keep the requested topic separate from patient eligibility evidence."""

    def query_text(self, patient, question):
        return question.strip()


def refined_evidence_rule(criterion, patient):
    """Recognize complete equivalent wordings; preserve the original criterion."""
    text = normalized(criterion["criterion_text"])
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
