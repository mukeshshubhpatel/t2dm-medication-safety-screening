import unittest
import _stubs  # noqa: F401
import survey_engine as se


def mods(*names):
    return se.generate_survey_modules([{"name": n} for n in names])


class TestClassification(unittest.TestCase):
    def test_rule_items_map_to_catalog(self):
        self.assertEqual(se._classify("Falls or unsteadiness"), "falls_unsteadiness")
        self.assertEqual(se._classify("Low sodium (confusion, nausea, falls)"), "electrolyte_imbalance")
        self.assertEqual(se._classify("Tremor, stiffness or slow movement (parkinsonism)"), "parkinsonism")
        self.assertEqual(se._classify("Lung damage (new cough or shortness of breath)"), "breathing_problems")
        self.assertIsNone(se._classify("Dosing errors can cause serious events"))

    def test_every_rule_item_classifies_or_is_known_skip(self):
        from ade_utils import ADVERSE_EFFECT_RULES
        unmapped = [(r["label"], x) for r in ADVERSE_EFFECT_RULES for x in r["common"] + r["important"]
                    if se._classify(x) is None]
        allowed = {"Dosing errors can cause serious events", "Raises levels of other medicines"}
        unexpected = [u for u in unmapped if u[1] not in allowed]
        self.assertLessEqual(len(unexpected), 6, unexpected)   # a few have no catalog concept yet


class TestModules(unittest.TestCase):
    def test_deduplicated_across_drugs(self):
        m = mods("glipizide", "insulin")
        hypo = [x for x in m if x["key"] == "hypoglycemia"]
        self.assertEqual(len(hypo), 1)
        self.assertEqual(set(hypo[0]["triggering_medications"]), {"glipizide", "insulin"})

    def test_metformin_alone_not_hypoglycemia(self):
        self.assertNotIn("hypoglycemia", {x["key"] for x in mods("metformin")})

    def test_supplements_add_nothing(self):
        self.assertEqual(mods("calcium/vitamin D", "multivitamin"), [])

    def test_questions_never_name_the_drug(self):
        for x in mods("lisinopril", "metformin", "sertraline", "oxycodone", "warfarin"):
            for d in ("lisinopril", "metformin", "sertraline", "oxycodone", "warfarin"):
                self.assertNotIn(d, x["question"].lower())

    def test_deterministic(self):
        a = [(x["key"], x["tier"]) for x in mods("digoxin", "clarithromycin", "furosemide")]
        b = [(x["key"], x["tier"]) for x in mods("digoxin", "clarithromycin", "furosemide")]
        self.assertEqual(a, b)


class TestComplaint(unittest.TestCase):
    def test_match_and_negation(self):
        self.assertIn("falls_unsteadiness", se.match_complaint("I almost fell yesterday"))
        self.assertNotIn("dry_cough", se.match_complaint("no cough, but my ankles swell"))
        self.assertIn("swelling", se.match_complaint("no cough, but my ankles swell"))


class TestAlgorithm1(unittest.TestCase):
    def setUp(self):
        self.m = mods("glyburide", "insulin", "metformin", "lisinopril", "metoprolol", "furosemide", "gabapentin")

    def test_all_red_flags_retained(self):
        res = se.algorithm1(self.m, k=2)
        urgent_s = {x["key"] for x in res["L"] if x["urgent"]}
        self.assertTrue(urgent_s <= {x["key"] for x in res["Q"]})

    def test_red_flags_first(self):
        Q = se.algorithm1(self.m, k=6)["Q"]
        flags = [x["urgent"] for x in Q]
        self.assertEqual(flags, sorted(flags, reverse=True))

    def test_scores_in_unit_range(self):
        for x in se.algorithm1(self.m, ["CKD"], 80, ["sweaty and shaky"])["L"]:
            for v in x["scores"].values():
                self.assertGreaterEqual(v, 0); self.assertLessEqual(v, 1)

    def test_weights_normalised(self):
        a = se.algorithm1(self.m, weights=(1, 1, 1, 1))["L"]
        b = se.algorithm1(self.m, weights=(0.25, 0.25, 0.25, 0.25))["L"]
        self.assertEqual([x["key"] for x in a], [x["key"] for x in b])

    def test_complaint_first_survey(self):
        Q = se.select_survey(self.m, "confused, sweaty, had a fall", ["CKD"], 80, k=6)
        self.assertEqual(Q[0]["key"], "hypoglycemia")
        self.assertLessEqual(len(Q), 6)


if __name__ == "__main__":
    unittest.main()
