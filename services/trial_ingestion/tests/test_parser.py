"""Parser unit tests run in the processing container with Python's standard library."""

import unittest

from services.trial_ingestion.scripts.normalize_trial import normalize_trial
from services.trial_ingestion.scripts.parse_criteria import split_criteria, split_sections


class ParserTests(unittest.TestCase):
    def test_sections_keep_inclusion_and_exclusion_separate(self):
        sections = split_sections(
            "Inclusion Criteria:\n- Age over 18\nExclusion Criteria:\n- Pregnancy"
        )
        self.assertEqual(split_criteria(sections["inclusion"]), ["Age over 18"])
        self.assertEqual(split_criteria(sections["exclusion"]), ["Pregnancy"])

    def test_unlabelled_or_reversed_sections_are_not_guessed(self):
        self.assertIsNone(split_sections("Adults only; ask the investigator about exceptions."))
        self.assertIsNone(
            split_sections("Exclusion Criteria:\nPregnancy\nInclusion Criteria:\nAdults")
        )

    def test_numbered_criteria_remain_separate(self):
        self.assertEqual(
            split_criteria("1. Age over 18\n2. Confirmed diabetes"),
            ["Age over 18", "Confirmed diabetes"],
        )

    def test_missing_registry_fields_are_not_invented(self):
        trial = normalize_trial(
            {"protocolSection": {"identificationModule": {"nctId": "NCT00000001"}}}
        )
        self.assertEqual(trial["trial_id"], "NCT00000001")
        self.assertIsNone(trial["minimum_age"])
        self.assertEqual(trial["locations"], [])


if __name__ == "__main__":
    unittest.main()
