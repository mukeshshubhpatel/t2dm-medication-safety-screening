"""
Patient Portal — My medicines (side effects and serious warning signs for each
medicine) and Medicine information (evidence-based summaries), navigable within
the same app. Patients sign in with their Patient ID and only see their own record.

Run with: streamlit run Patient_portal_Sept26.py --server.port 8503
"""
from __future__ import annotations

import streamlit as st

import ui_theme as ui
from med_card import find_patient, render_medication_grid, render_patient_info, render_rag_section

st.set_page_config(page_title="Patient Portal · MedSafe T2DM", page_icon="🩺", layout="wide",
                   initial_sidebar_state="collapsed")


def sign_in() -> dict | None:
    """Patient ID sign-in on the page itself. Returns the patient once signed in."""
    pid = st.session_state.get("pp_active_pid", "")
    patient = find_patient(pid) if pid else None
    if patient:
        with st.sidebar:
            st.markdown(f"<div class='ms-side-title'>Signed in</div><p style='margin:0 0 .6rem'><b>"
                        f"{ui.esc(patient['name'])}</b><br><span style='color:var(--muted)'>ID {ui.esc(pid)}</span></p>",
                        unsafe_allow_html=True)
            if st.button("Sign out", width="stretch"):
                st.session_state.pop("pp_active_pid", None)
                st.rerun()
        return patient

    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        ui.brand_header("Patient portal")
        st.markdown("<div class='ms-hero'><h2>Your medicines, explained</h2><p>See what each of your medicines is for, "
                    "the side effects to watch for, and when to call your care team.</p></div>", unsafe_allow_html=True)
        with st.form("pp_signin", border=False):
            entered = st.text_input("Patient ID", placeholder="e.g. P001", help="Printed on your appointment letter.")
            if st.form_submit_button("View my medicines", type="primary", width="stretch"):
                if find_patient(entered.strip().upper()) if entered.strip() else None:
                    st.session_state["pp_active_pid"] = entered.strip().upper()
                    st.rerun()
                else:
                    st.error("We couldn't find that Patient ID. Please check it, or contact your clinic.")
        ui.footer("This portal shows general information about your medicines. It does not replace advice from your "
                  "doctor or pharmacist.")
    return None


def page_medications():
    patient = sign_in()
    if not patient:
        return
    ui.brand_header("Patient portal", ui.chip(patient["name"], "brand"))
    ui.page_head("My medicines", "What to watch for with each of your medicines. Tell your care team about any new "
                 "or worrying symptom.", eyebrow="Patient portal")
    render_patient_info(patient)
    medications = patient.get("medications", [])
    if not medications:
        ui.card("No medicines on record", "<p class='ms-empty'>Contact your clinic if this looks wrong.</p>")
        return
    ui.section(f"Your medicines ({len(medications)})")
    with st.spinner("Loading your medicines..."):
        render_medication_grid(medications)
    ui.footer("If you have a serious side effect, such as swelling of the face or throat, trouble breathing, or very "
              "low blood sugar that does not improve, call emergency services.")


def page_rag_analysis():
    patient = sign_in()
    if not patient:
        return
    ui.brand_header("Patient portal", ui.chip(patient["name"], "brand"))
    ui.page_head("Medicine information", "Plain-language summaries drawn from trusted medicine references.",
                 eyebrow="Patient portal")
    medications = patient.get("medications", [])
    if not medications:
        ui.card("No medicines on record", "<p class='ms-empty'>Contact your clinic if this looks wrong.</p>")
        return
    for idx, med in enumerate(medications):
        render_rag_section(med, idx, show_sources=False, patient=patient)
    ui.footer("Summaries are generated automatically and can be wrong. Ask your doctor or pharmacist before changing "
              "how you take any medicine.")


def main():
    ui.inject("patient")
    pages = [
        st.Page(page_medications, title="My medicines", icon=":material/medication:", default=True),
        st.Page(page_rag_analysis, title="Medicine information", icon=":material/menu_book:", url_path="information"),
    ]
    try:
        pg = st.navigation(pages, position="top")
    except TypeError:
        pg = st.navigation(pages)
    pg.run()


if __name__ == "__main__":
    main()
