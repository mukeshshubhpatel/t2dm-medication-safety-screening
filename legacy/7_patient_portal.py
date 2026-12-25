"""
Module 7: Patient Portal (View & Update)
Legacy prototype, superseded by Patient_survey_Sept26.py.
Run from the project folder: streamlit run legacy/7_patient_portal.py
"""

from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import sys

APP_DIR   = Path(__file__).resolve().parent   # legacy/: patient_responses_*.json
ROOT      = APP_DIR.parent                   # project root: shared modules and EHR workbook
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(APP_DIR))

from healthcare_ui import inject_theme  # noqa: E402
from ade_utils import get_top_ades  # noqa: E402

EHR_PATH  = ROOT / "EHR_Diabetic_Patients_MultiMed.xlsx"
XML_NS    = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

st.set_page_config(
    page_title="Patient Portal",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

SYMPTOM_OPTIONS = [
    "Nausea or vomiting", "Diarrhea", "Stomach pain or bloating", "Loss of appetite",
    "Shakiness or tremors", "Sweating", "Dizziness or lightheadedness", "Confusion",
    "Blurred vision", "Headache", "Rapid heartbeat", "Fatigue or weakness",
    "Shortness of breath", "Swelling in feet or ankles", "Skin rash", "Frequent urination",
]



# ── EHR parsing (from EHR_Diabetic_Patients_MultiMed.xlsx) ────────────────────

def _col_index(ref: str) -> int:
    idx = 0
    for c in ref:
        if c.isalpha():
            idx = idx * 26 + (ord(c.upper()) - 64)
    return idx


def _cell_value(cell, shared: list[str]) -> str:
    t = cell.attrib.get("t")
    if t == "inlineStr":
        return "".join(n.text or "" for n in cell.iterfind(".//a:t", XML_NS)).strip()
    v = cell.find("a:v", XML_NS)
    if v is None or v.text is None:
        return ""
    raw = v.text.strip()
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    return raw


def _norm_header(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(v or "").strip().lower())


def _norm_date(v: str) -> str:
    text = str(v or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        try:
            n = int(float(text))
            if 1 <= n <= 60000:
                return (datetime(1899, 12, 30) + timedelta(days=n)).strftime("%Y-%m-%d")
        except ValueError:
            pass
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return re.sub(r"[^0-9]+", "", text)


def _norm_gender(v: str) -> str:
    g = str(v or "").strip().upper()
    if g == "M":
        return "Male"
    if g == "F":
        return "Female"
    if g in {"MALE", "FEMALE", "OTHER"}:
        return g.title()
    return g.title() if g else ""


def _safe_int(v) -> int | None:
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def _first(record: dict, *keys: str) -> str:
    for k in keys:
        val = str(record.get(k, "") or "").strip()
        if val:
            return val
    return ""


def _parse_meds(raw: str) -> list[dict]:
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


def _norm_sheet_target(t: str) -> str:
    t = str(t or "").strip().replace("\\", "/").lstrip("/")
    if not t:
        return ""
    return t if t.startswith("xl/") else "xl/" + t


@st.cache_data(show_spinner=False)
def load_ehr_index(mtime: float | None = None) -> dict:
    if not EHR_PATH.exists():
        return {}
    index: dict[str, dict] = {}
    with zipfile.ZipFile(EHR_PATH) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", XML_NS):
                shared.append("".join(n.text or "" for n in si.iterfind(".//a:t", XML_NS)))

        wb_root  = ET.fromstring(zf.read("xl/workbook.xml"))
        rel_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map  = {r.attrib["Id"]: r.attrib["Target"] for r in rel_root}

        sheets = wb_root.find("a:sheets", XML_NS)
        if sheets is None:
            return index

        for sheet in sheets.findall("a:sheet", XML_NS):
            rid    = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", "")
            target = _norm_sheet_target(rel_map.get(rid, ""))
            if not target:
                continue
            sr = ET.fromstring(zf.read(target))
            rows = []
            for row in sr.findall(".//a:sheetData/a:row", XML_NS):
                rv = {}
                for cell in row.findall("a:c", XML_NS):
                    ref = cell.attrib.get("r", "")
                    if ref:
                        rv[_col_index(ref) - 1] = _cell_value(cell, shared)
                rows.append(rv)

            if not rows:
                continue
            hrow    = rows[0]
            headers = [hrow.get(i, "") for i in range(max(hrow.keys(), default=-1) + 1)]

            for rv in rows[1:]:
                rec = {_norm_header(h): rv.get(i, "") for i, h in enumerate(headers) if h}
                pid = str(rec.get("patientid", "")).strip()
                if not pid:
                    continue
                fn   = _first(rec, "firstname", "first")
                ln   = _first(rec, "lastname", "last")
                name = _first(rec, "patientname", "name", "fullname") or " ".join(p for p in (fn, ln) if p).strip()
                dob  = _norm_date(_first(rec, "dateofbirth", "dob", "birthdate"))
                index[pid.upper()] = {
                    "patient_id":    pid,
                    "name":          name,
                    "date_of_birth": dob,
                    "age":           _safe_int(rec.get("age")),
                    "gender":        _norm_gender(rec.get("gender", "")),
                    "diabetes_type": rec.get("diabetestype", ""),
                    "medications":   _parse_meds(rec.get("medicationsanddosages", "")),
                    "sdoh_factor":   rec.get("sdohfactor", ""),
                    "clinical_notes": rec.get("clinicalnotes", ""),
                }
    return index


def extract_symptoms_from_clinical_notes(notes: str) -> list[str]:
    text = str(notes or "").strip()
    if not text:
        return []
    positive_contexts = ("reports", "report", "complains of", "complaint of", "presents with",
                         "notes", "noted", "experiences", "has", "having")
    denial_contexts   = ("denies", "denied", "without", "no ")
    symptom_patterns  = [
        r"\b(gastrointestinal distress)\b", r"\b(loose stools?)\b", r"\b(dry cough)\b",
        r"\b(muscle aching(?: or weakness)?)\b", r"\b(weakness)\b", r"\b(nausea)\b",
        r"\b(diarrhea)\b", r"\b(vomiting)\b", r"\b(abdominal pain)\b", r"\b(fatigue)\b",
        r"\b(headache)\b", r"\b(dizziness)\b", r"\b(swelling)\b",
        r"\b(shortness of breath)\b", r"\b(cough)\b",
    ]
    extracted: list[str] = []
    seen: set[str] = set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lower = sentence.lower()
        if any(d in lower for d in denial_contexts):
            continue
        if not any(c in lower for c in positive_contexts):
            continue
        for pattern in symptom_patterns:
            for m in re.finditer(pattern, lower):
                sym = m.group(1).strip()
                if sym in seen:
                    continue
                if any(sym == e or sym in e or e in sym for e in extracted):
                    continue
                seen.add(sym)
                extracted.append(sym)
    return extracted


def ehr_to_portal_record(ehr: dict, submission: dict | None = None) -> dict:
    """Merge EHR data with optional JSON submission into a portal record dict."""
    note_symptoms = extract_symptoms_from_clinical_notes(ehr.get("clinical_notes", ""))
    base = {
        "patient_id":    ehr["patient_id"],
        "patient_name":  ehr["name"],
        "date_of_birth": ehr["date_of_birth"],
        "age":           ehr["age"],
        "gender":        ehr["gender"],
        "diabetes_medications": ehr["medications"],
        "other_medications": "",
        "ehr_record": {
            "name":           ehr["name"],
            "date_of_birth":  ehr["date_of_birth"],
            "diabetes_type":  ehr["diabetes_type"],
            "sdoh_factor":    ehr["sdoh_factor"],
            "clinical_notes": ehr["clinical_notes"],
            "medications":    ehr["medications"],
        },
        "symptom_checklist":      [],
        "medication_symptoms":    "",
        "clinical_note_symptoms": note_symptoms,
        "submission_time":        "",
        "_from_ehr": True,
    }
    if submission:
        base["symptom_checklist"]   = submission.get("symptom_checklist", [])
        base["medication_symptoms"] = submission.get("medication_symptoms", "")
        # prefer EHR-extracted symptoms; fall back to saved if none
        if not note_symptoms:
            base["clinical_note_symptoms"] = submission.get("clinical_note_symptoms", [])
        base["submission_time"] = submission.get("submission_time", "")
        base["_filename"]       = submission.get("_filename", "")
        base["other_medications"] = submission.get("other_medications", "")
    return base


# ── JSON submission helpers ────────────────────────────────────────────────────

def load_submissions() -> list[dict]:
    submissions = []
    for f in sorted(APP_DIR.glob("patient_responses_*.json"), reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            data["_filename"] = f.name
            submissions.append(data)
        except Exception:
            pass
    return submissions


def save_submission(data: dict, original_filename: str):
    path = APP_DIR / original_filename
    with path.open("w", encoding="utf-8") as f:
        json.dump({k: v for k, v in data.items() if not k.startswith("_")}, f, indent=2)


def get_medications(record: dict) -> list[dict]:
    meds = record.get("diabetes_medications", [])
    if meds:
        return meds
    return record.get("ehr_record", {}).get("medications", [])


def find_by_id(submissions: list[dict], pid: str) -> dict | None:
    pid_up = pid.strip().upper()
    for s in submissions:
        if str(s.get("patient_id") or "").strip().upper() == pid_up:
            return s
    return None




# ── Styles ─────────────────────────────────────────────────────────────────────

def inject_styles():
    st.markdown(
        """
        <style>
        /* Keep Streamlit toolbar visible; just style the header to match */
        header[data-testid="stHeader"] {
            background: linear-gradient(90deg, #0b2736 0%, #0f3d46 100%) !important;
            border-bottom: 1px solid rgba(255,255,255,0.07) !important;
            box-shadow: 0 1px 8px rgba(15,23,42,0.18) !important;
        }
        /* Toolbar icons — make them light on the dark header */
        div[data-testid="stToolbar"] button,
        div[data-testid="stToolbar"] a,
        div[data-testid="stToolbarActions"] button,
        div[data-testid="stToolbarActions"] a {
            color: rgba(255,255,255,0.80) !important;
        }
        div[data-testid="stToolbar"] button:hover,
        div[data-testid="stToolbarActions"] button:hover {
            color: #ffffff !important;
            background: rgba(255,255,255,0.10) !important;
            border-radius: 6px !important;
        }

        .stApp {
            background:
                radial-gradient(circle at top left, rgba(15,118,110,0.12), transparent 28%),
                radial-gradient(circle at top right, rgba(29,78,216,0.08), transparent 24%),
                linear-gradient(180deg, #f7fbfd 0%, #eef4f8 100%);
        }
        .block-container { max-width: 900px; padding-top: 3.2rem; padding-bottom: 1.2rem; }

        /* Sidebar */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0b2736 0%, #0f3d46 100%);
            border-right: 1px solid rgba(255,255,255,0.07);
        }
        section[data-testid="stSidebar"] * { color: rgba(255,255,255,0.92) !important; }
        /* Search input — dark text on white background */
        section[data-testid="stSidebar"] .stTextInput input {
            background: #ffffff !important;
            border: 1px solid rgba(255,255,255,0.30) !important;
            color: #0f172a !important;
        }
        section[data-testid="stSidebar"] .stTextInput input::placeholder { color: #94a3b8 !important; }
        section[data-testid="stSidebar"] .stTextInput label { color: rgba(255,255,255,0.75) !important; }
        section[data-testid="stSidebar"] .stButton button {
            background: rgba(255,255,255,0.12) !important;
            border: 1px solid rgba(255,255,255,0.20) !important;
            color: #f0fdf4 !important;
        }
        section[data-testid="stSidebar"] .stButton button:hover {
            background: rgba(255,255,255,0.22) !important;
        }

        /* Banner */
        .pp-banner {
            display: flex; align-items: center; justify-content: space-between;
            background: linear-gradient(135deg, #0f3d46 0%, #134e4a 52%, #0b2736 100%);
            border-radius: 13px; padding: 0.42rem 0.85rem; margin-bottom: 0.6rem;
        }
        .pp-banner-left { display: flex; align-items: center; gap: 0.55rem; }
        .pp-banner-icon {
            font-size: 1.05rem; width: 1.8rem; height: 1.8rem;
            display: flex; align-items: center; justify-content: center;
            background: rgba(255,255,255,0.12); border-radius: 8px;
        }
        .pp-banner-title { font-size: 0.95rem; font-weight: 800; color: #f0fdf4; margin: 0; }
        .pp-banner-sub   { font-size: 0.66rem; color: rgba(187,247,208,0.78); margin: 0; }
        .pp-banner-date  {
            font-size: 0.66rem; font-weight: 700; color: rgba(240,253,244,0.82);
            background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.18);
            border-radius: 999px; padding: 0.2rem 0.55rem;
        }

        /* ── Patient info grid (left: fields, right: medications) ── */
        .pp-info-grid {
            display: grid; grid-template-columns: 1fr 1fr;
            gap: 0.4rem 2.5rem; padding: 0.9rem 0.3rem 1rem;
            border-bottom: 1.5px solid rgba(15,23,42,0.08); margin-bottom: 0.8rem;
        }
        .pp-section-label {
            font-size: 0.63rem; font-weight: 800; text-transform: uppercase;
            letter-spacing: 0.1em; color: #94a3b8; margin: 0 0 0.55rem;
        }
        .pp-field {
            display: flex; align-items: baseline; gap: 1rem; margin-bottom: 0.48rem;
        }
        .pp-field-label {
            font-size: 0.83rem; font-weight: 600; color: #64748b; min-width: 3.8rem;
        }
        .pp-field-val { font-size: 0.88rem; color: #0f172a; font-weight: 500; }
        .pp-tag {
            display: inline-block; font-size: 0.65rem; font-weight: 700;
            padding: 0.12rem 0.45rem; border-radius: 999px;
            background: rgba(15,118,110,0.08); border: 1px solid rgba(15,118,110,0.18);
            color: #0f766e; margin-left: 0.4rem;
        }

        /* Medication list */
        .pp-med-item {
            display: flex; align-items: baseline; gap: 0.5rem;
            margin-bottom: 0.38rem; font-size: 0.86rem;
        }
        .pp-med-num  { color: #0f766e; font-weight: 700; min-width: 1.2rem; }
        .pp-med-name { color: #0f172a; font-weight: 600; }
        .pp-med-dose { color: #64748b; font-size: 0.78rem; }
        .pp-med-none { font-size: 0.78rem; color: #94a3b8; font-style: italic; }

        /* Symptoms heading */
        .pp-sym-heading {
            font-size: 0.82rem; font-weight: 800; color: #0f172a;
            text-transform: uppercase; letter-spacing: 0.08em; margin: 0 0 0.45rem;
        }

        /* Symptom pills (from clinical notes / selected) */
        .pp-pills { display: flex; flex-wrap: wrap; gap: 0.2rem; margin-bottom: 0.4rem; }
        .pp-pill {
            display: inline-flex; align-items: center; padding: 0.15rem 0.4rem;
            border-radius: 999px; font-size: 0.7rem; font-weight: 600;
        }
        .pp-pill--clinical { background: rgba(15,118,110,0.10); color: #0f766e; border: 1px solid rgba(15,118,110,0.24); }
        .pp-pill--selected  { background: rgba(29,78,216,0.10);  color: #1d4ed8; border: 1px solid rgba(29,78,216,0.20); }

        /* Sublabel (clinical notes label) */
        .pp-sublabel {
            font-size: 0.61rem; font-weight: 700; text-transform: uppercase;
            letter-spacing: 0.09em; color: #94a3b8; margin: 0.2rem 0 0.22rem;
        }

        /* Inputs / buttons */
        .stTextArea textarea, .stTextInput input {
            border-radius: 8px !important;
            background: rgba(255,255,255,0.98) !important;
            border: 1px solid rgba(15,23,42,0.14) !important;
            font-size: 0.84rem !important;
        }
        .stButton button {
            border-radius: 10px !important; font-weight: 700 !important;
            font-size: 0.84rem !important;
        }
        /* Checkboxes */
        .stCheckbox { margin-bottom: -0.3rem !important; }
        .stCheckbox label { font-size: 0.82rem !important; }
        div[data-testid="stCheckbox"] p { font-size: 0.82rem !important; margin: 0 !important; }
        div[data-testid="stWidgetLabel"] p { font-size: 0.82rem !important; margin-bottom: 0.15rem !important; }

        @media (max-width: 780px) {
            .pp-info-grid { grid-template-columns: 1fr; }
            .block-container { padding-left: 0.6rem; padding-right: 0.6rem; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ── Render helpers ─────────────────────────────────────────────────────────────

def render_banner():
    today = datetime.now().strftime("%b %d, %Y")
    st.markdown(
        f"""
        <div class="pp-banner">
          <div class="pp-banner-left">
            <div class="pp-banner-icon">🩺</div>
            <div>
              <p class="pp-banner-title">Patient Portal</p>
              <p class="pp-banner-sub">T2DM &nbsp;·&nbsp; Your health information</p>
            </div>
          </div>
          <span class="pp-banner-date">{today}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sublabel(text: str):
    st.markdown(f"<p class='pp-sublabel'>{html.escape(text)}</p>", unsafe_allow_html=True)


def render_patient_card(record: dict):
    """Flat two-column info block: patient fields left, medications right."""
    ehr    = record.get("ehr_record", {})
    name   = html.escape(str(record.get("patient_name") or ehr.get("name") or "Unknown Patient"))
    pid    = html.escape(str(record.get("patient_id") or "—"))
    age    = html.escape(str(record.get("age") or "—"))
    gender = html.escape(str(record.get("gender") or "—"))
    diab   = html.escape(str(ehr.get("diabetes_type") or record.get("diabetes_history") or ""))

    diab_tag = f"<span class='pp-tag'>{diab}</span>" if diab else ""

    medications = get_medications(record)
    if medications:
        med_items = []
        for i, m in enumerate(medications, 1):
            mname = html.escape((m.get("name") or "").strip())
            if not mname:
                continue
            dose = html.escape((m.get("dose") or "").strip())
            dose_html = f" <span class='pp-med-dose'>— {dose}</span>" if dose else ""
            med_items.append(
                f"<div class='pp-med-item'>"
                f"<span class='pp-med-num'>{i}.</span>"
                f"<span class='pp-med-name'>{mname}</span>"
                f"{dose_html}</div>"
            )
        meds_html = "".join(med_items)
    else:
        meds_html = "<p class='pp-med-none'>No medications recorded.</p>"

    other = html.escape((record.get("other_medications") or "").strip())
    if other:
        meds_html += f"<p class='pp-med-none' style='margin-top:0.3rem;'>Other: {other}</p>"

    st.markdown(
        f"""
        <div class="pp-info-grid">
          <div>
            <p class="pp-section-label">Patient Information</p>
            <div class="pp-field">
              <span class="pp-field-label">Name</span>
              <span class="pp-field-val">{name}</span>
            </div>
            <div class="pp-field">
              <span class="pp-field-label">Age</span>
              <span class="pp-field-val">{age} yr</span>
            </div>
            <div class="pp-field">
              <span class="pp-field-label">Gender</span>
              <span class="pp-field-val">{gender}</span>
            </div>
            <div class="pp-field">
              <span class="pp-field-label">Patient ID</span>
              <span class="pp-field-val">{pid}{diab_tag}</span>
            </div>
          </div>
          <div>
            <p class="pp-section-label">💊 Medications</p>
            {meds_html}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_symptoms_section(record: dict):
    """Flat symptom checklist in 3 columns, notes below — no bordered container."""
    # Clinical note extracted symptoms (read-only pills)
    note_symptoms = record.get("clinical_note_symptoms", [])
    if note_symptoms:
        render_sublabel("From clinical notes")
        pills = "".join(
            f"<span class='pp-pill pp-pill--clinical'>{html.escape(s)}</span>"
            for s in note_symptoms
        )
        st.markdown(f"<div class='pp-pills'>{pills}</div>", unsafe_allow_html=True)

    st.markdown("<p class='pp-sym-heading'>Symptoms</p>", unsafe_allow_html=True)

    saved = set(record.get("symptom_checklist", []))
    selected = []

    n = len(SYMPTOM_OPTIONS)
    third = (n + 2) // 3  # ceil(n/3)
    col1, col2, col3 = st.columns(3, gap="small")
    with col1:
        for s in SYMPTOM_OPTIONS[:third]:
            if st.checkbox(s, value=(s in saved), key="pp_sym_" + s):
                selected.append(s)
    with col2:
        for s in SYMPTOM_OPTIONS[third : 2 * third]:
            if st.checkbox(s, value=(s in saved), key="pp_sym_" + s):
                selected.append(s)
    with col3:
        for s in SYMPTOM_OPTIONS[2 * third :]:
            if st.checkbox(s, value=(s in saved), key="pp_sym_" + s):
                selected.append(s)

    if selected:
        pills = "".join(
            f"<span class='pp-pill pp-pill--selected'>{html.escape(s)}</span>"
            for s in selected
        )
        st.markdown(
            f"<div class='pp-pills' style='margin-top:0.35rem;'>{pills}</div>",
            unsafe_allow_html=True,
        )

    saved_notes = record.get("medication_symptoms", "")
    updated_notes = st.text_area(
        "Additional symptom notes",
        value=saved_notes,
        height=80,
        placeholder="e.g. nausea after metformin, fatigue in the afternoon...",
        key="pp_symptom_notes",
    )

    return selected, updated_notes


# ── ADE floating popup ────────────────────────────────────────────────────────

def render_ade_popup(record: dict):
    medications = get_medications(record)
    if not medications:
        return

    blocks = []
    for m in medications:
        med_name = (m.get("name") or "").strip()
        if not med_name:
            continue
        top_ades = get_top_ades(med_name, limit=5)
        if top_ades:
            effects_html = "".join(
                f"<div class='ade-effect'>&middot; {html.escape(e['side_effect'])}"
                + (f" <span class='ade-plain'>— {html.escape(e['plain'])}</span>" if e.get('plain') else "")
                + "</div>"
                for e in top_ades
            )
        else:
            effects_html = "<div class='ade-effect ade-effect--none'>No known ADEs in database</div>"
        blocks.append(
            f"<div class='ade-block'>"
            f"<div class='ade-med-name'>&#128138; {html.escape(med_name)}</div>"
            f"{effects_html}"
            f"</div>"
        )

    if not blocks:
        return

    panel_body_js = json.dumps("".join(blocks))

    components.html(
        f"""
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"></head>
        <body>
        <script>
        (function() {{
            var pdoc = window.parent.document;

            // Remove stale elements from previous renders
            ["ade-popup-root", "ade-popup-style"].forEach(function(id) {{
                var el = pdoc.getElementById(id);
                if (el) el.parentNode.removeChild(el);
            }});

            // ── Inject CSS into parent <head> ─────────────────────────────
            var style = pdoc.createElement("style");
            style.id = "ade-popup-style";
            style.textContent = [
                "#ade-fab {{",
                "  position:fixed !important;",
                "  bottom:2rem !important;",
                "  right:2rem !important;",
                "  left:auto !important;",
                "  width:3.2rem; height:3.2rem; border-radius:50%;",
                "  background:linear-gradient(135deg,#0f766e 0%,#0b2736 100%);",
                "  color:#fff; font-size:1.35rem;",
                "  display:flex !important; align-items:center; justify-content:center;",
                "  cursor:pointer; user-select:none;",
                "  box-shadow:0 4px 18px rgba(15,23,42,.30);",
                "  border:2px solid rgba(255,255,255,.20);",
                "  z-index:999999 !important; transition:transform .18s;",
                "}}",
                "#ade-fab:hover {{ transform:scale(1.08); }}",
                "#ade-panel {{",
                "  position:fixed !important;",
                "  bottom:5.8rem !important;",
                "  right:2rem !important;",
                "  left:auto !important;",
                "  width:300px; max-height:460px;",
                "  background:#fff; border-radius:16px;",
                "  box-shadow:0 12px 40px rgba(15,23,42,.20);",
                "  border:1px solid rgba(15,23,42,.10);",
                "  z-index:999998 !important; display:none; flex-direction:column; overflow:hidden;",
                "}}",
                "#ade-panel.ade-open {{ display:flex !important; }}",
                ".ade-panel-header {{",
                "  display:flex; align-items:center; justify-content:space-between;",
                "  background:linear-gradient(135deg,#0b1f33 0%,#0f766e 100%);",
                "  padding:.65rem .9rem; flex-shrink:0;",
                "}}",
                ".ade-panel-title {{ font-size:.84rem; font-weight:800; color:#f0fdf4; margin:0; }}",
                ".ade-panel-close {{",
                "  background:rgba(255,255,255,.15); border:none; color:#fff;",
                "  width:1.6rem; height:1.6rem; border-radius:50%;",
                "  cursor:pointer; font-size:.8rem;",
                "  display:flex; align-items:center; justify-content:center;",
                "}}",
                ".ade-panel-body {{ overflow-y:auto; padding:.75rem .9rem; flex:1; }}",
                ".ade-block {{",
                "  margin-bottom:.85rem; padding-bottom:.75rem;",
                "  border-bottom:1px solid rgba(15,23,42,.07);",
                "}}",
                ".ade-block:last-child {{ border-bottom:none; margin-bottom:0; }}",
                ".ade-med-name {{ font-size:.82rem; font-weight:800; color:#0f172a; margin-bottom:.3rem; }}",
                ".ade-effect {{ font-size:.76rem; color:#475569; padding:.1rem 0 .1rem .5rem; }}",
                ".ade-effect--none {{ color:#94a3b8; font-style:italic; }}",
                ".ade-plain {{ color:#94a3b8; font-size:.72rem; }}"
            ].join(" ");
            pdoc.head.appendChild(style);

            // ── Inject popup HTML into parent <body> ──────────────────────
            var root = pdoc.createElement("div");
            root.id = "ade-popup-root";
            root.innerHTML =
                "<div id='ade-fab' title='Medication side effects'>&#128138;</div>" +
                "<div id='ade-panel'>" +
                  "<div class='ade-panel-header'>" +
                    "<span class='ade-panel-title'>&#9888; Top Side Effects</span>" +
                    "<button class='ade-panel-close' id='ade-close'>&#x2715;</button>" +
                  "</div>" +
                  "<div class='ade-panel-body' id='ade-panel-body'></div>" +
                "</div>";
            pdoc.body.appendChild(root);

            pdoc.getElementById("ade-panel-body").innerHTML = {panel_body_js};

            pdoc.getElementById("ade-fab").addEventListener("click", function() {{
                pdoc.getElementById("ade-panel").classList.toggle("ade-open");
            }});
            pdoc.getElementById("ade-close").addEventListener("click", function() {{
                pdoc.getElementById("ade-panel").classList.remove("ade-open");
            }});
        }})();
        </script>
        </body>
        </html>
        """,
        height=0,
    )


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    inject_theme("patient")
    inject_styles()

    submissions = load_submissions()

    # ── Sidebar ────────────────────────────────────────────────────────────────
    with st.sidebar:
        def _sb_search():
            val = st.session_state.get("sb_pid_input", "").strip().upper()
            if val:
                st.session_state["portal_pid"] = val

        st.text_input(
            "Search by Patient ID",
            value=st.session_state.get("portal_pid", ""),
            placeholder="e.g. P001",
            key="sb_pid_input",
            on_change=_sb_search,
        )
        if st.button("🔍  Search", use_container_width=True, key="sb_search_btn"):
            val = st.session_state.get("sb_pid_input", "").strip().upper()
            if val:
                st.session_state["portal_pid"] = val
                st.rerun()

    # ── Banner ─────────────────────────────────────────────────────────────────
    render_banner()

    # Persist save confirmation across the rerun that follows a successful save
    if st.session_state.pop("_save_ok", False):
        st.success("Symptoms saved — visible in the Clinical Dashboard.")

    active_pid = st.session_state.get("portal_pid", "").strip().upper()

    if not active_pid:
        st.info("Enter your Patient ID in the sidebar and click **Search** to access your health record.")
        st.stop()

    # Load EHR index from Excel
    mtime = EHR_PATH.stat().st_mtime if EHR_PATH.exists() else None
    ehr_index = load_ehr_index(mtime)

    # Resolve record — EHR takes priority; merge with JSON submission if found
    ehr_data   = ehr_index.get(active_pid)
    submission = find_by_id(submissions, active_pid)

    if ehr_data:
        record = ehr_to_portal_record(ehr_data, submission)
    elif submission:
        record = submission
    else:
        st.warning(
            f"No record found for **{active_pid}**. "
            "Please check your Patient ID or contact your clinic."
        )
        st.stop()

    # ── Full-width sequential layout ───────────────────────────────────────────
    render_patient_card(record)
    render_ade_popup(record)
    selected_symptoms, symptom_notes = render_symptoms_section(record)

    # ── Save — full width ──────────────────────────────────────────────────────
    st.markdown("<div style='height:0.2rem'></div>", unsafe_allow_html=True)
    if st.button("💾  Save symptom updates", type="primary", use_container_width=True):
        record["symptom_checklist"]   = selected_symptoms
        record["medication_symptoms"] = symptom_notes
        record["submission_time"]     = datetime.now().isoformat()
        if not record.get("_filename"):
            pid_slug = str(record.get("patient_id") or active_pid).strip().replace(" ", "_")
            record["_filename"] = f"patient_responses_{pid_slug}.json"
        try:
            save_submission(record, record["_filename"])
            st.session_state["_save_ok"] = True
        except Exception as exc:
            st.error(f"Save failed: {exc}")
        st.rerun()


if __name__ == "__main__":
    main()
