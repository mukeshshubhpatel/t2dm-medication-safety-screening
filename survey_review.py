"""Survey-response loading and triage (pure logic, no Streamlit) for the clinical portal."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)
APP_DIR = Path(__file__).resolve().parent
RESPONSES_DIR = APP_DIR / "responses"  # check-ins saved by Patient_survey_Sept26.py

TRIAGE_ORDER = {"URGENT": 0, "REVIEW": 1, "ROUTINE": 2}


def load_surveys(folder: Path = RESPONSES_DIR) -> list[dict]:
    """All saved ade_survey_*.json files, newest first, with a triage level attached."""
    surveys = []
    for f in folder.glob("ade_survey_*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Skipping unreadable survey file %s: %s", f.name, exc)
            continue
        data["_file"] = f.name
        data["triage"], data["triage_reasons"] = triage(data)
        surveys.append(data)
    surveys.sort(key=lambda d: (TRIAGE_ORDER[d["triage"]], _neg_time(d.get("submitted_at"))))
    return surveys


def _neg_time(ts) -> float:
    try:
        return -datetime.fromisoformat(str(ts)).timestamp()
    except Exception:
        return 0.0


def triage(survey: dict) -> tuple[str, list[str]]:
    """URGENT: a serious item answered Yes, or any Yes needing care / rated 'Very bad'.
    REVIEW: any Yes or Unsure. ROUTINE: everything No."""
    urgent, review = [], []
    for m in survey.get("modules", []):
        ans = str(m.get("answer") or "")
        fu = m.get("followups") or {}
        label = m.get("key", "").replace("llm_", "").replace("_", " ").capitalize()
        if ans == "Yes":
            if m.get("tier") == "serious":
                urgent.append(f"Serious: {label}")
            elif fu.get("care_sought") == "Yes" or fu.get("severity") == "Very bad":
                urgent.append(f"Severe or needed care: {label}")
            else:
                review.append(f"Reported: {label}")
        elif ans in ("Not sure", "Unsure"):
            review.append(f"Unsure: {label}")
    if survey.get("main_concern", "").strip():
        review.append("Patient described a concern")
    if urgent:
        return "URGENT", urgent + review
    if review:
        return "REVIEW", review
    return "ROUTINE", ["No symptoms reported"]


def answer_rows(survey: dict) -> list[dict]:
    """One row per question, positive answers first."""
    rank = {"Yes": 0, "Not sure": 1, "Unsure": 1, "No": 2}
    rows = []
    for m in survey.get("modules", []):
        fu = m.get("followups") or {}
        rows.append({
            "Question": m.get("question", ""),
            "Answer": m.get("answer") or "-",
            "Tier": m.get("tier", ""),
            "How bad": fu.get("severity", ""),
            "Still happening": fu.get("ongoing", ""),
            "Needed care": fu.get("care_sought", ""),
            "Other detail": "; ".join(f"{k}: {v}" for k, v in fu.items()
                                      if k not in ("severity", "ongoing", "care_sought") and v),
            "Possible culprit drugs": ", ".join(m.get("triggering_medications", [])),
        })
    rows.sort(key=lambda r: (rank.get(r["Answer"], 3), r["Tier"] != "serious"))
    return rows


def possible_culprits(survey: dict) -> dict[str, list[str]]:
    """Medication -> symptoms answered Yes that it is linked to (strongest signal first)."""
    out: dict[str, list[str]] = {}
    for m in survey.get("modules", []):
        if m.get("answer") == "Yes":
            for med in m.get("triggering_medications", []):
                out.setdefault(med, []).append(m.get("key", "").replace("_", " "))
    return dict(sorted(out.items(), key=lambda kv: -len(kv[1])))
