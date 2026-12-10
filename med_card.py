"""Shared medication-card UI: EHR lookup, recent-submission lookup, RAG engine
init, and the side-effects / RAG-analysis renderers used by both
Patient_portal_Sept26.py and Clinical_portal_Sept26.py.
"""
from __future__ import annotations

import html
import importlib.util
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from ade_utils import get_drug_class, get_top_ades
from clinical_logic import conditions_from_text
import ui_theme as ui

APP_DIR  = Path(__file__).resolve().parent
EHR_PATH = APP_DIR / "EHR_Diabetic_Patients_MultiMed.xlsx"


# ── EHR lookup ─────────────────────────────────────────────────────────────────

def _parse_medications(raw: str) -> list[dict]:
    meds = []
    for line in str(raw or "").splitlines():
        entry = line.strip()
        if not entry:
            continue
        if ":" in entry:
            name, dose = entry.split(":", 1)
            meds.append({"name": name.strip(), "dose": dose.strip()})
        else:
            meds.append({"name": entry, "dose": ""})
    return meds


@st.cache_data(show_spinner=False)
def load_ehr_table(mtime: float | None = None) -> pd.DataFrame:
    if not EHR_PATH.exists():
        return pd.DataFrame()
    return pd.read_excel(EHR_PATH, dtype=str)


def _row_to_patient(row) -> dict:
    notes = str(row.get("Clinical_Notes", "") or "")
    diabetes_type = str(row.get("Diabetes_Type", "")).strip()
    conditions = ([f"Diabetes ({diabetes_type})"] if diabetes_type else []) + conditions_from_text(notes)
    return {
        "clinical_notes": notes,
        "conditions":    conditions,
        "patient_id":    str(row.get("Patient_ID", "")).strip(),
        "name":          str(row.get("Full Name", "")).strip(),
        "age":           str(row.get("Age", "")).strip(),
        "gender":        str(row.get("Gender", "")).strip(),
        "diabetes_type": str(row.get("Diabetes_Type", "")).strip(),
        "medications":   _parse_medications(row.get("Medications_and_Dosages", "")),
    }


def find_patient(patient_id: str) -> dict | None:
    mtime = EHR_PATH.stat().st_mtime if EHR_PATH.exists() else None
    df = load_ehr_table(mtime)
    if df.empty:
        return None
    match = df[df["Patient_ID"].astype(str).str.strip().str.upper() == patient_id.strip().upper()]
    if match.empty:
        return None
    return _row_to_patient(match.iloc[0])


def find_patients_by_name(name: str) -> list[dict]:
    """Case-insensitive lookup by full name. Returns 0, 1, or more matches
    (exact match preferred over partial/contains match)."""
    name = name.strip()
    if not name:
        return []
    mtime = EHR_PATH.stat().st_mtime if EHR_PATH.exists() else None
    df = load_ehr_table(mtime)
    if df.empty:
        return []

    names_lower = df["Full Name"].astype(str).str.strip().str.lower()
    needle = name.lower()

    exact = df[names_lower == needle]
    if not exact.empty:
        return [_row_to_patient(row) for _, row in exact.iterrows()]

    partial = df[names_lower.str.contains(needle, regex=False, na=False)]
    return [_row_to_patient(row) for _, row in partial.iterrows()]


# ── Recent patient submissions (sidebar quick-pick list) ───────────────────────

def list_recent_submissions(limit: int = 15) -> list[dict]:
    """Patients with a saved patient_responses_*.json, most recent first."""
    entries = []
    for f in APP_DIR.glob("patient_responses_*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        pid = str(data.get("patient_id") or "").strip()
        if not pid:
            continue
        name = data.get("patient_name") or (data.get("ehr_record") or {}).get("name") or ""
        submission_time = str(data.get("submission_time") or "")
        entries.append({
            "patient_id": pid,
            "name": name,
            "submission_time": submission_time,
            "mtime": f.stat().st_mtime,
        })

    def _sort_key(e):
        return e["submission_time"] or "1970-01-01T00:00:00"

    entries.sort(key=_sort_key, reverse=True)

    # de-duplicate by patient_id (case-insensitive), keeping the most recent
    seen = set()
    deduped = []
    for e in entries:
        e["patient_id"] = e["patient_id"].upper()
        if e["patient_id"] in seen:
            continue
        seen.add(e["patient_id"])
        deduped.append(e)

    return deduped[:limit]


# ── RAG engine (lazy, shared across both portals) ─────────────────────────────

@st.cache_resource(show_spinner=False)
def init_rag_engine():
    try:
        from rag_engine import T2DMRAGEngine  # type: ignore
    except Exception:
        try:
            rag_path = APP_DIR / "4_rag_engine.py"
            spec = importlib.util.spec_from_file_location("rag_engine_fallback", rag_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)  # type: ignore[union-attr]
            T2DMRAGEngine = module.T2DMRAGEngine
        except Exception as exc:
            st.session_state["_rag_import_error"] = str(exc)
            return None
    try:
        return T2DMRAGEngine()
    except Exception as exc:
        st.session_state["_rag_init_error"] = str(exc)
        return None


# ── Styles ─────────────────────────────────────────────────────────────────────

def inject_med_card_styles():
    """Kept for compatibility. All styling now comes from ui_theme.inject()."""
    return None


# ── Patient info + medication list ─────────────────────────────────────────────

def render_patient_info(patient: dict, extra: str = "", side_html: str = ""):
    """Patient banner (avatar, demographics, conditions, medication count)."""
    ui.patient_banner(patient, side_html=side_html)


def list_patients() -> list[dict]:
    """All EHR patients (id, name, age) for the patient picker."""
    mtime = EHR_PATH.stat().st_mtime if EHR_PATH.exists() else None
    df = load_ehr_table(mtime)
    if df.empty:
        return []
    return [{"patient_id": str(r.get("Patient_ID", "")).strip(), "name": str(r.get("Full Name", "")).strip(),
             "age": str(r.get("Age", "")).strip()} for _, r in df.iterrows()]


# ── Side effects card (no RAG) ─────────────────────────────────────────────────

def _severity_list_html(items: list[dict]) -> str:
    if not items:
        return "<p class='ms-empty'>None listed in the reference data</p>"
    lis = []
    for e in items:
        se = html.escape(e.get("side_effect", ""))
        plain = e.get("plain", "")
        plain_html = f" <span>&middot; {html.escape(plain)}</span>" if plain else ""
        lis.append(f"<li>{se}{plain_html}</li>")
    return "<ul>" + "".join(lis) + "</ul>"


def medication_card_html(med: dict) -> str:
    med_name = (med.get("name") or "").strip()
    if not med_name:
        return ""
    dose = (med.get("dose") or "").strip()
    drug_class = get_drug_class(med_name)
    all_ades = get_top_ades(med_name, limit=12)
    common = [e for e in all_ades if e.get("severity") in ("Low", "Moderate")]
    serious = [e for e in all_ades if e.get("severity") in ("High", "Critical")]
    klass = ui.chip(drug_class, "brand") if drug_class else ui.chip("Class not in rule table", "gray")
    return (
        "<div class='ms-med'><div class='ms-med-head'><div>"
        f"<div class='ms-med-name'>{html.escape(med_name)}</div>"
        f"<div class='ms-med-dose'>{html.escape(dose) if dose else 'Dose not recorded'}</div></div>"
        f"<div>{klass}</div></div>"
        "<div class='ms-med-cols'>"
        f"<div class='ms-med-box'><h4>Common side effects</h4>{_severity_list_html(common)}</div>"
        f"<div class='ms-med-box serious'><h4>Serious side effects</h4>{_severity_list_html(serious)}</div>"
        "</div></div>"
    )


def render_medication_grid(medications: list[dict]):
    """All medication cards in one aligned two-column grid."""
    cards = "".join(medication_card_html(m) for m in medications)
    if cards:
        st.markdown(f"<div class='ms-grid-2'>{cards}</div>", unsafe_allow_html=True)


def render_side_effects_card(med: dict, idx: int):
    """Single medication card (kept for compatibility; prefer render_medication_grid)."""
    html_block = medication_card_html(med)
    if html_block:
        st.markdown(html_block, unsafe_allow_html=True)


# ── RAG analysis (own page) ─────────────────────────────────────────────────────

def render_rag_section(med: dict, idx: int, show_sources: bool = False, patient: dict | None = None):
    med_name = (med.get("name") or "").strip()
    if not med_name:
        return

    box = st.container(border=True)
    box.markdown("<span class='ms-card-anchor'></span>", unsafe_allow_html=True)
    state_key = f"rag_result_{idx}_{med_name}"
    head, btn = box.columns([4, 1], vertical_alignment="center")
    drug_class = get_drug_class(med_name)
    head.markdown(
        f"<div class='ms-med-head' style='margin:0'><div><div class='ms-med-name'>{html.escape(med_name)}</div>"
        f"<div class='ms-med-dose'>{html.escape(drug_class) if drug_class else 'Evidence-grounded safety summary'}"
        "</div></div></div>", unsafe_allow_html=True)
    label = "Regenerate" if st.session_state.get(state_key) else "Generate analysis"
    if btn.button(label, key=f"rag_btn_{idx}_{med_name}", type="primary", width="stretch"):
        engine = init_rag_engine()
        if engine is None:
            err = st.session_state.get("_rag_init_error") or st.session_state.get("_rag_import_error")
            st.session_state[state_key] = {"error": err or "RAG engine unavailable."}
        else:
            with box, st.spinner("Retrieving evidence and writing the summary..."):
                try:
                    patient = patient or {}
                    others = [m.get("name", "") for m in patient.get("medications", [])
                              if m.get("name") and m.get("name") != med_name]
                    result = engine.analyze_patient_medication(
                        drug_name=med_name,
                        patient_symptoms=patient.get("main_concern", "") or patient.get("symptoms", ""),
                        comorbidities=patient.get("conditions", []),
                        other_medications=others,
                    )
                    st.session_state[state_key] = result
                except Exception as exc:
                    st.session_state[state_key] = {"error": str(exc)}

    result = st.session_state.get(state_key)
    if not result:
        box.markdown("<p class='ms-empty' style='margin:0'>Not generated yet. The analysis retrieves reference "
                     "passages and summarises risks with citations.</p>", unsafe_allow_html=True)
        return
    if result.get("error"):
        box.error(result["error"])
        return
    level = ""
    try:
        from clinical_logic import parse_rag_risk_level
        level = parse_rag_risk_level(result.get("analysis", ""))
    except Exception:
        pass
    if level:
        box.markdown(ui.level_chip(level, f"Risk level: {level.title()}"), unsafe_allow_html=True)
    box.markdown(result.get("analysis", ""))
    if show_sources and result.get("sources"):
        chips = "".join(ui.chip(f"[{i}] {s_.get('source', 'Unknown')} · {s_.get('score', 0):.2f}", "gray")
                        for i, s_ in enumerate(result["sources"], 1))
        box.markdown(f"<div class='ms-chips'>{chips}</div>", unsafe_allow_html=True)
