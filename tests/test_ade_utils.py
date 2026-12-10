import unittest
import _stubs  # noqa: F401
import ade_utils as a


class TestRules(unittest.TestCase):
    def test_ccb_split(self):
        self.assertIn("dihydropyridine", a.get_drug_class("amlodipine").lower())
        self.assertIn("non-dihydropyridine", a.get_drug_class("diltiazem").lower())

    def test_salt_names_do_not_hit_potassium_rule(self):
        self.assertEqual(a.get_drug_class("losartan potassium"), "ARBs")
        self.assertEqual(a.get_drug_class("potassium chloride"), "Potassium supplements")

    def test_amlodipine_has_no_heart_failure_warning(self):
        rule = a._match_rule("amlodipine")
        self.assertFalse(any("heart failure" in x.lower() for x in rule["common"] + rule["important"]))

    def test_metformin_rule_has_no_hypoglycemia(self):
        rule = a._match_rule("metformin")
        self.assertFalse(any("hypoglyc" in x.lower() for x in rule["common"] + rule["important"]))

    def test_every_rule_well_formed(self):
        for r in a.ADVERSE_EFFECT_RULES:
            for k in ("match", "label", "common", "important"):
                self.assertIn(k, r, r.get("label"))
            self.assertTrue(r["match"], r["label"])

    def test_sider_synonyms(self):
        self.assertEqual(a.SIDER_SYNONYMS["glyburide"], "glibenclamide")

    def test_frequency_parsing(self):
        self.assertAlmostEqual(a.parse_frequency_value("21%"), 0.21)
        self.assertEqual(a.parse_frequency_value(""), 0.0)


if __name__ == "__main__":
    unittest.main()
