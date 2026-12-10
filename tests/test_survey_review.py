import json, tempfile, unittest
from pathlib import Path
import _stubs  # noqa: F401
import survey_review as sr


def module(key, tier, answer, meds=("drugA",), **fu):
    return {"key": key, "tier": tier, "question": f"Q {key}?", "answer": answer,
            "triggering_medications": list(meds), "followups": fu}


class TestTriage(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(sr.triage({"modules": [module("hypoglycemia", "serious", "Yes")]})[0], "URGENT")
        self.assertEqual(sr.triage({"modules": [module("headache", "routine", "Yes")]})[0], "REVIEW")
        self.assertEqual(sr.triage({"modules": [module("headache", "routine", "Yes", severity="Very bad")]})[0], "URGENT")
        self.assertEqual(sr.triage({"modules": [module("headache", "routine", "No")]})[0], "ROUTINE")
        self.assertEqual(sr.triage({"modules": [], "main_concern": "dizzy"})[0], "REVIEW")

    def test_load_sorts_urgent_first(self):
        with tempfile.TemporaryDirectory() as d:
            for i, (ans, tier) in enumerate([("No", "routine"), ("Yes", "serious")]):
                Path(d, f"ade_survey_P{i}_x.json").write_text(json.dumps(
                    {"patient_id": f"P{i}", "submitted_at": f"2026-10-0{i+1}T10:00:00",
                     "modules": [module("k", tier, ans)]}))
            Path(d, "ade_survey_bad.json").write_text("{not json")
            s = sr.load_surveys(Path(d))
            self.assertEqual([x["patient_id"] for x in s], ["P1", "P0"])

    def test_culprits_and_rows(self):
        sv = {"modules": [module("dizziness", "routine", "Yes", ["amlodipine", "lisinopril"]),
                          module("dry_cough", "routine", "Yes", ["lisinopril"]),
                          module("headache", "routine", "No", ["amlodipine"])]}
        self.assertEqual(list(sr.possible_culprits(sv))[0], "lisinopril")
        self.assertEqual(sr.answer_rows(sv)[-1]["Answer"], "No")


if __name__ == "__main__":
    unittest.main()
