"""
Patient Survey (dynamic ADE screening) — patient types their name, we look
them up in the EHR silently (only the name is ever shown), and generate a
personalized symptom check-in based on their real medications. Questions
never name a drug and never ask the patient to judge causation — only
observable symptoms in plain language.

Run with: streamlit run Patient_survey_Sept26.py --server.port 8505
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import streamlit as st

import ui_theme as ui

from med_card import find_patients_by_name
from survey_engine import GENERIC_SERIOUS_FOLLOWUPS, generate_survey_modules, select_survey
from survey_review import RESPONSES_DIR

st.set_page_config(page_title="Symptom Check-In · MedSafe T2DM", page_icon="🩺", layout="centered",
                   initial_sidebar_state="collapsed")

SURVEY_LENGTH = 6  # K in Algorithm 1


def inject_styles():
    ui.inject("patient")
    st.markdown("""<style>
.block-container { max-width: 720px !important; padding-top: 2rem !important; }
header[data-testid="stHeader"] { display: none !important; }
div[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ms-card-anchor) { padding: 1.15rem 1.25rem !important; }
div[data-testid="stWidgetLabel"] p { font-weight: 600 !important; font-size: 17px !important; color: var(--ink) !important; line-height: 1.45; }
.stRadio [role="radiogroup"] > label { padding: .45rem 1.1rem !important; }
.stRadio [role="radiogroup"] > label p { font-size: 16px !important; }
.stButton > button[kind="primary"] { min-height: 3rem; }
.stButton > button p { font-size: 16px !important; }
</style>""", unsafe_allow_html=True)


def _save_response(patient: dict, modules: list[dict], extra_notes: str, last_visit_date,
                   main_concern: str = "") -> Path:
    payload = {
        "patient_id": patient["patient_id"],
        "patient_name": patient["name"],
        "generated_date": datetime.now().strftime("%Y-%m-%d"),
        "submitted_at": datetime.now().isoformat(),
        "last_visit_date": last_visit_date.isoformat() if last_visit_date else None,
        "main_concern": main_concern,
        "additional_notes": extra_notes,
        "modules": modules,
    }
    fname = f"ade_survey_{patient['patient_id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    RESPONSES_DIR.mkdir(exist_ok=True)
    path = RESPONSES_DIR / fname
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _render_followup(fu: dict, module_key: str):
    """Render one follow-up question by type; returns the answer."""
    key = f"fu_{module_key}_{fu['id']}"
    if fu["type"] == "choice":
        return st.radio(fu["text"], options=fu["options"], index=None, key=key, horizontal=True)
    if fu["type"] == "yes_no":
        return st.radio(fu["text"], options=["No", "Yes"], index=None, key=key, horizontal=True)
    if fu["type"] == "numeric":
        return st.text_input(fu["text"], key=key, placeholder="Leave blank if you're not sure")
    return None


def render_module(module: dict, position: int, total: int) -> dict:
    """Render one question (+ follow-ups if answered Yes). Returns the answer record."""
    tier = module["tier"]

    with st.container(border=True):
        st.markdown("<span class='ms-card-anchor'></span>", unsafe_allow_html=True)
        if total > 1:
            st.markdown(f"<span class='ms-qnum'>Question {position} of {total}</span>", unsafe_allow_html=True)
        answer = st.radio(
            module["question"], options=["No", "Yes", "Not sure"], index=None,
            key=f"ans_{module['key']}", horizontal=True,
        )

        record = {
            "key": module["key"],
            "tier": tier,
            "question": module["question"],
            "answer": answer,
            "triggering_medications": module["triggering_medications"],
        }

        # Serious modules always get the escalation triplet; every module
        # (serious or routine) also gets its own tailored follow-up, so a
        # "Yes" always carries useful detail into the clinical portal.
        followups_to_ask = (GENERIC_SERIOUS_FOLLOWUPS if tier == "serious" else []) \
            + module.get("extra_followups", [])

        if answer == "Yes" and followups_to_ask:
            st.markdown("<div class='ms-chip amber' style='margin:.3rem 0 .2rem'>A few more details</div>",
                        unsafe_allow_html=True)
            with st.container():
                followup_answers = {
                    fu["id"]: _render_followup(fu, module["key"]) for fu in followups_to_ask
                }
                record["followups"] = followup_answers

    return record


def _reset():
    for k in list(st.session_state.keys()):
        del st.session_state[k]


def main():
    inject_styles()

    if "survey_patient" in st.session_state:
        with st.sidebar:
            if st.button("🔄 Search another patient", width="stretch"):
                _reset()
                st.rerun()

    if "survey_patient" not in st.session_state:
        ui.brand_header("Symptom check-in")
        st.markdown("<div class='ms-hero'><h2>How have you been feeling?</h2><p>A short check-in about your health "
                    "since your last visit. It takes 3&ndash;5 minutes and goes straight to your care team.</p></div>",
                    unsafe_allow_html=True)
        name = st.text_input("Your full name", placeholder="e.g. Sarah Martin")
        if st.button("Start check-in", type="primary", width="stretch"):
            name = name.strip()
            if not name:
                st.warning("Please type your name to continue.")
            else:
                matches = find_patients_by_name(name)
                if not matches:
                    st.error(
                        "We couldn't find that name. Please check the spelling and try again, "
                        "or contact your clinic for help."
                    )
                elif len(matches) > 1:
                    st.warning(
                        "More than one person matches that name. Please enter your full name "
                        "exactly as it appears in your records, or contact your clinic for help."
                    )
                else:
                    st.session_state["survey_patient"] = matches[0]
                    st.rerun()
        return

    patient = st.session_state["survey_patient"]

    if st.session_state.get("survey_submitted"):
        ui.brand_header("Symptom check-in")
        st.markdown(f"<div class='ms-hero'><h2>Thank you, {ui.esc(patient['name'].split()[0])}</h2><p>Your check-in has "
                    "been sent to your care team. If anything gets worse, or you feel very unwell, call your clinic "
                    "or emergency services.</p></div>", unsafe_allow_html=True)
        if st.button("Start a new check-in"):
            _reset()
            st.rerun()
        return

    ui.brand_header("Symptom check-in", ui.chip(patient["name"], "brand"))
    st.markdown(f"<div class='ms-hero'><h2>Hi {ui.esc(patient['name'].split()[0])}</h2><p>Answer honestly. There are "
                "no wrong answers, and your care team will review everything you send.</p></div>",
                unsafe_allow_html=True)

    ui.step(1, "Your visit and your main concern", "Tell us in your own words first. We use it to choose your questions.")
    last_visit_date = st.date_input(
        "Date of your last visit", value=None, format="MM/DD/YYYY",
    )
    main_concern = st.text_area(
        "What is bothering you most right now? (optional)",
        placeholder="Example: I feel dizzy when I stand up, and I almost fell yesterday.",
        key="main_concern",
    )

    with st.spinner("Preparing your questions..."):
        modules = generate_survey_modules(patient.get("medications", []))

    # Algorithm 1: questions about the patient's own concern first, then
    # red-flag checks, then the rest by priority score (Equation 1).
    top_modules = select_survey(
        modules,
        complaint=main_concern,
        conditions=patient.get("conditions", []),
        age=patient.get("age"),
        k=SURVEY_LENGTH,
    )

    all_records = []
    ui.step(2, "A few questions about symptoms", "Since your last visit, have you had any of these?")

    if not top_modules:
        st.info("We don't have specific check-in questions for you right now, but let us know "
                 "below if anything has been bothering you.")
    else:
        for i, module in enumerate(top_modules, start=1):
            all_records.append(render_module(module, position=i, total=len(top_modules)))

    answered = sum(1 for r in all_records if r["answer"] is not None)
    if all_records:
        st.progress(answered / len(all_records), text=f"{answered} of {len(all_records)} questions answered")

    ui.step(3, "Anything else?", "Optional. Add anything you would like your care team to know.")
    extra_notes = st.text_area(
        "Anything else you'd like your care team to know? (optional)",
        placeholder="Type here...", label_visibility="collapsed",
    )

    if st.button("Submit check-in", type="primary", width="stretch"):
        if not last_visit_date:
            st.warning("Please select the date of your last visit.")
            return
        unanswered = [r for r in all_records if r["answer"] is None]
        if unanswered:
            st.warning(f"Please answer all questions before submitting ({len(unanswered)} left).")
        else:
            _save_response(patient, all_records, extra_notes, last_visit_date, main_concern)
            st.session_state["survey_submitted"] = True
            st.rerun()


if __name__ == "__main__":
    main()
