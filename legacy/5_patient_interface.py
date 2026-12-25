"""
Module 5: Streamlit Patient Onboarding Interface
Legacy prototype, superseded by Patient_survey_Sept26.py.
Run from the project folder: streamlit run legacy/5_patient_interface.py
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
import html
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

import sys

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))  # legacy/healthcare_ui.py
from healthcare_ui import inject_theme  # noqa: E402


XML_NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
APP_DIR = Path(__file__).resolve().parent  # legacy/: patient_responses_*.json are saved here
ROOT = APP_DIR.parent                      # project root: EHR workbook


st.set_page_config(page_title="T2DM Patient Portal", page_icon="🩺", layout="wide")

if "patient_data" not in st.session_state:
    st.session_state.patient_data = {}
if "submitted" not in st.session_state:
    st.session_state.submitted = False
if "ehr_loaded_for_patient_id" not in st.session_state:
    st.session_state.ehr_loaded_for_patient_id = ""


# ── Data / parsing utilities ───────────────────────────────────────────────────

def column_index(reference: str) -> int:
    index = 0
    for char in reference:
        if char.isalpha():
            index = index * 26 + (ord(char.upper()) - 64)
    return index


def read_cell_value(cell, shared_strings):
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(text_node.text or "" for text_node in cell.iterfind(".//a:t", XML_NS)).strip()

    value_node = cell.find("a:v", XML_NS)
    if value_node is None or value_node.text is None:
        return ""

    raw_value = value_node.text.strip()
    if cell_type == "s":
        try:
            return shared_strings[int(raw_value)]
        except (ValueError, IndexError):
            return ""
    if cell_type == "b":
        return "TRUE" if raw_value == "1" else "FALSE"
    return raw_value


def parse_medications(raw_text):
    medications = []
    if not raw_text:
        return medications
    for line in str(raw_text).splitlines():
        entry = line.strip()
        if not entry:
            continue
        if ":" in entry:
            name, dose = entry.split(":", 1)
            medications.append({"name": name.strip(), "dose": dose.strip()})
        else:
            medications.append({"name": entry, "dose": ""})
    return medications


def normalize_gender(raw_gender):
    gender = str(raw_gender or "").strip().upper()
    if gender == "M":
        return "Male"
    if gender == "F":
        return "Female"
    if gender in {"MALE", "FEMALE", "OTHER", "PREFER NOT TO SAY"}:
        return gender.title()
    return ""


def normalize_diabetes_condition(diabetes_type):
    diabetes_type = str(diabetes_type or "").strip().lower()
    if "type 1" in diabetes_type:
        return "Type 1 Diabetes"
    if "type 2" in diabetes_type:
        return "Type 2 Diabetes"
    if "pre" in diabetes_type:
        return "Pre-diabetes"
    if "gestational" in diabetes_type:
        return "Gestational Diabetes"
    return ""


def normalize_diabetes_history(diabetes_type):
    diabetes_type = str(diabetes_type or "").strip().lower()
    if "type 1" in diabetes_type:
        return "Type 1"
    if "type 2" in diabetes_type:
        return "Type 2"
    if "pre" in diabetes_type:
        return "Pre-diabetes"
    if "gestational" in diabetes_type:
        return "Gestational"
    return "Don't Know"


def safe_int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def normalize_header(value) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def normalize_person_name(value: str) -> str:
    return re.sub(r"[^a-z]+", "", str(value or "").lower())


def normalize_date_text(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        try:
            serial_value = int(float(text))
            if 1 <= serial_value <= 60000:
                return (datetime(1899, 12, 30) + timedelta(days=serial_value)).strftime("%Y-%m-%d")
        except ValueError:
            pass
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return re.sub(r"[^0-9]+", "", text)


def first_record_value(record: dict, *keys: str) -> str:
    for key in keys:
        value = str(record.get(key, "") or "").strip()
        if value:
            return value
    return ""


def normalize_sheet_target(target: str) -> str:
    target = str(target or "").strip().replace("\\", "/")
    if not target:
        return ""
    if target.startswith("/"):
        target = target.lstrip("/")
    if target.startswith("xl/"):
        return target
    return f"xl/{target}"


def extract_symptoms_from_clinical_notes(notes: str) -> list[str]:
    text = str(notes or "").strip()
    if not text:
        return []

    positive_contexts = (
        "reports", "report", "complains of", "complaint of", "presents with",
        "notes", "noted", "experiences", "has", "having",
    )
    denial_contexts = ("denies", "denied", "without", "no ")
    symptom_patterns = [
        r"\b(gastrointestinal distress)\b",
        r"\b(loose stools?)\b",
        r"\b(dry cough)\b",
        r"\b(muscle aching(?: or weakness)?)\b",
        r"\b(weakness)\b",
        r"\b(nausea)\b",
        r"\b(diarrhea)\b",
        r"\b(vomiting)\b",
        r"\b(abdominal pain)\b",
        r"\b(fatigue)\b",
        r"\b(headache)\b",
        r"\b(dizziness)\b",
        r"\b(swelling)\b",
        r"\b(shortness of breath)\b",
        r"\b(cough)\b",
    ]

    extracted: list[str] = []
    seen: set[str] = set()

    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lower_sentence = sentence.lower()
        if any(denial in lower_sentence for denial in denial_contexts):
            continue
        if not any(context in lower_sentence for context in positive_contexts):
            continue
        for pattern in symptom_patterns:
            for match in re.finditer(pattern, lower_sentence):
                symptom = match.group(1).strip()
                if symptom in seen:
                    continue
                if any(symptom == existing or symptom in existing or existing in symptom for existing in extracted):
                    continue
                seen.add(symptom)
                extracted.append(symptom)

    return extracted


def reset_ehr_prefill_state():
    keys_to_clear = [
        "patient_name_input", "dob_input", "form_date_input", "age_input",
        "gender_input", "diabetes_history_input", "blood_sugar_check_input",
        "blood_sugar_low_input", "blood_sugar_high_input", "blood_sugar_frequency_input",
        "low_blood_glucose_frequency_input", "low_blood_glucose_treatment_input",
        "high_blood_glucose_frequency_input", "conditions_input", "med_count_input",
    ]
    for index in range(10):
        keys_to_clear.extend([f"med_name_{index}", f"med_dose_{index}"])
    for key in keys_to_clear:
        st.session_state.pop(key, None)
    st.session_state.ehr_loaded_for_patient_id = ""


@st.cache_data(show_spinner=False)
def load_patient_ehr_index(workbook_mtime: float | None = None):
    workbook_path = ROOT / "EHR_Diabetic_Patients_MultiMed.xlsx"
    if not workbook_path.exists():
        return {}

    with zipfile.ZipFile(workbook_path) as archive:
        shared_strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for shared_string in shared_root.findall("a:si", XML_NS):
                shared_strings.append("".join(node.text or "" for node in shared_string.iterfind(".//a:t", XML_NS)))

        workbook_root = ET.fromstring(archive.read("xl/workbook.xml"))
        relationship_root = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relationship_map = {r.attrib["Id"]: r.attrib["Target"] for r in relationship_root}

        patient_index = {}
        sheets = workbook_root.find("a:sheets", XML_NS)
        if sheets is None:
            return patient_index

        for sheet in sheets.findall("a:sheet", XML_NS):
            sheet_name = sheet.attrib.get("name", "")
            relationship_id = sheet.attrib.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", ""
            )
            sheet_target = normalize_sheet_target(relationship_map.get(relationship_id, ""))
            if not sheet_target:
                continue

            sheet_root = ET.fromstring(archive.read(sheet_target))
            rows = []
            for row in sheet_root.findall(".//a:sheetData/a:row", XML_NS):
                row_values = {}
                for cell in row.findall("a:c", XML_NS):
                    reference = cell.attrib.get("r", "")
                    if not reference:
                        continue
                    row_values[column_index(reference) - 1] = read_cell_value(cell, shared_strings)
                rows.append(row_values)

            if not rows:
                continue

            header_row = rows[0]
            headers = [header_row.get(i, "") for i in range(max(header_row.keys(), default=-1) + 1)]

            for row_values in rows[1:]:
                record = {}
                for i, header in enumerate(headers):
                    if header:
                        record[normalize_header(header)] = row_values.get(i, "")

                patient_id = str(record.get("patientid", "")).strip()
                if not patient_id:
                    continue

                first_name = first_record_value(record, "firstname", "first")
                last_name = first_record_value(record, "lastname", "last")
                full_name = first_record_value(record, "patientname", "name", "fullname")
                if not full_name:
                    full_name = " ".join(p for p in (first_name, last_name) if p).strip()
                dob = first_record_value(record, "dateofbirth", "dob", "birthdate")
                normalized_dob = normalize_date_text(dob) or dob

                patient_index[patient_id.upper()] = {
                    "patient_id": patient_id,
                    "name": full_name,
                    "date_of_birth": normalized_dob,
                    "age": safe_int(record.get("age")),
                    "gender": normalize_gender(record.get("gender")),
                    "diabetes_type": record.get("diabetestype", ""),
                    "medications_raw": record.get("medicationsanddosages", ""),
                    "medications": parse_medications(record.get("medicationsanddosages", "")),
                    "sdoh_factor": record.get("sdohfactor", ""),
                    "clinical_notes": record.get("clinicalnotes", ""),
                    "source_sheet": sheet_name,
                }

        return patient_index


def names_match(input_name: str, record_name: str) -> bool:
    normalized_input = normalize_person_name(input_name)
    normalized_record = normalize_person_name(record_name)
    if not normalized_input or not normalized_record:
        return False
    return (
        normalized_input == normalized_record
        or normalized_input in normalized_record
        or normalized_record in normalized_input
    )


def find_ehr_record(ehr_index: dict, patient_id: str = "", patient_name: str = "", date_of_birth: str = ""):
    normalized_id = str(patient_id or "").strip().upper()
    normalized_name = normalize_person_name(patient_name)
    normalized_dob = normalize_date_text(date_of_birth)

    if normalized_id:
        record = ehr_index.get(normalized_id)
        if record:
            record_name = normalize_person_name(record.get("name", ""))
            record_dob = normalize_date_text(record.get("date_of_birth", ""))
            if normalized_name and record_name and normalized_name != record_name:
                pass
            elif normalized_dob and record_dob and normalized_dob != record_dob:
                pass
            else:
                return record

    records = list(ehr_index.values())

    if normalized_name and normalized_dob:
        for record in records:
            if names_match(patient_name, record.get("name", "")) and normalize_date_text(record.get("date_of_birth", "")) == normalized_dob:
                return record

    if normalized_dob:
        for record in records:
            if normalize_date_text(record.get("date_of_birth", "")) == normalized_dob:
                return record

    if normalized_name:
        for record in records:
            if names_match(patient_name, record.get("name", "")):
                return record

    return None


def apply_ehr_defaults(ehr_record, update_demographic_widgets=True):
    st.session_state.patient_data["ehr_record"] = ehr_record
    st.session_state.patient_data["patient_id"] = ehr_record["patient_id"]
    st.session_state.patient_data["patient_name"] = ehr_record.get("name", "")
    st.session_state.patient_data["date_of_birth"] = ehr_record.get("date_of_birth", "")
    st.session_state.patient_data["age"] = ehr_record.get("age")
    st.session_state.patient_data["gender"] = ehr_record.get("gender")
    st.session_state.patient_data["diabetes_type"] = ehr_record.get("diabetes_type")
    st.session_state.patient_data["sdoh_factor"] = ehr_record.get("sdoh_factor")
    st.session_state.patient_data["clinical_notes"] = ehr_record.get("clinical_notes")

    if ehr_record.get("age") is not None:
        st.session_state["age_input"] = ehr_record["age"]
    if update_demographic_widgets and ehr_record.get("gender"):
        st.session_state["gender_input"] = ehr_record["gender"]
    if update_demographic_widgets and ehr_record.get("name"):
        st.session_state["patient_name_input"] = ehr_record["name"]
    if update_demographic_widgets and ehr_record.get("date_of_birth"):
        st.session_state["dob_input"] = ehr_record["date_of_birth"]
    if ehr_record.get("diabetes_type"):
        st.session_state["diabetes_history_input"] = normalize_diabetes_history(ehr_record.get("diabetes_type"))

    condition = normalize_diabetes_condition(ehr_record.get("diabetes_type"))
    if condition:
        st.session_state["conditions_input"] = [condition]

    medications = ehr_record.get("medications", [])
    st.session_state["med_count_input"] = len(medications)
    for index, medication in enumerate(medications):
        st.session_state[f"med_name_{index}"] = medication.get("name", "")
        st.session_state[f"med_dose_{index}"] = medication.get("dose", "")

    st.session_state.ehr_loaded_for_patient_id = ehr_record["patient_id"].upper()


def save_patient_response(data):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"patient_responses_{timestamp}.json"
    file_path = APP_DIR / filename
    with file_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return filename


def sync_patient_state(patient_id: str, ehr_record, diabetes_meds: list[dict[str, str]]):
    effective_patient_id = ehr_record.get("patient_id", patient_id) if ehr_record else patient_id
    conditions = list(st.session_state.get("conditions_input", []))
    diabetes_history = st.session_state.get("diabetes_history_input") or "Don't Know"
    diabetes_condition = normalize_diabetes_condition(diabetes_history)
    if diabetes_condition and diabetes_condition not in conditions:
        conditions.insert(0, diabetes_condition)

    st.session_state.patient_data.update({
        "patient_id": effective_patient_id,
        "ehr_record": ehr_record,
        "patient_name": st.session_state.get("patient_name_input", ""),
        "date_of_birth": st.session_state.get("dob_input", ""),
        "form_date": st.session_state.get("form_date_input", ""),
        "age": st.session_state.get("age_input"),
        "gender": st.session_state.get("gender_input") or "",
        "conditions": conditions,
        "diabetes_history": diabetes_history,
        "diabetes_medications": diabetes_meds,
        "other_medications": st.session_state.get("other_medications_input", ""),
        "medication_symptoms": st.session_state.get("medication_symptoms_input", ""),
        "blood_sugar_monitoring": {
            "checks_blood_sugar": st.session_state.get("blood_sugar_check_input") or "Not answered",
            "low": st.session_state.get("blood_sugar_low_input", ""),
            "high": st.session_state.get("blood_sugar_high_input", ""),
            "frequency": st.session_state.get("blood_sugar_frequency_input") or "Not answered",
        },
        "acute_complications": {
            "low_blood_glucose_less_than_70": st.session_state.get("low_blood_glucose_frequency_input") or "Not answered",
            "low_blood_glucose_treatment": st.session_state.get("low_blood_glucose_treatment_input", ""),
            "high_blood_glucose_more_than_180": st.session_state.get("high_blood_glucose_frequency_input") or "Not answered",
        },
        "symptom_checklist": st.session_state.get("symptom_checklist", []),
        "hypoglycemia_frequency": st.session_state.get("low_blood_glucose_frequency_input") or "Not answered",
        "hypoglycemia_symptoms": [],
        "severe_hypoglycemia": False,
        "medication_adherence": "Not asked",
        "meal_regularity": "Not asked",
        "red_flags": [],
        "metformin_timing": st.session_state.get("metformin_timing_input", ""),
        "additional_notes": st.session_state.get("additional_notes_input", ""),
        "sdoh_factor": ehr_record.get("sdoh_factor") if ehr_record else "",
        "clinical_notes": ehr_record.get("clinical_notes") if ehr_record else "",
        "clinical_note_symptoms": (
            extract_symptoms_from_clinical_notes(ehr_record.get("clinical_notes", "")) if ehr_record else []
        ),
        "diabetes_type": (
            ehr_record.get("diabetes_type") if ehr_record else st.session_state.get("diabetes_history_input", "")
        ),
    })
    if st.session_state.get("blood_sugar_low_input") or st.session_state.get("blood_sugar_high_input"):
        st.session_state.patient_data["typical_blood_sugar"] = (
            f"{st.session_state.get('blood_sugar_low_input', '')}-{st.session_state.get('blood_sugar_high_input', '')} mg/dL"
        )


def completion_score(patient_state: dict) -> int:
    checks = [
        bool(patient_state.get("patient_id")) or bool(patient_state.get("patient_name")),
        bool(patient_state.get("date_of_birth")),
        patient_state.get("age") is not None,
        bool(patient_state.get("gender")),
        bool(patient_state.get("conditions")) or bool(patient_state.get("diabetes_history")),
        patient_state.get("diabetes_medications") is not None,
        bool(patient_state.get("medication_symptoms")),
        bool(patient_state.get("symptom_checklist")),
        bool(patient_state.get("additional_notes")) or bool(patient_state.get("other_medications")),
    ]
    return round(sum(checks) / len(checks) * 100)


# ── UI rendering ───────────────────────────────────────────────────────────────

def inject_portal_styles():
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"], div[data-testid="stToolbar"], #MainMenu { display: none !important; }
        section[data-testid="stSidebar"] { display: none !important; }

        .stApp {
            background:
                radial-gradient(circle at top left, rgba(15, 118, 110, 0.12), transparent 28%),
                radial-gradient(circle at top right, rgba(29, 78, 216, 0.10), transparent 24%),
                linear-gradient(180deg, #f7fbfd 0%, #eef4f8 100%);
        }
        .block-container {
            max-width: 1280px;
            padding-top: 0.4rem;
            padding-bottom: 1.5rem;
        }

        /* ── Banner ── */
        .px-banner {
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: linear-gradient(135deg, #0f3d46 0%, #134e4a 52%, #0b2736 100%);
            border-radius: 16px;
            padding: 0.65rem 1.1rem;
            margin-bottom: 1rem;
        }
        .px-banner-left { display: flex; align-items: center; gap: 0.75rem; }
        .px-banner-icon {
            font-size: 1.5rem;
            width: 2.4rem; height: 2.4rem;
            display: flex; align-items: center; justify-content: center;
            background: rgba(255,255,255,0.12);
            border-radius: 10px;
        }
        .px-banner-title { font-size: 1.15rem; font-weight: 800; color: #f0fdf4; margin: 0; line-height: 1.15; }
        .px-banner-sub { font-size: 0.72rem; color: rgba(191,255,231,0.78); margin: 0; letter-spacing: 0.04em; }
        .px-banner-date {
            font-size: 0.72rem; font-weight: 700;
            color: rgba(240,253,244,0.82);
            background: rgba(255,255,255,0.12);
            border: 1px solid rgba(255,255,255,0.18);
            border-radius: 999px;
            padding: 0.28rem 0.7rem;
        }

        /* ── Panel headers ── */
        .px-panel-head {
            display: flex;
            align-items: center;
            gap: 0.45rem;
            margin-bottom: 0.85rem;
            padding-bottom: 0.6rem;
            border-bottom: 1px solid rgba(15, 23, 42, 0.08);
        }
        .px-panel-icon {
            font-size: 1rem;
            width: 1.8rem; height: 1.8rem;
            display: flex; align-items: center; justify-content: center;
            border-radius: 8px;
        }
        .px-panel-icon--blue { background: rgba(29,78,216,0.10); }
        .px-panel-icon--teal { background: rgba(15,118,110,0.10); }
        .px-panel-icon--amber { background: rgba(180,83,9,0.10); }
        .px-panel-title { font-size: 0.92rem; font-weight: 800; color: #0f172a; margin: 0; }
        .px-panel-count {
            margin-left: auto;
            font-size: 0.68rem; font-weight: 700;
            color: #64748b;
            background: rgba(15,23,42,0.06);
            border-radius: 999px;
            padding: 0.18rem 0.5rem;
        }

        /* ── EHR linked badge ── */
        .px-ehr-badge {
            display: inline-flex; align-items: center; gap: 0.3rem;
            font-size: 0.72rem; font-weight: 700;
            color: #0f766e;
            background: rgba(15,118,110,0.09);
            border: 1px solid rgba(15,118,110,0.22);
            border-radius: 999px;
            padding: 0.2rem 0.6rem;
            margin-bottom: 0.7rem;
        }

        /* ── Medication list ── */
        .px-med-list { margin-top: 0.5rem; }
        .px-med-row {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            padding: 0.5rem 0.6rem;
            border-radius: 10px;
            margin-bottom: 0.3rem;
            background: rgba(15,23,42,0.025);
            border: 1px solid rgba(15,23,42,0.06);
        }
        .px-med-name { font-size: 0.88rem; font-weight: 700; color: #0f172a; }
        .px-med-dose {
            font-size: 0.76rem; font-weight: 500;
            color: #ffffff;
            background: rgba(15,118,110,0.75);
            border-radius: 999px;
            padding: 0.15rem 0.5rem;
        }
        .px-med-empty {
            font-size: 0.82rem; color: #94a3b8; font-style: italic;
            text-align: center; padding: 0.6rem 0;
        }

        /* ── Symptom pills ── */
        .px-pills { display: flex; flex-wrap: wrap; gap: 0.3rem; margin-bottom: 0.5rem; }
        .px-pill {
            display: inline-flex; align-items: center;
            padding: 0.22rem 0.5rem;
            border-radius: 999px;
            font-size: 0.76rem; font-weight: 600;
        }
        .px-pill--clinical {
            background: rgba(15,118,110,0.10); color: #0f766e;
            border: 1px solid rgba(15,118,110,0.24);
        }
        .px-pill--selected {
            background: rgba(29,78,216,0.10); color: #1d4ed8;
            border: 1px solid rgba(29,78,216,0.2);
        }
        .px-sublabel {
            font-size: 0.66rem; font-weight: 700;
            text-transform: uppercase; letter-spacing: 0.09em;
            color: #94a3b8; margin: 0.6rem 0 0.3rem 0;
        }

        /* ── Blood glucose expander ── */
        div[data-testid="stExpander"] {
            border: 1px solid rgba(15, 23, 42, 0.09) !important;
            border-radius: 14px !important;
            background: rgba(255,255,255,0.82) !important;
        }

        /* ── Form tweaks ── */
        .stTextInput label, .stNumberInput label, .stTextArea label,
        .stSelectbox label, .stMultiSelect label, .stRadio label, .stCheckbox label {
            font-size: 0.74rem !important;
            font-weight: 700 !important;
            color: #475569 !important;
        }
        .stTextInput input, .stNumberInput input, .stTextArea textarea {
            background: rgba(255,255,255,0.96) !important;
            border: 1px solid rgba(15,23,42,0.12) !important;
            border-radius: 10px !important;
        }
        .stButton button {
            border-radius: 12px !important;
            font-weight: 800 !important;
            min-height: 2.5rem;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 16px !important;
            background: rgba(255,255,255,0.88) !important;
            box-shadow: 0 8px 24px rgba(15,23,42,0.06) !important;
        }

        @media (max-width: 900px) {
            .block-container { padding-left: 0.75rem; padding-right: 0.75rem; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_banner():
    today = datetime.now().strftime("%b %d, %Y")
    st.markdown(
        f"""
        <div class="px-banner">
          <div class="px-banner-left">
            <div class="px-banner-icon">🩺</div>
            <div>
              <p class="px-banner-title">T2DM Patient Portal</p>
              <p class="px-banner-sub">Type 2 Diabetes · Clinical Intake</p>
            </div>
          </div>
          <span class="px-banner-date">{today}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_panel_header(icon: str, title: str, icon_class: str = "px-panel-icon--teal", count: str = ""):
    count_html = f"<span class='px-panel-count'>{html.escape(count)}</span>" if count else ""
    st.markdown(
        f"""
        <div class="px-panel-head">
          <div class="px-panel-icon {icon_class}">{icon}</div>
          <span class="px-panel-title">{html.escape(title)}</span>
          {count_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_patient_details_panel(ehr_record):
    with st.container(border=True):
        render_panel_header("👤", "Patient Details", "px-panel-icon--blue")

        if ehr_record:
            st.markdown(
                f"<div class='px-ehr-badge'>✓ EHR linked — {html.escape(ehr_record.get('patient_id', ''))}</div>",
                unsafe_allow_html=True,
            )

        st.text_input("Full name", key="patient_name_input", placeholder="First and last name")

        col_dob, col_age = st.columns([1.3, 0.7], gap="small")
        with col_dob:
            st.text_input("Date of birth", key="dob_input", placeholder="MM/DD/YYYY")
        with col_age:
            st.number_input("Age", min_value=18, max_value=120, step=1, key="age_input")

        st.radio(
            "Gender",
            ["Female", "Male", "Other", "Prefer not to say"],
            horizontal=True,
            key="gender_input",
            index=None,
        )
        st.radio(
            "Diabetes type",
            ["Type 1", "Type 2", "Pre-diabetes", "Gestational", "Don't Know"],
            horizontal=True,
            key="diabetes_history_input",
            index=None,
        )
        st.multiselect(
            "Current diagnoses",
            [
                "Type 2 Diabetes", "Type 1 Diabetes", "Pre-diabetes", "Gestational Diabetes",
                "High Blood Pressure", "High Cholesterol", "Heart Disease", "Kidney Disease",
                "Liver Disease", "Thyroid Disorder", "Depression", "Anxiety", "None of the above",
            ],
            key="conditions_input",
        )

        if ehr_record and ehr_record.get("clinical_notes"):
            with st.expander("Clinical notes", expanded=False):
                st.write(ehr_record["clinical_notes"])


def render_medications_panel():
    with st.container(border=True):
        med_count = int(st.session_state.get("med_count_input", 0))
        render_panel_header("💊", "Medications", "px-panel-icon--teal",
                            count=f"{med_count} med{'s' if med_count != 1 else ''}" if med_count else "")

        med_count = int(
            st.number_input(
                "Number of diabetes medications",
                min_value=0, max_value=10, step=1,
                key="med_count_input",
            )
        )

        diabetes_meds = []
        for i in range(med_count):
            col_name, col_dose = st.columns([1.3, 0.7], gap="small")
            with col_name:
                med_name = st.text_input(
                    f"Medication {i + 1}", key=f"med_name_{i}", placeholder="Drug name"
                )
            with col_dose:
                med_dose = st.text_input(
                    f"Dose {i + 1}", key=f"med_dose_{i}", placeholder="Dose",
                    label_visibility="visible" if i == 0 else "collapsed",
                )
            if med_name:
                diabetes_meds.append({"name": med_name, "dose": med_dose})

        if diabetes_meds:
            rows_html = "".join(
                f"<div class='px-med-row'>"
                f"<span class='px-med-name'>{html.escape(m['name'])}</span>"
                f"<span class='px-med-dose'>{html.escape(m['dose']) if m['dose'] else 'No dose'}</span>"
                f"</div>"
                for m in diabetes_meds
            )
            st.markdown(
                f"<div class='px-med-list'>{rows_html}</div>",
                unsafe_allow_html=True,
            )
        elif med_count == 0:
            st.markdown(
                "<div class='px-med-empty'>No medications entered yet</div>",
                unsafe_allow_html=True,
            )

        st.session_state.patient_data["diabetes_medications"] = diabetes_meds

        st.text_area(
            "Other medications",
            height=68,
            placeholder="Non-diabetes medications (e.g. blood pressure, cholesterol)...",
            key="other_medications_input",
        )


def render_symptoms_panel(ehr_record):
    with st.container(border=True):
        checklist_count = len(st.session_state.get("symptom_checklist", []))
        render_panel_header("🩻", "Symptoms", "px-panel-icon--amber",
                            count=f"{checklist_count} selected" if checklist_count else "")

        extracted_symptoms = extract_symptoms_from_clinical_notes(
            ehr_record.get("clinical_notes", "")
        ) if ehr_record else []
        st.session_state.patient_data["clinical_note_symptoms"] = extracted_symptoms

        if extracted_symptoms:
            pills_html = "".join(
                f"<span class='px-pill px-pill--clinical'>{html.escape(s)}</span>"
                for s in extracted_symptoms
            )
            st.markdown("<p class='px-sublabel'>From clinical notes</p>", unsafe_allow_html=True)
            st.markdown(f"<div class='px-pills'>{pills_html}</div>", unsafe_allow_html=True)

        st.markdown("<p class='px-sublabel'>Symptom checklist</p>", unsafe_allow_html=True)

        symptom_all = [
            "Nausea or vomiting", "Diarrhea", "Stomach pain or bloating", "Loss of appetite",
            "Shakiness or tremors", "Sweating", "Dizziness or lightheadedness", "Confusion",
            "Blurred vision", "Headache", "Rapid heartbeat", "Fatigue or weakness",
            "Shortness of breath", "Swelling in feet or ankles", "Skin rash", "Frequent urination",
        ]

        half = len(symptom_all) // 2
        sym_left, sym_right = st.columns(2, gap="small")
        selected = []

        with sym_left:
            for s in symptom_all[:half]:
                if st.checkbox(s, key=f"sym_{s}"):
                    selected.append(s)
        with sym_right:
            for s in symptom_all[half:]:
                if st.checkbox(s, key=f"sym_{s}"):
                    selected.append(s)

        st.session_state["symptom_checklist"] = selected
        st.session_state.patient_data["symptom_checklist"] = selected

        if selected:
            pills_html = "".join(
                f"<span class='px-pill px-pill--selected'>{html.escape(s)}</span>"
                for s in selected
            )
            st.markdown(f"<div class='px-pills' style='margin-top:0.4rem;'>{pills_html}</div>", unsafe_allow_html=True)

        st.text_area(
            "Additional symptom notes",
            height=68,
            placeholder="e.g. nausea after metformin, fatigue in the afternoon...",
            key="medication_symptoms_input",
        )


def render_blood_glucose_section():
    with st.expander("Blood Glucose Monitoring", expanded=False):
        col_check, col_low, col_high = st.columns(3, gap="medium")

        with col_check:
            st.radio(
                "Do you check your blood sugar?",
                ["Yes", "No"],
                horizontal=True,
                key="blood_sugar_check_input",
                index=None,
            )
            r_low, r_high = st.columns(2, gap="small")
            with r_low:
                st.text_input("Range low", key="blood_sugar_low_input", placeholder="mg/dL")
            with r_high:
                st.text_input("Range high", key="blood_sugar_high_input", placeholder="mg/dL")
            st.radio(
                "Checking frequency",
                ["Once a day", "2+/day", "1+/week", "Occasionally"],
                horizontal=True,
                key="blood_sugar_frequency_input",
                index=None,
            )

        with col_low:
            st.radio(
                "Low blood sugar (<70) — past month",
                ["Never", "Once", "2+ times/week"],
                horizontal=True,
                key="low_blood_glucose_frequency_input",
                index=None,
            )
            st.text_input(
                "How do you treat it?",
                key="low_blood_glucose_treatment_input",
                placeholder="juice, glucose tablets, snack...",
            )

        with col_high:
            st.radio(
                "High blood sugar (>180) — past month",
                ["Never", "Once", "2+ times/week"],
                horizontal=True,
                key="high_blood_glucose_frequency_input",
                index=None,
            )


def render_submit_section():
    st.markdown("---")
    notes_col, submit_col = st.columns([2.2, 0.8], gap="large")

    with notes_col:
        st.text_area(
            "Anything else you want us to know?",
            height=80,
            key="additional_notes_input",
            placeholder="Additional notes, concerns, or context for the clinical team...",
        )

    with submit_col:
        score = completion_score(st.session_state.patient_data)
        st.progress(score / 100, text=f"Completion {score}%")

        if st.button("Submit Intake", type="primary", use_container_width=True):
            st.session_state.patient_data["submission_time"] = datetime.now().isoformat()
            st.session_state.submitted = True
            st.session_state.patient_data["patient_id"] = (
                st.session_state.patient_data.get("patient_id")
                or st.session_state.get("patient_id_input", "")
            )
            filename = save_patient_response(st.session_state.patient_data)
            st.success(f"Saved — {filename}")

        if st.session_state.submitted:
            with st.expander("Review submission", expanded=False):
                st.json(st.session_state.patient_data)


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    inject_theme("patient")
    inject_portal_styles()
    render_banner()

    workbook_path = ROOT / "EHR_Diabetic_Patients_MultiMed.xlsx"
    ehr_index = load_patient_ehr_index(workbook_path.stat().st_mtime if workbook_path.exists() else None)
    if "form_date_input" not in st.session_state:
        st.session_state["form_date_input"] = datetime.now().strftime("%m/%d/%Y")

    # ── Patient ID lookup row ──────────────────────────────────────────────────
    id_col, status_col = st.columns([0.55, 0.45], gap="medium")
    with id_col:
        patient_id = st.text_input(
            "Patient ID",
            key="patient_id_input",
            placeholder="Enter ID (e.g. P001) to auto-load EHR chart",
        ).strip()
    with status_col:
        st.markdown("<div style='height:1.82rem'></div>", unsafe_allow_html=True)

        ehr_record = find_ehr_record(
            ehr_index,
            patient_id=patient_id,
            patient_name=st.session_state.get("patient_name_input", ""),
            date_of_birth=st.session_state.get("dob_input", ""),
        )
        if ehr_record:
            matched_id = ehr_record.get("patient_id", "").upper()
            if st.session_state.ehr_loaded_for_patient_id != matched_id:
                apply_ehr_defaults(ehr_record)
            st.success(f"EHR chart linked — {ehr_record.get('patient_id', patient_id)}")
        elif patient_id:
            if st.session_state.ehr_loaded_for_patient_id and st.session_state.ehr_loaded_for_patient_id != patient_id.upper():
                reset_ehr_prefill_state()
            st.warning("No matching chart found. Enter details manually.")
        else:
            if st.session_state.ehr_loaded_for_patient_id:
                reset_ehr_prefill_state()
            st.caption("Enter a Patient ID to load their EHR chart.")

    # Name/DOB fallback lookup
    patient_name = st.session_state.get("patient_name_input", "").strip()
    date_of_birth = st.session_state.get("dob_input", "").strip()
    if not ehr_record and not patient_id and (patient_name or date_of_birth):
        ehr_record = find_ehr_record(ehr_index, patient_name=patient_name, date_of_birth=date_of_birth)
        if ehr_record:
            apply_ehr_defaults(ehr_record, update_demographic_widgets=False)

    if ehr_record:
        st.session_state.patient_data["ehr_record"] = ehr_record

    # ── 3-panel layout ─────────────────────────────────────────────────────────
    col1, col2, col3 = st.columns(3, gap="medium")

    with col1:
        render_patient_details_panel(ehr_record)

    with col2:
        render_medications_panel()

    with col3:
        render_symptoms_panel(ehr_record)

    # ── Blood glucose + submit ─────────────────────────────────────────────────
    render_blood_glucose_section()

    sync_patient_state(
        patient_id=patient_id,
        ehr_record=ehr_record or {},
        diabetes_meds=st.session_state.patient_data.get("diabetes_medications", []),
    )

    render_submit_section()


if __name__ == "__main__":
    main()
