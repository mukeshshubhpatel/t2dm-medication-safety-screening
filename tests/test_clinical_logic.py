import unittest
import _stubs  # noqa: F401
import clinical_logic as cl


class TestInteractions(unittest.TestCase):
    def pairs(self, meds):
        return {i["pair"] for i in cl.find_interactions(meds)}

    def test_known_pairs(self):
        self.assertIn("warfarin + trimethoprim-sulfamethoxazole", self.pairs(["warfarin", "trimethoprim-sulfamethoxazole"]))
        self.assertIn("simvastatin + diltiazem", self.pairs(["simvastatin", "diltiazem"]))
        self.assertIn("insulin + glyburide", self.pairs(["insulin", "glyburide"]))

    def test_no_false_pair(self):
        self.assertEqual(cl.find_interactions(["metformin", "atorvastatin"]), [])

    def test_major_sorted_first(self):
        ix = cl.find_interactions(["oxycodone", "lorazepam", "zolpidem"])
        self.assertEqual(ix[0]["severity"], "Major")


class TestBurdens(unittest.TestCase):
    def test_acb(self):
        self.assertEqual(cl.anticholinergic_burden(["oxybutynin 5mg", "metformin"])["score"], 3)
        self.assertEqual(cl.anticholinergic_burden(["metformin"])["level"], "NONE")

    def test_sedatives(self):
        self.assertEqual(cl.sedative_load(["oxycodone", "gabapentin", "lorazepam"])["level"], "HIGH")

    def test_cascades(self):
        self.assertTrue(cl.possible_cascades(["amlodipine", "furosemide"]))
        self.assertFalse(cl.possible_cascades(["amlodipine", "metformin"]))


class TestHypoRisk(unittest.TestCase):
    def test_kidney_raises_score_only_with_su_or_insulin(self):
        base = cl.hypoglycemia_risk(["glipizide"], 70)["score"]
        self.assertEqual(cl.hypoglycemia_risk(["glipizide"], 70, ["CKD"])["score"], base + 2)
        self.assertEqual(cl.hypoglycemia_risk(["metformin"], 70, ["CKD"])["breakdown"]["Kidney"], 0)

    def test_brand_insulin_counts(self):
        self.assertIn("Insulin use", cl.hypoglycemia_risk(["Lantus 20 units"])["factors"])

    def test_beta_blocker_flag(self):
        self.assertTrue(any("mask" in f for f in cl.hypoglycemia_risk(["metoprolol", "insulin"])["factors"]))


class TestParsing(unittest.TestCase):
    def test_risk_level(self):
        self.assertEqual(cl.parse_rag_risk_level("Risk Level: HIGH"), "HIGH")
        self.assertEqual(cl.parse_rag_risk_level("## Risk Level\n**MODERATE**"), "MODERATE")
        self.assertEqual(cl.parse_rag_risk_level("Risk Level: LOW. Not HIGH."), "LOW")
        self.assertEqual(cl.parse_rag_risk_level("nothing"), "")

    def test_conditions_from_text(self):
        self.assertEqual(cl.conditions_from_text("CKD 3b, CHF"), ["chronic kidney disease", "heart failure"])


if __name__ == "__main__":
    unittest.main()
