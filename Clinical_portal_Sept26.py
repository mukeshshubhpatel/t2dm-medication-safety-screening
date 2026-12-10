"""
Clinical Portal — Check-in Review (triage queue of patient symptom surveys with
linked medications and a medication safety panel), Medications (side effects +
safety panel) and RAG Analysis (with source citations).

Run with: streamlit run Clinical_portal_Sept26.py --server.port 8504
"""
from __future__ import annotations

import streamlit as st

import ui_theme as ui
from clinical_review_ui import render_medication_safety, render_survey_review
from med_card import (
    find_patient,
    list_patients,
    render_medication_grid,
    render_patient_info,
    render_rag_section,
)

st.set_page_config(page_title="Clinical Portal · MedSafe T2DM", page_icon="🩺", layout="wide",
                   initial_sidebar_state="auto")


def patient_picker() -> dict | None:
    """Sidebar patient selector shared by the Medications and RAG pages."""
    patients = list_patients()
    with st.sidebar:
        st.markdown("<div class='ms-side-title'>Patient</div>", unsafe_allow_html=True)
        if not patients:
            st.caption("No EHR file found.")
            return None
        ids = [p["patient_id"] for p in patients]
        current = st.session_state.get("cp_active_pid") or st.query_params.get("pid") or ids[0]
        if current not in ids:
            current = ids[0]
        labels = {p["patient_id"]: f"{p['name']}  ·  {p['patient_id']}" for p in patients}
        pid = st.selectbox("Select a patient", ids, index=ids.index(current), format_func=lambda x: labels[x],
                           label_visibility="collapsed", key="cp_pid_select")
        st.session_state["cp_active_pid"] = pid
        st.caption(f"{len(patients)} patients in the EHR")
    return find_patient(pid)


def page_survey_review():
    render_survey_review(find_patient)


def page_medications():
    ui.app_bar("Clinical portal")
    patient = patient_picker()
    ui.page_head("Medication review", "Side effects for each medicine, plus interactions, burden scores and possible "
                 "prescribing cascades across the whole list.", eyebrow="Medications")
    if not patient:
        ui.card("No patient selected", "<p class='ms-empty'>Choose a patient in the sidebar.</p>")
        return
    medications = patient.get("medications", [])
    render_patient_info(patient)
    if not medications:
        ui.card("No medications", "<p class='ms-empty'>No medications on record for this patient.</p>")
        return
    render_medication_safety([m.get("name", "") for m in medications], age=patient.get("age"),
                             conditions=patient.get("conditions", []))
    ui.section(f"Medications ({len(medications)})")
    with st.spinner("Loading side-effect data..."):
        render_medication_grid(medications)
    ui.footer("Side effects from the drug-class rule table and SIDER. Screening aid for clinician review.")


def page_rag_analysis():
    ui.app_bar("Clinical portal")
    patient = patient_picker()
    ui.page_head("Evidence analysis", "Retrieval-augmented summaries for each medication, grounded in the reference "
                 "library and cited.", eyebrow="RAG analysis")
    if not patient:
        ui.card("No patient selected", "<p class='ms-empty'>Choose a patient in the sidebar.</p>")
        return
    render_patient_info(patient)
    medications = patient.get("medications", [])
    if not medications:
        ui.card("No medications", "<p class='ms-empty'>No medications on record for this patient.</p>")
        return
    ui.section(f"Medications ({len(medications)})")
    for idx, med in enumerate(medications):
        render_rag_section(med, idx, show_sources=True, patient=patient)
    ui.footer("AI-generated summaries can be wrong. Check the cited sources before acting.")


def main():
    ui.inject("clinician")
    pages = [
        st.Page(page_survey_review, title="Check-in review", icon=":material/assignment:", default=True),
        st.Page(page_medications, title="Medications", icon=":material/medication:", url_path="medications"),
        st.Page(page_rag_analysis, title="Evidence analysis", icon=":material/library_books:", url_path="evidence"),
    ]
    try:
        pg = st.navigation(pages, position="top")
    except TypeError:          # older Streamlit without top navigation
        pg = st.navigation(pages)
    pg.run()


if __name__ == "__main__":
    main()
