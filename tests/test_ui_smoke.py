"""Smoke test: run the clinical review page code against a fake Streamlit to catch crashes."""
import sys, types, unittest, json, tempfile
from pathlib import Path
from unittest import mock
import _stubs  # noqa: F401


class FakeSt(types.ModuleType):
    def __init__(self):
        super().__init__("streamlit")
        self.session_state = {}
        self.query_params = {}
        self.html_out = []
        self.sidebar = mock.MagicMock()
        self.sidebar.__enter__ = lambda s: s
        self.sidebar.__exit__ = lambda *a: False
        self.calls = []

    def columns(self, n, **k):
        n = n if isinstance(n, int) else len(n)
        return [mock.MagicMock() for _ in range(n)]

    def expander(self, *a, **k):
        m = mock.MagicMock(); m.__enter__ = lambda s: s; m.__exit__ = lambda *a: False
        return m

    def button(self, *a, **k):
        return False

    def markdown(self, body="", *a, **k):
        self.calls.append("markdown"); self.html_out.append(str(body))

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append(name)
        return f


class TestClinicalReviewPage(unittest.TestCase):
    def test_render(self):
        fake = FakeSt()
        fake.cache_data = sys.modules["streamlit"].cache_data if hasattr(sys.modules.get("streamlit"), "cache_data") else (lambda f: f)
        with mock.patch.dict(sys.modules, {"streamlit": fake}):
            sys.modules.pop("clinical_review_ui", None); sys.modules.pop("ui_theme", None)
            import clinical_review_ui as ui
            survey = {"patient_id": "P003", "patient_name": "Test", "submitted_at": "2026-10-30T10:00:00",
                      "main_concern": "dizzy and almost fell",
                      "modules": [{"key": "hypoglycemia", "tier": "serious", "question": "Q?", "answer": "Yes",
                                   "triggering_medications": ["Glipizide"], "followups": {"severity": "Bad"}}]}
            with tempfile.TemporaryDirectory() as d:
                Path(d, "ade_survey_P003_x.json").write_text(json.dumps(survey))
                with mock.patch.object(ui, "load_surveys", lambda: __import__("survey_review").load_surveys(Path(d))):
                    patient = {"name": "Test", "age": "78", "conditions": ["chronic kidney disease"],
                               "medications": [{"name": "Glipizide"}, {"name": "Metformin"}, {"name": "Gabapentin"}]}
                    ui.render_survey_review(lambda pid: patient)
            page = "".join(fake.html_out)
            self.assertIn("ms-table", page)          # answers table rendered
            self.assertIn("Urgent", page)            # triage shown
            self.assertIn("dizzy and almost fell", page)
            self.assertIn("download_button", fake.calls)
            note = ui.build_note(dict(survey, triage="URGENT", triage_reasons=["x"]), patient, {"Glipizide": ["hypoglycemia"]})
            self.assertIn("Main concern: dizzy and almost fell", note)


if __name__ == "__main__":
    unittest.main()
