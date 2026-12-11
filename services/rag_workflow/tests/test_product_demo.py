"""The curated case has traceable facts; incomplete or contrary facts still matter."""

import copy
import json
import unittest

from services.rag_workflow.config import ROOT, Settings
from services.rag_workflow.data import DataStore, patient_facts, validate_patient
from services.rag_workflow.refinements import refined_evidence_rule


class ProductDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "services/rag_workflow/examples/product_demo/patient.json"
        cls.patient = json.loads(cls.path.read_text())
        store = DataStore(Settings())
        cls.criteria = {c["criterion_id"]: c for c in store.criteria["NCT04941794"]}

    def test_patient_provenance_and_reference_date(self):
        patient = validate_patient(copy.deepcopy(self.patient))
        self.assertTrue(patient["synthetic"])
        self.assertEqual(patient["demographics"]["age_years_at_reference"], 56)
        for fact in patient_facts(patient):
            self.assertEqual(ROOT / fact["source_file"], self.path)
            self.assertEqual(fact["subject_reference"], "Patient/DEMO-001")
            self.assertTrue(fact["source_resource_id"])

    def test_age_below_trial_threshold_is_a_barrier(self):
        criterion = self.criteria["NCT04941794_inc_002"]
        self.assertEqual(refined_evidence_rule(criterion, self.patient).decision, "MET")
        younger = copy.deepcopy(self.patient)
        younger["demographics"].update(age_years_at_reference=45, birth_date="1981-06-15")
        self.assertEqual(refined_evidence_rule(criterion, younger).decision, "NOT_MET")

    def test_missing_history_stays_unknown_and_positive_history_excludes(self):
        criterion = self.criteria["NCT04941794_exc_001"]
        self.assertEqual(refined_evidence_rule(criterion, self.patient).decision, "NOT_MET")
        missing = copy.deepcopy(self.patient)
        missing["observations"] = [
            f for f in missing["observations"] if f["source_resource_id"] != "heart-failure-history"
        ]
        self.assertEqual(refined_evidence_rule(criterion, missing).decision, "UNKNOWN")
        positive = copy.deepcopy(self.patient)
        positive["observations"][0]["value"]["data"] = "History of chronic heart failure."
        self.assertEqual(refined_evidence_rule(criterion, positive).decision, "MET")


if __name__ == "__main__":
    unittest.main()
