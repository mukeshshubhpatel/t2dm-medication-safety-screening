"""
Module 6: Clinician Dashboard with RAG Analysis
Legacy prototype, superseded by Clinical_portal_Sept26.py.
Run from the project folder: streamlit run legacy/6_Clinical_dashboard.py
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
import os
import sys
import re
from collections import defaultdict

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# healthcare_ui.py sits next to this file; shared modules (ade_utils, clinical_logic,
# rag_engine) live in the project root.
_LEGACY_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _LEGACY_DIR)
sys.path.insert(0, os.path.dirname(_LEGACY_DIR))

import healthcare_ui as ui  # noqa: E402

T2DMRAGEngine = None
_import_error = None
try:
    from rag_engine import T2DMRAGEngine  # type: ignore
except Exception as e1:
    _import_error = e1
    try:
        import importlib.util

        rag_path = Path(__file__).resolve().parent.parent / "4_rag_engine.py"
        if rag_path.exists():
            spec = importlib.util.spec_from_file_location("rag_engine_fallback", rag_path)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                T2DMRAGEngine = getattr(module, "T2DMRAGEngine", None)
    except Exception as e2:
        _import_error = e2


st.set_page_config(
    page_title="Clinician Dashboard - T2DM RAG Analysis",
    page_icon="🧑‍⚕️",
    layout="wide",
)


def get_effective_medications(patient_data):
    medications = patient_data.get("diabetes_medications", [])
    if medications:
        return medications

    ehr_record = patient_data.get("ehr_record", {})
    return ehr_record.get("medications", [])


# Single source of truth for drug-class ADE rules (was a diverging 8-rule copy).
from ade_utils import (  # noqa: E402
    ADE_CRITICAL_TERMS,
    ADE_DISPLAY_LIMIT,
    ADE_HIGH_TERMS,
    ADE_MODERATE_TERMS,
    ADE_SEVERITY_RANK,
    ADVERSE_EFFECT_RULES,
    SIDER_ALL_SE_COLUMNS,
    SIDER_FILE_PATTERNS,
    SIDER_FREQ_COLUMNS,
    SIDER_SOURCE_ROOTS,
)

# RxNav endpoints and interaction ranking used by this dashboard (lost in an earlier refactor).
RXNORM_BASE = "https://rxnav.nlm.nih.gov/REST"
RXCLASS_BASE = "https://rxnav.nlm.nih.gov/REST/rxclass"
RXNAV_INTERACTION_BASE = "https://rxnav.nlm.nih.gov/REST/interaction"
API_TIMEOUT = 12
INTERACTION_SEVERITY_RANK = {"Monitor": 1, "Moderate": 2, "Major": 3}


from clinical_logic import INTERACTION_RULES  # noqa: E402  (single source of truth)


def extract_symptoms_from_clinical_notes(notes: str) -> list[str]:
    text = str(notes or "").strip()
    if not text:
        return []

    positive_contexts = (
        "reports",
        "report",
        "complains of",
        "complaint of",
        "presents with",
        "notes",
        "noted",
        "experiences",
        "has",
        "having",
    )
    denial_contexts = ("denies", "denied", "without", " no ")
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


def normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def normalize_compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower()).strip()


def _safe_get_json(url: str, params: dict | None = None) -> dict | None:
    try:
        response = requests.get(url, params=params, timeout=API_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except Exception:
        return None


def _find_column(columns: list[str], hints: tuple[str, ...]) -> str | None:
    for column in columns:
        normalized = normalize_compact(column)
        if any(hint in normalized for hint in hints):
            return column
    return None


def _split_multi_value(value: str) -> list[str]:
    parts = re.split(r"[|;/]", str(value or ""))
    return [part.strip() for part in parts if part.strip()]


_ADE_PLAIN_ENGLISH: dict[str, str] = {
    # cardiovascular
    "anaphylactic shock": "Severe life-threatening allergic reaction",
    "anaphylaxis": "Severe allergic reaction",
    "syncope": "Fainting / passing out",
    "tachycardia": "Heart beating too fast",
    "bradycardia": "Heart beating too slow",
    "palpitations": "Noticeable pounding heartbeat",
    "cardiac arrest": "Heart stops beating",
    "myocardial infarction": "Heart attack",
    "heart failure": "Heart not pumping well",
    "atrial fibrillation": "Irregular heartbeat",
    "hypertension": "High blood pressure",
    "hypotension": "Low blood pressure",
    "peripheral oedema": "Swelling in legs or feet",
    "peripheral edema": "Swelling in legs or feet",
    "oedema": "Fluid-caused swelling",
    "edema": "Fluid-caused swelling",
    "chest pain": "Pain or tightness in chest",
    "deep vein thrombosis": "Blood clot in a vein",
    "pulmonary embolism": "Blood clot in the lungs",
    # respiratory
    "dyspnoea": "Shortness of breath",
    "dyspnea": "Shortness of breath",
    "cough": "Persistent cough",
    "nasopharyngitis": "Common cold",
    "upper respiratory tract infection": "Cold or flu symptoms",
    "rhinitis": "Runny or stuffy nose",
    "bronchospasm": "Tightening of airways",
    "respiratory failure": "Lungs stop working properly",
    # gastrointestinal
    "nausea": "Feeling like you might vomit",
    "vomiting": "Throwing up",
    "diarrhoea": "Loose or watery stools",
    "diarrhea": "Loose or watery stools",
    "constipation": "Difficulty passing stool",
    "abdominal pain": "Stomach or belly pain",
    "abdominal discomfort": "Stomach discomfort",
    "dyspepsia": "Indigestion / upset stomach",
    "flatulence": "Excess gas or bloating",
    "bloating": "Swollen or full stomach feeling",
    "decreased appetite": "Eating less than usual",
    "anorexia": "Loss of appetite",
    "pancreatitis": "Inflamed pancreas (severe stomach pain)",
    "gastrointestinal bleeding": "Bleeding in digestive tract",
    "peptic ulcer": "Sore inside stomach lining",
    # metabolic / endocrine
    "hypoglycaemia": "Low blood sugar",
    "hypoglycemia": "Low blood sugar",
    "hyperglycaemia": "High blood sugar",
    "hyperglycemia": "High blood sugar",
    "lactic acidosis": "Dangerous acid buildup in blood",
    "diabetic ketoacidosis": "Dangerous chemical imbalance (diabetes)",
    "ketoacidosis": "Dangerous chemical imbalance in blood",
    "euglycemic ketoacidosis": "Ketoacidosis without high blood sugar",
    "hyponatraemia": "Low sodium in blood",
    "hyponatremia": "Low sodium in blood",
    "hypokalaemia": "Low potassium in blood",
    "hypokalemia": "Low potassium in blood",
    "hyperkalaemia": "High potassium in blood",
    "hyperkalemia": "High potassium in blood",
    "weight gain": "Gaining extra body weight",
    "weight loss": "Losing body weight",
    "vitamin b12 deficiency": "Low vitamin B12 levels",
    # skin
    "pruritus": "Itching skin",
    "urticaria": "Itchy hives on skin",
    "rash": "Skin redness or bumps",
    "erythema": "Skin redness",
    "alopecia": "Hair loss",
    "angioedema": "Deep swelling under skin",
    "stevens-johnson syndrome": "Severe painful skin peeling",
    "toxic epidermal necrolysis": "Life-threatening skin shedding",
    "hyperhidrosis": "Excessive sweating",
    "injection site reaction": "Skin irritation at injection site",
    "injection site irritation": "Irritation where injected",
    # musculoskeletal
    "myalgia": "Muscle aches and pain",
    "arthralgia": "Joint pain",
    "myopathy": "Muscle weakness or damage",
    "rhabdomyolysis": "Severe muscle tissue breakdown",
    "back pain": "Lower or upper back pain",
    "muscle cramps": "Painful muscle tightening",
    # neurological
    "headache": "Pain in the head",
    "dizziness": "Feeling unsteady or off-balance",
    "vertigo": "Spinning sensation",
    "tremor": "Uncontrollable shaking",
    "neuropathy": "Nerve damage causing numbness or pain",
    "peripheral neuropathy": "Tingling or numbness in hands/feet",
    "insomnia": "Difficulty sleeping",
    "somnolence": "Excessive sleepiness",
    "fatigue": "Feeling very tired",
    "asthenia": "Weakness or lack of energy",
    "depression": "Persistent low mood",
    "anxiety": "Excessive worry or nervousness",
    "confusion": "Difficulty thinking clearly",
    "cognitive impairment": "Memory or thinking problems",
    # renal / urinary
    "urinary tract infection": "Bladder or kidney infection",
    "genital infection": "Infection in genital area",
    "genital mycotic infection": "Fungal infection in genital area",
    "polyuria": "Urinating very frequently",
    "pollakiuria": "Urinating very often",
    "renal failure": "Kidneys stopping to work properly",
    "acute kidney injury": "Sudden kidney damage",
    "haematuria": "Blood in urine",
    "hematuria": "Blood in urine",
    # blood / immune
    "thrombocytopenia": "Low platelet count (bleeding risk)",
    "neutropenia": "Low white blood cells (infection risk)",
    "anaemia": "Low red blood cells (feels tired/weak)",
    "anemia": "Low red blood cells (feels tired/weak)",
    "leukopenia": "Low white blood cells",
    "pancytopenia": "Low levels of all blood cells",
    # liver
    "hepatotoxicity": "Liver damage",
    "hepatitis": "Liver inflammation",
    "jaundice": "Yellowing of skin or eyes",
    "elevated liver enzymes": "Liver showing signs of stress",
    "cholestasis": "Reduced bile flow from liver",
    # vision / ENT
    "blurred vision": "Difficulty seeing clearly",
    "visual impairment": "Worsened eyesight",
    "tinnitus": "Ringing in the ears",
    "deafness": "Hearing loss",
}


def plain_ade(side_effect: str) -> str:
    """Return a lay-person description of a medical ADE term."""
    key = side_effect.strip().lower()
    if not key:
        return ""
    if key in _ADE_PLAIN_ENGLISH:
        return _ADE_PLAIN_ENGLISH[key]
    # partial match — longest matching key wins
    best = ""
    for k, v in _ADE_PLAIN_ENGLISH.items():
        if k in key or key in k:
            if len(k) > len(best):
                best = k
    return _ADE_PLAIN_ENGLISH[best] if best else ""


def plain_frequency(value: str) -> str:
    """Convert raw SIDER frequency to plain one-to-three word English."""
    text = str(value or "").strip().lower()
    if not text or text in {"—", "-", "n/a", "unknown"}:
        return "Unknown"
    # already plain text labels from SIDER
    if "very common" in text:
        return "Very often"
    if "very rare" in text or "very uncommon" in text:
        return "Very rarely"
    if "common" in text and "un" not in text:
        return "Often"
    if "uncommon" in text or "infrequent" in text:
        return "Occasionally"
    if "rare" in text:
        return "Rarely"
    # numeric (decimal or percent)
    fv = parse_frequency_value(value)
    if fv <= 0:
        return "Unknown"
    if fv >= 0.10:
        return "Very often"
    if fv >= 0.01:
        return "Often"
    if fv >= 0.001:
        return "Occasionally"
    return "Rarely"


def parse_frequency_value(value: str) -> float:
    text = str(value or "").strip().lower()
    if not text:
        return 0.0
    match = re.search(r"\d+(?:\.\d+)?", text)
    if not match:
        return 0.0
    number = float(match.group(0))
    if "%" in text:
        return number / 100
    return number if number <= 1 else number / 100


def infer_ade_severity(side_effect: str, frequency: str = "", preset: str = "") -> str:
    preset_normalized = str(preset or "").strip().lower()
    if preset_normalized in {"critical", "high", "moderate", "low"}:
        return preset_normalized.title()
    if preset_normalized == "important":
        return "High"

    normalized = normalize_text(side_effect)
    if any(term in normalized for term in ADE_CRITICAL_TERMS):
        return "Critical"
    if any(term in normalized for term in ADE_HIGH_TERMS):
        return "High"
    if any(term in normalized for term in ADE_MODERATE_TERMS):
        return "Moderate"
    if parse_frequency_value(frequency) >= 0.10:
        return "Moderate"
    return "Low"


def ade_sort_key(effect: dict) -> tuple[int, float, int, str]:
    severity = infer_ade_severity(
        effect.get("side_effect", ""),
        effect.get("frequency", ""),
        effect.get("severity", ""),
    )
    meddra_rank = 1 if str(effect.get("meddra_type", "")).upper() == "PT" else 0
    return (
        ADE_SEVERITY_RANK.get(severity, 0),
        parse_frequency_value(effect.get("frequency", "")),
        meddra_rank,
        str(effect.get("side_effect", "")).lower(),
    )


def summarize_medication_severity(effects: list[dict]) -> str:
    if not effects:
        return "Unknown"
    max_rank = max(
        ADE_SEVERITY_RANK.get(
            infer_ade_severity(effect.get("side_effect", ""), effect.get("frequency", ""), effect.get("severity", "")),
            0,
        )
        for effect in effects
    )
    for label, rank in ADE_SEVERITY_RANK.items():
        if rank == max_rank:
            return label
    return "Unknown"


def select_major_ades(effects: list[dict], limit: int = ADE_DISPLAY_LIMIT) -> list[dict]:
    deduped: list[dict] = []
    seen: set[str] = set()
    for effect in sorted(effects, key=ade_sort_key, reverse=True):
        side_effect = str(effect.get("side_effect", "")).strip()
        key = normalize_compact(side_effect)
        if not key or key in seen:
            continue
        enriched = dict(effect)
        enriched["severity"] = infer_ade_severity(side_effect, effect.get("frequency", ""), effect.get("severity", ""))
        deduped.append(enriched)
        seen.add(key)
        if len(deduped) >= limit:
            break
    return deduped


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_sider_index() -> dict:
    index: dict[str, list[dict]] = defaultdict(list)
    stitch_to_drugs: dict[str, set[str]] = defaultdict(set)
    pending_effect_rows: list[tuple[str, str, str, str]] = []
    files_seen: list[str] = []
    alias_map: dict[str, set[str]] = defaultdict(set)

    data_files: list[Path] = []
    for root in SIDER_SOURCE_ROOTS:
        if not root.exists():
            continue
        for pattern in SIDER_FILE_PATTERNS:
            data_files.extend(root.rglob(pattern))

    for path in sorted(
        {
            item.resolve()
            for item in data_files
            if item.is_file() and not item.name.endswith(".crdownload")
        }
    ):
        files_seen.append(path.name)
        lower_name = path.name.lower()
        try:
            if lower_name in {"drug_names.tsv", "drug_atc.tsv"}:
                df = pd.read_csv(path, sep="\t", header=None, names=["cid", "value"], dtype=str).fillna("")
            else:
                df = pd.read_csv(path, sep=None, engine="python", dtype=str).fillna("")
        except Exception:
            continue

        columns = list(df.columns)
        if lower_name == "drug_names.tsv":
            for _, row in df.iterrows():
                cid = str(row.get("cid", "")).strip()
                drug_name = str(row.get("value", "")).strip()
                if cid and drug_name:
                    alias_map[cid].add(drug_name)
            continue

        if lower_name == "drug_atc.tsv":
            for _, row in df.iterrows():
                cid = str(row.get("cid", "")).strip()
                atc = str(row.get("value", "")).strip()
                if cid and atc:
                    alias_map[cid].add(atc)
            continue

        if lower_name in {"meddra_all_se.tsv", "meddra_freq.tsv"}:
            names = SIDER_FREQ_COLUMNS if lower_name == "meddra_freq.tsv" else SIDER_ALL_SE_COLUMNS
            try:
                df = pd.read_csv(path, sep="\t", header=None, names=names, dtype=str).fillna("")
            except Exception:
                continue

            for _, row in df.iterrows():
                effect = str(row.get("side_effect", "")).strip()
                if not effect:
                    continue
                frequency = str(row.get("frequency", "")).strip()
                stitch_ids = {
                    str(row.get("stitch_flat", "")).strip(),
                    str(row.get("stitch_stereo", "")).strip(),
                }
                for stitch_id in stitch_ids:
                    if not stitch_id:
                        continue
                    for drug_name in alias_map.get(stitch_id, set()):
                        key = normalize_compact(drug_name)
                        if not key:
                            continue
                        index[key].append(
                            {
                                "drug_name": drug_name,
                                "side_effect": effect,
                                "frequency": frequency,
                                "meddra_type": str(row.get("meddra_type", "")).strip(),
                                "source_file": path.name,
                                "stitch_id": stitch_id,
                            }
                        )
            continue

        drug_col = _find_column(columns, ("drugname", "drug", "medication", "name"))
        effect_col = _find_column(columns, ("sideeffect", "adverseeffect", "adverseevent", "reaction", "meddraconceptname", "event"))
        stitch_col = _find_column(columns, ("stitch", "stitchid", "stitchflat"))
        freq_col = _find_column(columns, ("freq", "frequency"))
        cid_col = _find_column(columns, ("cid", "conceptid", "drugid"))
        atc_col = _find_column(columns, ("atc",))

        if drug_col and effect_col:
            for _, row in df.iterrows():
                drug_names = _split_multi_value(row.get(drug_col, ""))
                effect = str(row.get(effect_col, "")).strip()
                if not effect:
                    continue
                frequency = str(row.get(freq_col, "")).strip() if freq_col else ""
                for drug_name in drug_names:
                    key = normalize_compact(drug_name)
                    if not key:
                        continue
                    index[key].append(
                        {
                            "drug_name": drug_name,
                            "side_effect": effect,
                            "frequency": frequency,
                            "meddra_type": str(row.get("meddra_type", "")).strip() if "meddra_type" in row else "",
                            "source_file": path.name,
                        }
                    )
        elif drug_col and cid_col and not effect_col:
            for _, row in df.iterrows():
                cid = str(row.get(cid_col, "")).strip()
                if not cid:
                    continue
                for drug_name in _split_multi_value(row.get(drug_col, "")):
                    alias_map[cid].add(drug_name)
        elif drug_col and atc_col and not effect_col:
            for _, row in df.iterrows():
                atc = str(row.get(atc_col, "")).strip()
                if not atc:
                    continue
                for drug_name in _split_multi_value(row.get(drug_col, "")):
                    alias_map[atc].add(drug_name)
        elif stitch_col and drug_col and not effect_col:
            for _, row in df.iterrows():
                stitch_id = str(row.get(stitch_col, "")).strip()
                if not stitch_id:
                    continue
                for drug_name in _split_multi_value(row.get(drug_col, "")):
                    stitch_to_drugs[stitch_id].add(drug_name)
        elif stitch_col and effect_col:
            for _, row in df.iterrows():
                stitch_id = str(row.get(stitch_col, "")).strip()
                effect = str(row.get(effect_col, "")).strip()
                if not stitch_id or not effect:
                    continue
                frequency = str(row.get(freq_col, "")).strip() if freq_col else ""
                pending_effect_rows.append((stitch_id, effect, frequency, path.name))

    for stitch_id, effect, frequency, source_file in pending_effect_rows:
        for drug_name in stitch_to_drugs.get(stitch_id, set()):
            key = normalize_compact(drug_name)
            if not key:
                continue
            index[key].append(
                {
                    "drug_name": drug_name,
                    "side_effect": effect,
                    "frequency": frequency,
                    "source_file": source_file,
                    "stitch_id": stitch_id,
                }
            )

    deduped: dict[str, list[dict]] = {}
    for key, records in index.items():
        seen: set[tuple[str, str]] = set()
        clean_records: list[dict] = []
        for record in records:
            token = (normalize_compact(record.get("drug_name", "")), normalize_compact(record.get("side_effect", "")))
            if token in seen:
                continue
            seen.add(token)
            clean_records.append(record)
        deduped[key] = clean_records

    return {"index": deduped, "aliases": {key: sorted(value) for key, value in alias_map.items()}, "files": files_seen}


def format_submission_label(submission):
    patient_id = submission.get("patient_id") or submission.get("ehr_record", {}).get("patient_id") or "Unknown"
    name = (submission.get("patient_name") or submission.get("ehr_record", {}).get("name") or "").strip()
    timestamp = str(submission.get("submission_time", "") or "")
    med_count = len(get_effective_medications(submission))
    ts_display = ""
    if timestamp:
        try:
            dt = datetime.fromisoformat(timestamp[:19])
            ts_display = dt.strftime("%b %d, %Y  %H:%M")
        except Exception:
            ts_display = timestamp[:16]
    parts = [patient_id]
    if name:
        parts.append(name)
    if ts_display:
        parts.append(ts_display)
    parts.append(f"{med_count} med{'s' if med_count != 1 else ''}")
    return "  ·  ".join(parts)


def get_adverse_effects(medications):
    matched = []
    for med in medications:
        med_name = (med.get("name") or "").strip()
        if not med_name:
            continue
        med_lower = med_name.lower()
        for rule in ADVERSE_EFFECT_RULES:
            if any(token in med_lower for token in rule["match"]):
                matched.append(
                    {
                        "medication": med_name,
                        "class": rule["label"],
                        "common": rule["common"],
                        "important": rule["important"],
                        "dose": med.get("dose", ""),
                    }
                )
                break
    return matched


def _normalize_tokens(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def lookup_rxnorm(drug_name: str) -> dict:
    name = str(drug_name or "").strip()
    result = {"input_name": name, "rxcui": "", "canonical_name": name, "tty": "", "status": "unresolved"}
    if not name:
        return result

    payload = _safe_get_json(f"{RXNORM_BASE}/rxcui.json", params={"name": name})
    rxcuis = []
    if payload:
        rxcuis = payload.get("idGroup", {}).get("rxnormId", []) or []

    if not rxcuis:
        return result

    rxcui = str(rxcuis[0])
    result["rxcui"] = rxcui
    result["status"] = "resolved"

    properties = _safe_get_json(f"{RXNORM_BASE}/rxcui/{rxcui}/properties.json")
    if properties:
        props = properties.get("properties", {}) or {}
        result["canonical_name"] = props.get("name") or name
        result["tty"] = props.get("tty", "")

    return result


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def lookup_rxclass(rxcui: str, drug_name: str = "") -> list[dict]:
    params = {"rxcui": rxcui} if rxcui else {"drugName": drug_name}
    payload = _safe_get_json(f"{RXCLASS_BASE}/class/byRxcui.json" if rxcui else f"{RXCLASS_BASE}/class/byDrugName.json", params=params)
    classes: list[dict] = []
    if not payload:
        return classes

    items = payload.get("rxclassDrugInfoList", {}).get("rxclassDrugInfo", []) or []
    for item in items:
        class_item = item.get("rxclassMinConceptItem") or {}
        class_name = class_item.get("className") or class_item.get("classType") or ""
        class_id = class_item.get("classId") or ""
        if class_name:
            classes.append(
                {
                    "class_name": class_name,
                    "class_id": class_id,
                    "rela": item.get("rela", ""),
                    "rela_source": item.get("relaSource", ""),
                }
            )
    return classes


def match_ade_rule(drug_name: str, class_names: list[str]) -> dict | None:
    name_tokens = _normalize_tokens(drug_name)
    class_tokens = " ".join(_normalize_tokens(item) for item in class_names)
    for rule in ADVERSE_EFFECT_RULES:
        rule_matches_name = any(token in name_tokens for token in rule.get("match", ()))
        rule_matches_class = any(token in class_tokens for token in rule.get("class_match", ()))
        if rule_matches_name or rule_matches_class:
            return rule
    return None


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def get_drug_intelligence(drug_name: str) -> dict:
    rxnorm = lookup_rxnorm(drug_name)
    classes = lookup_rxclass(rxnorm.get("rxcui", ""), drug_name=drug_name)
    class_names = [entry.get("class_name", "") for entry in classes if entry.get("class_name")]
    rule = match_ade_rule(rxnorm.get("canonical_name", drug_name), class_names)
    return {
        "input_name": drug_name,
        "rxnorm": rxnorm,
        "classes": classes,
        "rule": rule,
    }


def medication_terms(medication: dict, intelligence: dict | None = None) -> str:
    terms = [medication.get("name", ""), medication.get("dose", "")]
    if intelligence:
        rxnorm = intelligence.get("rxnorm", {}) or {}
        terms.append(rxnorm.get("canonical_name", ""))
        terms.extend(entry.get("class_name", "") for entry in intelligence.get("classes", []) if entry.get("class_name"))
    return normalize_text(" ".join(str(term or "") for term in terms))


from clinical_logic import parse_rag_risk_level, _patient_has_kidney_disease as _has_kidney_disease  # noqa: E402


def pair_matches_rule(terms_a: str, terms_b: str, rule: dict) -> bool:
    a_matches_first = any(token in terms_a for token in rule.get("match_a", ())) and any(
        token in terms_b for token in rule.get("match_b", ())
    )
    b_matches_first = any(token in terms_b for token in rule.get("match_a", ())) and any(
        token in terms_a for token in rule.get("match_b", ())
    )
    return a_matches_first or b_matches_first


def build_medication_contexts(medications: list[dict]) -> list[dict]:
    contexts: list[dict] = []
    for medication in medications:
        med_name = (medication.get("name") or "").strip()
        if not med_name:
            continue
        intelligence = get_drug_intelligence(med_name)
        contexts.append(
            {
                "medication": medication,
                "name": med_name,
                "dose": (medication.get("dose") or "").strip(),
                "intelligence": intelligence,
                "rxcui": intelligence.get("rxnorm", {}).get("rxcui", ""),
                "terms": medication_terms(medication, intelligence),
            }
        )
    return contexts


@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def lookup_rxnav_interactions(rxcuis: tuple[str, ...]) -> list[dict]:
    resolved_rxcuis = [str(rxcui).strip() for rxcui in rxcuis if str(rxcui).strip()]
    if len(resolved_rxcuis) < 2:
        return []

    payload = _safe_get_json(f"{RXNAV_INTERACTION_BASE}/list.json", params={"rxcuis": "+".join(resolved_rxcuis)})
    if not payload:
        return []

    interactions: list[dict] = []
    groups = payload.get("fullInteractionTypeGroup", []) or []
    for group in groups:
        for interaction_type in group.get("fullInteractionType", []) or []:
            for pair in interaction_type.get("interactionPair", []) or []:
                concepts = []
                for concept in pair.get("interactionConcept", []) or []:
                    min_concept = concept.get("minConceptItem", {}) or {}
                    name = min_concept.get("name", "")
                    rxcui = min_concept.get("rxcui", "")
                    if name or rxcui:
                        concepts.append({"name": name, "rxcui": str(rxcui)})
                if len(concepts) < 2:
                    continue
                severity = str(pair.get("severity") or "").strip().title()
                interactions.append(
                    {
                        "source": group.get("sourceName", "RxNav"),
                        "pair": " + ".join(concept.get("name") or concept.get("rxcui", "") for concept in concepts[:2]),
                        "rxcuis": tuple(concept.get("rxcui", "") for concept in concepts[:2]),
                        "severity": severity if severity and severity.lower() != "n/a" else "Monitor",
                        "description": pair.get("description", ""),
                        "recommendation": "Review interaction details and monitor clinically.",
                    }
                )
    return interactions


def infer_interaction_severity(description: str, current: str = "") -> str:
    normalized_current = str(current or "").strip().title()
    if normalized_current in INTERACTION_SEVERITY_RANK:
        return normalized_current
    text = normalize_text(description)
    if any(term in text for term in ("contraindicated", "avoid", "life threatening", "serious", "severe")):
        return "Major"
    if any(term in text for term in ("increase", "decrease", "monitor", "caution", "hypoglycemia", "bleeding")):
        return "Moderate"
    return "Monitor"


def build_drug_interactions(medications: list[dict]) -> list[dict]:
    contexts = build_medication_contexts(medications)
    interactions: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    context_by_rxcui = {context["rxcui"]: context for context in contexts if context.get("rxcui")}
    rxnav_rows = lookup_rxnav_interactions(tuple(sorted(context_by_rxcui)))
    for row in rxnav_rows:
        rxcuis = tuple(sorted(rxcui for rxcui in row.get("rxcuis", ()) if rxcui))
        if len(rxcuis) < 2:
            continue
        left = context_by_rxcui.get(rxcuis[0], {}).get("name", rxcuis[0])
        right = context_by_rxcui.get(rxcuis[1], {}).get("name", rxcuis[1])
        key = (normalize_compact(left), normalize_compact(right), normalize_compact(row.get("description", "")))
        if key in seen:
            continue
        seen.add(key)
        interactions.append(
            {
                "pair": f"{left} + {right}",
                "severity": infer_interaction_severity(row.get("description", ""), row.get("severity", "")),
                "mechanism": row.get("description", ""),
                "recommendation": row.get("recommendation", ""),
                "source": row.get("source", "RxNav"),
            }
        )

    for i, left in enumerate(contexts):
        for right in contexts[i + 1 :]:
            for rule in INTERACTION_RULES:
                if not pair_matches_rule(left["terms"], right["terms"], rule):
                    continue
                key = (normalize_compact(left["name"]), normalize_compact(right["name"]), normalize_compact(rule["mechanism"]))
                if key in seen:
                    continue
                seen.add(key)
                interactions.append(
                    {
                        "pair": left["name"] + " + " + right["name"],
                        "severity": rule["severity"],
                        "mechanism": rule["mechanism"],
                        "recommendation": rule["recommendation"],
                        "source": "Clinical rule",
                    }
                )

    return sorted(
        interactions,
        key=lambda item: (
            INTERACTION_SEVERITY_RANK.get(item.get("severity", "Monitor"), 0),
            item.get("pair", ""),
        ),
        reverse=True,
    )


def lookup_sider_ades(drug_name: str, canonical_name: str = "", aliases: list[str] | None = None) -> list[dict]:
    sider = load_sider_index()
    index = sider.get("index", {})
    alias_map = sider.get("aliases", {})

    candidates = [drug_name, canonical_name]
    if aliases:
        candidates.extend(aliases)
        for alias in aliases:
            normalized_alias = normalize_compact(alias)
            if normalized_alias in alias_map:
                candidates.extend(alias_map.get(normalized_alias, []))

    for candidate in list(candidates):
        normalized_candidate = normalize_compact(candidate)
        if normalized_candidate in alias_map:
            candidates.extend(alias_map.get(normalized_candidate, []))

    collected: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add_records(records: list[dict]):
        for record in records:
            key = (normalize_compact(record.get("drug_name", "")), normalize_compact(record.get("side_effect", "")))
            if key in seen:
                continue
            seen.add(key)
            collected.append(record)

    for candidate in candidates:
        normalized = normalize_compact(candidate)
        if not normalized:
            continue
        if normalized in index:
            add_records(index[normalized])

    if collected:
        return collected

    # Fallback to a looser name match when the local SIDER file uses a slightly different naming convention.
    for candidate in candidates:
        normalized = normalize_compact(candidate)
        if len(normalized) < 5:
            continue
        for key, records in index.items():
            if len(key) >= 5 and (normalized in key or key in normalized):
                add_records(records)

    return collected


def build_ade_profile(medication: dict) -> dict:
    med_name = (medication.get("name") or "").strip()
    med_dose = (medication.get("dose") or "").strip()
    intelligence = get_drug_intelligence(med_name)
    rxnorm = intelligence.get("rxnorm", {})
    class_names = [entry.get("class_name", "") for entry in intelligence.get("classes", []) if entry.get("class_name")]

    sider_effects = lookup_sider_ades(
        drug_name=med_name,
        canonical_name=rxnorm.get("canonical_name", med_name),
        aliases=class_names,
    )

    source = "SIDER" if sider_effects else "Rule fallback" if intelligence.get("rule") else "None"
    effects = sider_effects
    if not effects and intelligence.get("rule"):
        rule = intelligence["rule"]
        effects = [
            {"side_effect": item, "frequency": "", "source_file": "local_rule_table", "severity": "Moderate"}
            for item in rule.get("common", [])
        ]
        effects.extend(
            {"side_effect": item, "frequency": "", "source_file": "local_rule_table", "severity": "High"}
            for item in rule.get("important", [])
        )
    major_effects = select_major_ades(effects)
    return {
        "medication": med_name,
        "dose": med_dose,
        "rxnorm": rxnorm,
        "classes": class_names,
        "source": source,
        "effects": effects,
        "major_effects": major_effects,
        "severity": summarize_medication_severity(major_effects),
    }


def symptom_tokenize(value: str) -> set[str]:
    normalized = normalize_text(value)
    return {token for token in normalized.split() if token}


def match_symptoms_to_ades(reported_symptoms: list[str], ades: list[dict]) -> list[str]:
    overlap: list[str] = []
    reported_norms = [(symptom, symptom_tokenize(symptom)) for symptom in reported_symptoms if symptom]
    seen: set[str] = set()

    for ade in ades:
        side_effect = str(ade.get("side_effect", "")).strip()
        if not side_effect:
            continue
        ade_tokens = symptom_tokenize(side_effect)
        for reported, reported_tokens in reported_norms:
            if not ade_tokens or not reported_tokens:
                continue
            if ade_tokens & reported_tokens or normalize_text(reported) in normalize_text(side_effect) or normalize_text(side_effect) in normalize_text(reported):
                if reported not in seen:
                    seen.add(reported)
                    overlap.append(reported)
    return overlap


@st.cache_resource
def init_rag_engine():
    if T2DMRAGEngine is None:
        st.error("Failed to import T2DMRAGEngine from rag engine module.")
        if _import_error:
            st.caption(f"Import error: {_import_error}")
        st.info("Make sure rag_engine.py exists and defines T2DMRAGEngine.")
        return None

    try:
        return T2DMRAGEngine()
    except Exception as e:
        st.error(f"Failed to initialize RAG engine: {e}")
        st.info("Make sure setup scripts are completed and API keys are configured.")
        return None


class ClinicianDashboard:
    def __init__(self):
        self.rag_engine = init_rag_engine()

    def load_patient_submissions(self):
        submissions = []
        _app_dir = Path(__file__).resolve().parent
        for file in _app_dir.glob("patient_responses_*.json"):
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    data["filename"] = file.name
                    submissions.append(data)
            except Exception:
                continue
        # Sort by submission_time descending (latest first); fall back to filename
        def _sort_key(sub):
            ts = str(sub.get("submission_time", "") or "")
            return ts if ts else "0"
        return sorted(submissions, key=_sort_key, reverse=True)

    def analyze_patient_with_rag(self, patient_data):
        if not self.rag_engine:
            return {
                "medication_analyses": [],
                "red_flags": patient_data.get("red_flags", []),
                "hypoglycemia_risk": self.assess_hypoglycemia_risk(patient_data),
                "symptoms_reported": patient_data.get("medication_symptoms", ""),
                "risk_breakdown": self.risk_breakdown(patient_data),
            }

        medications = get_effective_medications(patient_data)
        symptoms = patient_data.get("medication_symptoms", "")
        checklist_symptoms = patient_data.get("symptom_checklist", [])
        checklist_str = ", ".join(checklist_symptoms)
        all_symptoms = symptoms + ("\nChecklist: " + checklist_str if checklist_symptoms else "")

        analyses = []
        for med in medications:
            if med.get("name"):
                try:
                    analysis = self.rag_engine.analyze_patient_medication(
                        drug_name=med["name"],
                        patient_symptoms=all_symptoms,
                        comorbidities=patient_data.get("conditions", []),
                        other_medications=[m.get("name", "") for m in medications if m.get("name") and m.get("name") != med["name"]]
                        + patient_data.get("other_medications", "").split("\n"),
                    )
                    analyses.append(analysis)
                except Exception as e:
                    error_text = str(e)
                    if "RESOURCE_EXHAUSTED" in error_text or "429" in error_text or "Too Many Requests" in error_text:
                        analyses.append(
                            {
                                "drug": med["name"],
                                "analysis": (
                                    "RAG analysis unavailable: Pinecone's monthly embedding quota has "
                                    "been reached for this account. It will resume once the quota resets "
                                    "or the plan is upgraded. The rest of the dashboard is unaffected."
                                ),
                                "sources": [],
                            }
                        )
                        break  # same quota error will repeat for every remaining medication
                    analyses.append({"drug": med["name"], "analysis": f"RAG analysis failed: {e}", "sources": []})

        return {
            "medication_analyses": analyses,
            "red_flags": patient_data.get("red_flags", []),
            "hypoglycemia_risk": self.assess_hypoglycemia_risk(patient_data),
            "symptoms_reported": all_symptoms,
            "risk_breakdown": self.risk_breakdown(patient_data),
        }

    def assess_hypoglycemia_risk(self, patient_data):
        risk = self.risk_breakdown(patient_data)
        risk_score = sum(risk.values())
        level = "HIGH" if risk_score >= 5 else "MODERATE" if risk_score >= 3 else "LOW"
        return {"risk_level": level, "risk_score": risk_score, "risk_factors": self.risk_factors(patient_data)}

    def risk_breakdown(self, patient_data):
        components = {"Medication": 0, "Age": 0, "History": 0, "Meals": 0, "Kidney": 0}
        med_names = [med.get("name", "").lower() for med in get_effective_medications(patient_data)]
        on_secretagogue_or_insulin = any(
            t in m for m in med_names for t in ("glipizide", "glyburide", "glimepiride", "insulin"))
        if on_secretagogue_or_insulin and _has_kidney_disease(patient_data):
            components["Kidney"] += 2

        if any("glipizide" in m or "glyburide" in m or "glimepiride" in m for m in med_names):
            components["Medication"] += 3
        if any("insulin" in m for m in med_names):
            components["Medication"] += 3

        age = patient_data.get("age", 0) or 0
        if age > 75:
            components["Age"] += 2
        elif age > 65:
            components["Age"] += 1

        hypo_freq = patient_data.get("hypoglycemia_frequency", "Never")
        if hypo_freq in ["Often (weekly)", "Frequently (daily)"]:
            components["History"] += 2
        elif hypo_freq == "Sometimes (monthly)":
            components["History"] += 1

        if patient_data.get("meal_regularity") in ["Sometimes", "Often"]:
            components["Meals"] += 1

        return components

    def risk_factors(self, patient_data):
        factors = []
        med_names = [med.get("name", "").lower() for med in get_effective_medications(patient_data)]
        if any("glipizide" in m or "glyburide" in m or "glimepiride" in m for m in med_names):
            factors.append("Sulfonylurea use")
        if any("insulin" in m for m in med_names):
            factors.append("Insulin use")

        age = patient_data.get("age", 0) or 0
        if age > 75:
            factors.append(f"Age >75 ({age})")
        elif age > 65:
            factors.append(f"Age >65 ({age})")

        hypo_freq = patient_data.get("hypoglycemia_frequency", "Never")
        if hypo_freq in ["Often (weekly)", "Frequently (daily)"]:
            factors.append(f"Frequent hypoglycemia ({hypo_freq})")
        elif hypo_freq == "Sometimes (monthly)":
            factors.append("Occasional hypoglycemia")

        if patient_data.get("meal_regularity") in ["Sometimes", "Often"]:
            factors.append("Irregular meal timing")

        if _has_kidney_disease(patient_data):
            factors.append("Kidney disease (reduced clearance of sulfonylureas/insulin)")
        if any(t in m for m in med_names for t in ("metoprolol", "carvedilol", "atenolol", "bisoprolol", "propranolol")):
            factors.append("Beta-blocker may mask hypoglycemia warning signs")

        return factors

    def create_safety_summary(self, patient_data, rag_analysis):
        ehr = patient_data.get("ehr_record", {})
        name = (patient_data.get("patient_name") or ehr.get("name") or "").strip()
        dob  = (patient_data.get("date_of_birth") or ehr.get("date_of_birth") or "").strip()
        summary = {
            "patient_id": patient_data.get("patient_id") or patient_data.get("filename", "Unknown"),
            "patient_name": name,
            "date_of_birth": dob,
            "diabetes_type": ehr.get("diabetes_type", ""),
            "sdoh_factor": ehr.get("sdoh_factor", ""),
            "submission_time": patient_data.get("submission_time", ""),
            "age": patient_data.get("age", "—"),
            "gender": patient_data.get("gender", "—"),
            "primary_concerns": [],
            "action_items": [],
            "requires_immediate_attention": False,
        }

        if rag_analysis.get("red_flags"):
            red_flags_str = ", ".join(rag_analysis["red_flags"])
            summary["primary_concerns"].append("Red flags: " + red_flags_str)
            summary["action_items"].append("Immediate clinical assessment required")
            summary["requires_immediate_attention"] = True

        for analysis in rag_analysis.get("medication_analyses", []):
            if parse_rag_risk_level(analysis.get("analysis", "")) == "HIGH":
                drug = analysis.get("drug", "medication")
                summary["primary_concerns"].append(f"High risk with {drug}")
                summary["action_items"].append(f"Review {drug}")

        if rag_analysis["hypoglycemia_risk"]["risk_level"] == "HIGH":
            summary["primary_concerns"].append("High hypoglycemia risk")
            summary["action_items"].append("Educate patient on hypoglycemia recognition and treatment")
            summary["action_items"].append("Consider medication adjustment")

        if not summary["action_items"]:
            summary["action_items"].append("Routine clinical review")

        hypo = rag_analysis.get("hypoglycemia_risk", {})
        summary["_hypo_level"] = hypo.get("risk_level", "LOW")
        summary["_hypo_score"] = hypo.get("risk_score", 0)

        return summary


# ── Shared helpers ─────────────────────────────────────────────────────────────

def inject_dashboard_styles():
    st.markdown(
        """
        <style>
        header[data-testid="stHeader"] {
            background: linear-gradient(90deg, #0b2736 0%, #0f3d46 100%) !important;
            border-bottom: 1px solid rgba(255,255,255,0.07) !important;
            box-shadow: 0 1px 8px rgba(15,23,42,0.18) !important;
        }
        div[data-testid="stToolbar"] button,
        div[data-testid="stToolbarActions"] button {
            color: rgba(255,255,255,0.80) !important;
        }

        .stApp {
            background:
                radial-gradient(circle at top left, rgba(29, 78, 216, 0.10), transparent 28%),
                radial-gradient(circle at top right, rgba(15, 118, 110, 0.10), transparent 24%),
                linear-gradient(180deg, #f7fbfd 0%, #eef4f8 100%);
        }
        .block-container { max-width: 1380px; padding-top: 3.2rem; padding-bottom: 1.5rem; }

        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0b1f33 0%, #0f2941 100%);
            border-right: 1px solid rgba(255,255,255,0.07);
        }
        section[data-testid="stSidebar"] * { color: rgba(255,255,255,0.92) !important; }
        section[data-testid="stSidebar"] .stSelectbox div[data-baseweb="select"] { border-radius: 10px !important; }
        section[data-testid="stSidebar"] .stTextInput input,
        section[data-testid="stSidebar"] .stSelectbox input {
            background: #ffffff !important;
            color: #0f172a !important;
        }

        /* Banner */
        .cd-banner {
            display: flex; align-items: center; justify-content: space-between;
            background: linear-gradient(135deg, #0b1f33 0%, #1d3a5f 52%, #0f2941 100%);
            border-radius: 16px; padding: 0.65rem 1.1rem; margin-bottom: 0.9rem;
        }
        .cd-banner-left { display: flex; align-items: center; gap: 0.75rem; }
        .cd-banner-icon {
            font-size: 1.45rem; width: 2.4rem; height: 2.4rem;
            display: flex; align-items: center; justify-content: center;
            background: rgba(255,255,255,0.12); border-radius: 10px;
        }
        .cd-banner-title { font-size: 1.15rem; font-weight: 800; color: #f0f9ff; margin: 0; }
        .cd-banner-sub { font-size: 0.72rem; color: rgba(186,230,253,0.78); margin: 0; }
        .cd-banner-badge {
            font-size: 0.72rem; font-weight: 700; color: rgba(240,249,255,0.82);
            background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.18);
            border-radius: 999px; padding: 0.28rem 0.7rem;
        }

        /* Panel headers */
        .cd-panel-head {
            display: flex; align-items: center; gap: 0.45rem;
            margin-bottom: 0.8rem; padding-bottom: 0.55rem;
            border-bottom: 1px solid rgba(15,23,42,0.08);
        }
        .cd-panel-icon {
            font-size: 0.95rem; width: 1.75rem; height: 1.75rem;
            display: flex; align-items: center; justify-content: center; border-radius: 8px;
        }
        .cd-panel-icon--blue  { background: rgba(29,78,216,0.10); }
        .cd-panel-icon--teal  { background: rgba(15,118,110,0.10); }
        .cd-panel-icon--amber { background: rgba(180,83,9,0.10); }
        .cd-panel-icon--red   { background: rgba(185,28,28,0.10); }
        .cd-panel-title { font-size: 0.92rem; font-weight: 800; color: #0f172a; margin: 0; }

        /* Symptom / tag pills */
        .cd-pills { display: flex; flex-wrap: wrap; gap: 0.28rem; margin: 0.3rem 0 0.5rem; }
        .cd-pill {
            display: inline-flex; align-items: center;
            padding: 0.22rem 0.52rem; border-radius: 999px;
            font-size: 0.76rem; font-weight: 600;
        }
        .cd-pill--teal   { background: rgba(15,118,110,0.10); color: #0f766e; border: 1px solid rgba(15,118,110,0.22); }
        .cd-pill--blue   { background: rgba(29,78,216,0.10);  color: #1d4ed8; border: 1px solid rgba(29,78,216,0.20); }
        .cd-pill--amber  { background: rgba(180,83,9,0.10);   color: #b45309; border: 1px solid rgba(180,83,9,0.20); }
        .cd-pill--red    { background: rgba(185,28,28,0.10);  color: #b91c1c; border: 1px solid rgba(185,28,28,0.20); }
        .cd-pill--gray   { background: rgba(15,23,42,0.05);   color: #475569; border: 1px solid rgba(15,23,42,0.10); }

        /* Medication rows */
        .cd-med-row {
            display: flex; align-items: baseline; justify-content: space-between;
            padding: 0.45rem 0.6rem; border-radius: 10px; margin-bottom: 0.28rem;
            background: rgba(15,23,42,0.025); border: 1px solid rgba(15,23,42,0.06);
        }
        .cd-med-name { font-size: 0.88rem; font-weight: 700; color: #0f172a; }
        .cd-med-dose {
            font-size: 0.74rem; font-weight: 600; color: #fff;
            background: rgba(29,78,216,0.70); border-radius: 999px; padding: 0.13rem 0.48rem;
        }

        /* Risk badge */
        .cd-risk-badge {
            display: inline-flex; align-items: center; gap: 0.3rem;
            font-size: 0.8rem; font-weight: 800;
            border-radius: 999px; padding: 0.25rem 0.7rem;
            border: 1px solid currentColor;
        }

        /* Sub-labels */
        .cd-sublabel {
            font-size: 0.66rem; font-weight: 700; text-transform: uppercase;
            letter-spacing: 0.09em; color: #94a3b8; margin: 0.55rem 0 0.28rem;
        }

        /* Metric card tweaks */
        div[data-testid="stMetric"] {
            background: rgba(255,255,255,0.92) !important;
            border: 1px solid rgba(15,23,42,0.09) !important;
            border-radius: 14px !important;
            padding: 0.7rem 0.85rem !important;
            box-shadow: 0 6px 16px rgba(15,23,42,0.05) !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 16px !important;
            background: rgba(255,255,255,0.88) !important;
            box-shadow: 0 8px 24px rgba(15,23,42,0.06) !important;
        }

        div[data-testid="stExpander"] {
            border: 1px solid rgba(15,23,42,0.09) !important;
            border-radius: 13px !important;
            background: rgba(255,255,255,0.82) !important;
        }

        div[data-testid="stDataFrame"], div[data-testid="stTable"] {
            border-radius: 14px; overflow: hidden;
            border: 1px solid rgba(15,23,42,0.09);
            box-shadow: 0 6px 16px rgba(15,23,42,0.04);
        }

        .stButton button { border-radius: 12px !important; font-weight: 800 !important; }

        /* ── Medication cards ─────────────────────────────────────── */
        .cd-med-card {
            display: flex; align-items: center; gap: 0.75rem;
            background: #fff; border: 1px solid rgba(15,23,42,0.08);
            border-radius: 12px; padding: 0.7rem 0.9rem; margin-bottom: 0.45rem;
            box-shadow: 0 2px 8px rgba(15,23,42,0.04);
        }
        .cd-med-num {
            flex-shrink: 0; width: 1.7rem; height: 1.7rem; border-radius: 50%;
            background: rgba(29,78,216,0.09); border: 1px solid rgba(29,78,216,0.18);
            display: flex; align-items: center; justify-content: center;
            font-size: 0.72rem; font-weight: 800; color: #1d4ed8;
        }
        .cd-med-info { flex: 1; min-width: 0; }
        .cd-med-name-v2 {
            font-size: 0.92rem; font-weight: 800; color: #0f172a;
            margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .cd-med-dose-v2 {
            flex-shrink: 0; font-size: 0.74rem; font-weight: 700;
            color: #1d4ed8; background: rgba(29,78,216,0.08);
            border: 1px solid rgba(29,78,216,0.18); border-radius: 8px;
            padding: 0.2rem 0.6rem; white-space: nowrap;
        }

        /* ── RAG analysis cards ───────────────────────────────────── */
        .cd-rag-card {
            background: #fff; border: 1px solid rgba(15,23,42,0.08);
            border-left: 3px solid #1d4ed8;
            border-radius: 0 12px 12px 0; padding: 0.8rem 1rem;
            margin-bottom: 0.6rem; box-shadow: 0 2px 8px rgba(15,23,42,0.04);
        }
        .cd-rag-drug {
            font-size: 0.78rem; font-weight: 800; color: #1d4ed8;
            text-transform: uppercase; letter-spacing: 0.08em;
            margin-bottom: 0.45rem;
        }
        .cd-rag-text {
            font-size: 0.85rem; color: #334155; line-height: 1.6;
            white-space: pre-wrap; word-break: break-word;
        }
        .cd-rag-sources { margin-top: 0.55rem; display: flex; flex-wrap: wrap; gap: 0.3rem; }
        .cd-rag-src {
            font-size: 0.69rem; color: #64748b;
            background: rgba(15,23,42,0.04); border: 1px solid rgba(15,23,42,0.08);
            border-radius: 6px; padding: 0.13rem 0.42rem;
        }

        /* ── Interaction cards ────────────────────────────────────── */
        .cd-ix-card {
            background: #fff; border: 1px solid rgba(15,23,42,0.08);
            border-radius: 12px; padding: 0.8rem 1rem;
            margin-bottom: 0.5rem; box-shadow: 0 2px 8px rgba(15,23,42,0.04);
        }
        .cd-ix-header {
            display: flex; align-items: center; gap: 0.5rem;
            flex-wrap: wrap; margin-bottom: 0.45rem;
        }
        .cd-ix-pair { font-size: 0.92rem; font-weight: 800; color: #0f172a; }
        .cd-ix-arrow { font-size: 0.85rem; color: #94a3b8; }
        .cd-ix-sev {
            font-size: 0.69rem; font-weight: 800; border-radius: 999px;
            padding: 0.2rem 0.6rem; text-transform: uppercase; letter-spacing: 0.07em;
            margin-left: auto;
        }
        .cd-ix-sev--critical { background: rgba(185,28,28,0.10); color: #b91c1c; border: 1px solid rgba(185,28,28,0.25); }
        .cd-ix-sev--major    { background: rgba(194,65,12,0.10); color: #c2410c; border: 1px solid rgba(194,65,12,0.22); }
        .cd-ix-sev--moderate { background: rgba(180,83,9,0.10);  color: #b45309; border: 1px solid rgba(180,83,9,0.25); }
        .cd-ix-sev--monitor  { background: rgba(15,23,42,0.05);  color: #475569; border: 1px solid rgba(15,23,42,0.12); }
        .cd-ix-mechanism { font-size: 0.81rem; color: #64748b; margin-bottom: 0.35rem; }
        .cd-ix-rec {
            font-size: 0.83rem; color: #0f172a;
            background: rgba(29,78,216,0.04); border-left: 2px solid #1d4ed8;
            padding: 0.38rem 0.65rem; border-radius: 0 8px 8px 0;
        }

        /* ── Patient identity card ────────────────────────────────── */
        .cd-id-card {
            display: flex; align-items: center; justify-content: space-between;
            background: linear-gradient(135deg, #0b1f33 0%, #1d3a5f 55%, #0f2941 100%);
            border-radius: 16px; padding: 1rem 1.3rem; margin-bottom: 1rem;
            gap: 1rem;
        }
        .cd-id-avatar {
            flex-shrink: 0;
            width: 3.2rem; height: 3.2rem;
            background: rgba(255,255,255,0.12);
            border: 2px solid rgba(255,255,255,0.20);
            border-radius: 50%;
            display: flex; align-items: center; justify-content: center;
            font-size: 1.45rem;
        }
        .cd-id-main { flex: 1; min-width: 0; }
        .cd-id-name {
            font-size: 1.25rem; font-weight: 800; color: #f0f9ff;
            margin: 0 0 0.18rem 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .cd-id-meta {
            font-size: 0.77rem; color: rgba(186,230,253,0.80);
            display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center;
        }
        .cd-id-sep { color: rgba(186,230,253,0.35); }
        .cd-id-chips { display: flex; flex-shrink: 0; flex-wrap: wrap; gap: 0.4rem; align-items: center; }
        .cd-id-chip {
            font-size: 0.72rem; font-weight: 700;
            padding: 0.26rem 0.65rem; border-radius: 999px;
            background: rgba(255,255,255,0.10); border: 1px solid rgba(255,255,255,0.18);
            color: rgba(240,249,255,0.88); white-space: nowrap;
        }
        .cd-id-chip--attn {
            background: rgba(185,28,28,0.30); border-color: rgba(248,113,113,0.45);
            color: #fca5a5;
        }
        .cd-id-chip--ok {
            background: rgba(15,118,110,0.25); border-color: rgba(20,184,166,0.40);
            color: #5eead4;
        }
        .cd-id-chip--warn {
            background: rgba(180,83,9,0.28); border-color: rgba(251,191,36,0.35);
            color: #fcd34d;
        }

        /* ── Stat tiles ────────────────────────────────────────────── */
        .cd-stats-row {
            display: grid; grid-template-columns: repeat(3, 1fr);
            gap: 0.65rem; margin-bottom: 1rem;
        }
        .cd-stat {
            background: rgba(255,255,255,0.94); border: 1px solid rgba(15,23,42,0.09);
            border-radius: 14px; padding: 0.85rem 1rem;
            box-shadow: 0 4px 12px rgba(15,23,42,0.05);
            display: flex; align-items: center; gap: 0.75rem;
        }
        .cd-stat-icon {
            width: 2.4rem; height: 2.4rem; border-radius: 10px; flex-shrink: 0;
            display: flex; align-items: center; justify-content: center; font-size: 1.1rem;
        }
        .cd-stat-icon--blue  { background: rgba(29,78,216,0.10); }
        .cd-stat-icon--teal  { background: rgba(15,118,110,0.10); }
        .cd-stat-icon--low   { background: rgba(15,118,110,0.10); }
        .cd-stat-icon--mod   { background: rgba(180,83,9,0.10); }
        .cd-stat-icon--high  { background: rgba(185,28,28,0.10); }
        .cd-stat-body { min-width: 0; }
        .cd-stat-label {
            font-size: 0.68rem; font-weight: 700; text-transform: uppercase;
            letter-spacing: 0.09em; color: #94a3b8; margin-bottom: 0.18rem;
        }
        .cd-stat-value { font-size: 1.3rem; font-weight: 800; color: #0f172a; line-height: 1.1; }
        .cd-stat-sub   { font-size: 0.74rem; color: #64748b; margin-top: 0.1rem; }
        .cd-stat-value--low  { color: #0f766e; }
        .cd-stat-value--mod  { color: #b45309; }
        .cd-stat-value--high { color: #b91c1c; }

        /* ── Medication list (patient-portal style) ──────────────────── */
        .pp-med-item {
            display: flex; align-items: baseline; gap: 0.5rem;
            margin-bottom: 0.38rem; font-size: 0.86rem;
        }
        .pp-med-num  { color: #0f766e; font-weight: 700; min-width: 1.2rem; }
        .pp-med-name { color: #0f172a; font-weight: 600; }
        .pp-med-dose { color: #64748b; font-size: 0.78rem; }
        .pp-med-none { font-size: 0.78rem; color: #94a3b8; font-style: italic; }

        @media (max-width: 900px) {
            .block-container { padding-left: 0.75rem; padding-right: 0.75rem; }
            .cd-id-card { flex-direction: column; align-items: flex-start; }
            .cd-stats-row { grid-template-columns: 1fr 1fr; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_banner():
    today = datetime.now().strftime("%b %d, %Y")
    st.markdown(
        f"""
        <div class="cd-banner">
          <div class="cd-banner-left">
            <div class="cd-banner-icon">🧑‍⚕️</div>
            <div>
              <p class="cd-banner-title">Clinician Dashboard</p>
              <p class="cd-banner-sub">T2DM &nbsp;·&nbsp; Medication Safety &amp; Risk Review</p>
            </div>
          </div>
          <span class="cd-banner-badge">{today}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_patient_card(safety_summary: dict, medications: list):
    """Render the identity card + medication list at the top of the overview."""
    pid    = html.escape(str(safety_summary.get("patient_id", "—")))
    name   = html.escape(str(safety_summary.get("patient_name") or "Patient " + pid))
    dob    = html.escape(str(safety_summary.get("date_of_birth") or "—"))
    age    = html.escape(str(safety_summary.get("age", "—")))
    gender = html.escape(str(safety_summary.get("gender", "—")))
    diab   = html.escape(str(safety_summary.get("diabetes_type") or ""))
    sdoh   = html.escape(str(safety_summary.get("sdoh_factor") or ""))
    sub    = str(safety_summary.get("submission_time", ""))[:16].replace("T", " ")

    attention = safety_summary.get("requires_immediate_attention", False)
    status_chip = (
        "<span class=’cd-id-chip cd-id-chip--attn’>⚠ Attention required</span>"
        if attention
        else "<span class=’cd-id-chip cd-id-chip--ok’>✓ Stable</span>"
    )
    diab_chip  = f"<span class=’cd-id-chip’>{diab}</span>" if diab else ""
    sdoh_chip  = f"<span class=’cd-id-chip cd-id-chip--warn’>⚑ {sdoh}</span>" if sdoh else ""
    sub_chip   = f"<span class=’cd-id-chip’>Submitted {sub}</span>" if sub else ""

    st.markdown(
        f"""
        <div class="cd-id-card">
          <div class="cd-id-avatar">👤</div>
          <div class="cd-id-main">
            <p class="cd-id-name">{name}</p>
            <div class="cd-id-meta">
              <span>DOB &nbsp;<strong style="color:#bae6fd">{dob}</strong></span>
              <span class="cd-id-sep">|</span>
              <span><strong style="color:#bae6fd">{age}</strong> yr</span>
              <span class="cd-id-sep">|</span>
              <span>{gender}</span>
              <span class="cd-id-sep">|</span>
              <span style="color:rgba(186,230,253,0.60)">ID: {pid}</span>
            </div>
          </div>
          <div class="cd-id-chips">
            {status_chip}
            {diab_chip}
            {sdoh_chip}
            {sub_chip}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ── Medication list ────────────────────────────────────────────────────────
    med_names = [
        html.escape((m.get("name") or "").strip())
        for m in medications
        if (m.get("name") or "").strip()
    ]
    if med_names:
        chips = "".join(
            f"<span class=’cd-id-chip’ style=’font-size:0.78rem;padding:0.18rem 0.6rem;’>{n}</span>"
            for n in med_names
        )
        st.markdown(
            f"""
            <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;
                        padding:0.55rem 0.2rem 0.8rem;">
              <span style="font-size:0.65rem;font-weight:800;text-transform:uppercase;
                           letter-spacing:0.1em;color:#94a3b8;white-space:nowrap;">
                💊 Medications
              </span>
              {chips}
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            "<p style=’font-size:0.78rem;color:#94a3b8;padding:0.4rem 0 0.8rem;’>"
            "No medications recorded.</p>",
            unsafe_allow_html=True,
        )


def render_panel_header(icon: str, title: str, icon_class: str = "cd-panel-icon--teal"):
    st.markdown(
        f"""
        <div class="cd-panel-head">
          <div class="cd-panel-icon {icon_class}">{icon}</div>
          <span class="cd-panel-title">{html.escape(title)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sublabel(text: str):
    st.markdown(f"<p class=’cd-sublabel’>{html.escape(text)}</p>", unsafe_allow_html=True)


def render_pills(items: list[str], pill_class: str = "cd-pill--gray"):
    if not items:
        return
    pills = "".join(f"<span class=’cd-pill {pill_class}’>{html.escape(s)}</span>" for s in items)
    st.markdown(f"<div class=’cd-pills’>{pills}</div>", unsafe_allow_html=True)


def render_med_list(medications: list[dict]):
    if not medications:
        st.caption("No medications listed.")
        return
    parts = []
    for i, m in enumerate(medications, 1):
        name = html.escape((m.get("name") or "").strip())
        if not name:
            continue
        dose = html.escape((m.get("dose") or "").strip())
        dose_html = f"<span class=’cd-med-dose-v2’>{dose}</span>" if dose else ""
        parts.append(
            f"<div class=’cd-med-card’>"
            f"<div class=’cd-med-num’>{i}</div>"
            f"<div class=’cd-med-info’><p class=’cd-med-name-v2’>{name}</p></div>"
            f"{dose_html}"
            f"</div>"
        )
    st.markdown("".join(parts), unsafe_allow_html=True)


def render_risk_breakdown_chart(risk_breakdown: dict):
    fig = go.Figure(
        go.Bar(
            x=list(risk_breakdown.values()),
            y=list(risk_breakdown.keys()),
            orientation="h",
            marker_color=["#1d4ed8", "#0f766e", "#b45309", "#14b8a6"],
            text=[str(v) for v in risk_breakdown.values()],
            textposition="outside",
        )
    )
    fig.update_layout(
        height=220,
        margin=dict(l=8, r=30, t=10, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(tickfont=dict(size=12)),
        font=dict(color="#0f172a", size=12),
    )
    st.plotly_chart(fig, use_container_width=True)


def render_common_symptoms_panel(medications: list[dict]):
    with st.container(border=True):
        render_panel_header("🔁", "Common Symptoms Across Medications", "cd-panel-icon--amber")

        if len(medications) < 2:
            st.info("At least two medications are needed to find common symptoms.")
            return

        med_effects: dict[str, list[dict]] = {}
        for med in medications:
            med_name = (med.get("name") or "").strip()
            if not med_name:
                continue
            profile = build_ade_profile(med)
            med_effects[med_name] = profile.get("major_effects", [])

        if len(med_effects) < 2:
            st.info("Not enough medication data to compare symptoms.")
            return

        symptom_to_meds: dict[str, list[str]] = defaultdict(list)
        symptom_display: dict[str, str] = {}

        for med_name, effects in med_effects.items():
            seen_for_med: set[str] = set()
            for e in effects:
                se = e.get("side_effect", "").strip()
                if not se:
                    continue
                norm = normalize_compact(se)
                if not norm or norm in seen_for_med:
                    continue
                seen_for_med.add(norm)
                symptom_to_meds[norm].append(med_name)
                if norm not in symptom_display:
                    symptom_display[norm] = se

        common = sorted(
            [(norm, meds) for norm, meds in symptom_to_meds.items() if len(meds) >= 2],
            key=lambda x: len(x[1]),
            reverse=True,
        )[:5]

        if not common:
            st.success("No shared adverse effects found between the current medications.")
            return

        total_meds = len(med_effects)
        st.caption(f"Side effects appearing in 2 or more of the patient's {total_meds} medications (top {len(common)} shown)")

        rows = []
        for norm, meds in common:
            display_name = html.escape(symptom_display.get(norm, norm))
            plain = html.escape(plain_ade(symptom_display.get(norm, norm)))
            plain_html = f" <span style='font-size:0.74rem;color:#64748b;'>— {plain}</span>" if plain else ""
            count = len(meds)
            badge_color = "#b91c1c" if count >= 3 else "#b45309"
            med_chips = "".join(
                f"<span class='cd-pill cd-pill--blue' style='font-size:0.70rem;'>{html.escape(m)}</span>"
                for m in meds
            )
            rows.append(
                f"<div style='display:flex;align-items:center;gap:0.6rem;flex-wrap:wrap;"
                f"padding:0.55rem 0.65rem;border-radius:10px;margin-bottom:0.35rem;"
                f"background:rgba(15,23,42,0.025);border:1px solid rgba(15,23,42,0.07);'>"
                f"<span style='font-size:0.88rem;font-weight:700;color:#0f172a;min-width:9rem;'>"
                f"{display_name}</span>"
                f"{plain_html}"
                f"<span style='margin-left:auto;font-size:0.72rem;font-weight:800;color:{badge_color};"
                f"background:rgba(15,23,42,0.05);border-radius:999px;padding:0.18rem 0.55rem;"
                f"border:1px solid rgba(15,23,42,0.12);white-space:nowrap;'>"
                f"{count}&nbsp;of&nbsp;{total_meds} meds</span>"
                f"<div style='display:flex;flex-wrap:wrap;gap:0.25rem;'>{med_chips}</div>"
                f"</div>"
            )
        st.markdown("".join(rows), unsafe_allow_html=True)


def get_patient_visit_history(patient_id: str, submissions: list[dict], limit: int = 4) -> list[dict]:
    """Return this patient's most recent submissions (latest first), already sorted upstream."""
    if not patient_id:
        return []
    matches = [
        sub for sub in submissions
        if str(sub.get("patient_id") or sub.get("ehr_record", {}).get("patient_id") or "") == str(patient_id)
    ]
    return matches[:limit]


def render_visit_history_panel(patient_id: str, submissions: list[dict], current_filename: str = ""):
    with st.container(border=True):
        render_panel_header("🗓️", "Recent Visit History", "cd-panel-icon--blue")

        visits = get_patient_visit_history(patient_id, submissions, limit=4)
        if not visits:
            st.info("No prior visits found for this patient.")
            return

        st.caption(f"Last {len(visits)} visit{'s' if len(visits) != 1 else ''} on record for this patient.")

        for i, visit in enumerate(visits):
            timestamp = str(visit.get("submission_time", "") or "")
            date_display = ""
            if timestamp:
                try:
                    dt = datetime.fromisoformat(timestamp[:19])
                    date_display = dt.strftime("%b %d, %Y  %H:%M")
                except Exception:
                    date_display = timestamp[:16]
            if not date_display:
                date_display = visit.get("form_date") or "Unknown date"

            is_current = bool(current_filename) and visit.get("filename") == current_filename
            current_badge = (
                " <span class='cd-pill cd-pill--blue' style='font-size:0.68rem;'>Current</span>"
                if is_current else ""
            )

            ehr_record = visit.get("ehr_record", {})
            symptoms = [
                s.strip() for s in list(dict.fromkeys(
                    (visit.get("clinical_note_symptoms") or extract_symptoms_from_clinical_notes(ehr_record.get("clinical_notes", "")))
                    + ([visit.get("medication_symptoms", "")] if visit.get("medication_symptoms") else [])
                    + visit.get("symptom_checklist", [])
                )) if s and s.strip()
            ]

            medications = get_effective_medications(visit)
            med_labels = []
            for m in medications:
                name = (m.get("name") or "").strip()
                if not name:
                    continue
                dose = (m.get("dose") or "").strip()
                med_labels.append(name + (f" ({dose})" if dose else ""))

            st.markdown(
                f"<p style='font-size:0.9rem;font-weight:800;color:#0f172a;margin:0.7rem 0 0.3rem;'>"
                f"🗓️ {html.escape(date_display)}{current_badge}</p>",
                unsafe_allow_html=True,
            )

            col_sym, col_med = st.columns(2)
            with col_sym:
                render_sublabel("Symptoms reported")
                if symptoms:
                    render_pills(symptoms, "cd-pill--amber")
                else:
                    st.caption("None reported.")
            with col_med:
                render_sublabel("Medications")
                if med_labels:
                    render_pills(med_labels, "cd-pill--teal")
                else:
                    st.caption("None listed.")

            if i < len(visits) - 1:
                st.markdown("<hr style='margin:0.5rem 0;border-color:rgba(15,23,42,0.08);'>", unsafe_allow_html=True)


def render_patient_stats(safety_summary: dict, medications: list, red_flags: list):
    hypo_level = safety_summary.get("_hypo_level", "LOW")
    hypo_score = safety_summary.get("_hypo_score", 0)
    med_count  = len(medications)
    flag_count = len(red_flags)

    risk_icon_cls  = "cd-stat-icon--high" if hypo_level == "HIGH" else "cd-stat-icon--mod" if hypo_level == "MODERATE" else "cd-stat-icon--low"
    risk_val_cls   = "cd-stat-value--high" if hypo_level == "HIGH" else "cd-stat-value--mod" if hypo_level == "MODERATE" else "cd-stat-value--low"
    flag_icon_cls  = "cd-stat-icon--high" if flag_count else "cd-stat-icon--teal"
    flag_val_cls   = "cd-stat-value--high" if flag_count else "cd-stat-value--low"
    flag_icon      = "🚨" if flag_count else "✓"
    flag_sub       = "requires attention" if flag_count else "none reported"

    st.markdown(
        f"""
        <div class="cd-stats-row">
          <div class="cd-stat">
            <div class="cd-stat-icon cd-stat-icon--blue">💊</div>
            <div class="cd-stat-body">
              <div class="cd-stat-label">Medications</div>
              <div class="cd-stat-value">{med_count}</div>
              <div class="cd-stat-sub">active agent{"s" if med_count != 1 else ""}</div>
            </div>
          </div>
          <div class="cd-stat">
            <div class="cd-stat-icon {risk_icon_cls}">⚡</div>
            <div class="cd-stat-body">
              <div class="cd-stat-label">Hypo Risk</div>
              <div class="cd-stat-value {risk_val_cls}">{hypo_level}</div>
              <div class="cd-stat-sub">score {hypo_score}</div>
            </div>
          </div>
          <div class="cd-stat">
            <div class="cd-stat-icon {flag_icon_cls}">{flag_icon}</div>
            <div class="cd-stat-body">
              <div class="cd-stat-label">Red Flags</div>
              <div class="cd-stat-value {flag_val_cls}">{flag_count}</div>
              <div class="cd-stat-sub">{flag_sub}</div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_medications_tab(selected_patient: dict, rag_analysis: dict):
    medications = get_effective_medications(selected_patient)
    ehr_record = selected_patient.get("ehr_record", {})

    reported_symptoms = list(dict.fromkeys(
        (selected_patient.get("clinical_note_symptoms") or extract_symptoms_from_clinical_notes(ehr_record.get("clinical_notes", "")))
        + ([selected_patient.get("medication_symptoms", "")] if selected_patient.get("medication_symptoms") else [])
        + selected_patient.get("symptom_checklist", [])
    ))

    # ── 1. Medication List ────────────────────────────────────────────────────
    with st.container(border=True):
        render_panel_header("💊", "Medication List", "cd-panel-icon--teal")
        if not medications:
            st.markdown("<p class='pp-med-none'>No medications listed.</p>", unsafe_allow_html=True)
        else:
            med_items = []
            for i, m in enumerate(medications, 1):
                name = html.escape((m.get("name") or "").strip())
                if not name:
                    continue
                dose = html.escape((m.get("dose") or "").strip())
                dose_html = f" <span class='pp-med-dose'>— {dose}</span>" if dose else ""
                med_items.append(
                    f"<div class='pp-med-item'>"
                    f"<span class='pp-med-num'>{i}.</span>"
                    f"<span class='pp-med-name'>{name}</span>"
                    f"{dose_html}</div>"
                )
            st.markdown("".join(med_items), unsafe_allow_html=True)

    # ── 1.5. Common Symptoms Across Medications ───────────────────────────────
    render_common_symptoms_panel(medications)

    # ── 2. Adverse Drug Events — expanders per drug ────────────────────────────
    with st.container(border=True):
        render_panel_header("⚠️", "Adverse Drug Events", "cd-panel-icon--amber")
        if not medications:
            st.info("No medications available.")
        else:
            if not load_sider_index().get("files"):
                st.caption("No SIDER data files found — using rule-based fallback.")
            for med in medications:
                med_name = (med.get("name") or "").strip()
                med_dose = (med.get("dose") or "").strip()
                if not med_name:
                    continue
                profile = build_ade_profile(med)
                effects = profile.get("major_effects", [])
                overlap = match_symptoms_to_ades(reported_symptoms, effects)
                rxnorm  = profile.get("rxnorm", {})
                sev     = profile.get("severity", "?")
                label   = med_name + ("  ·  " + med_dose if med_dose else "") + "  [" + sev + "]"
                with st.expander(label, expanded=False):
                    info_row = "RxNorm: " + rxnorm.get("canonical_name", med_name)
                    if rxnorm.get("rxcui"):
                        info_row += "  ·  RxCUI: " + rxnorm["rxcui"]
                    st.caption(info_row)
                    if profile.get("classes"):
                        st.caption("Class: " + ", ".join(profile["classes"][:3]))
                    if effects:
                        ade_items = []
                        for e in effects:
                            se   = html.escape(e.get("side_effect", "").strip())
                            desc = plain_ade(e.get("side_effect", ""))
                            desc_html = f" <span class='pp-med-dose'>— {html.escape(desc)}</span>" if desc else ""
                            ade_items.append(
                                f"<div class='pp-med-item'>"
                                f"<span class='pp-med-name'>{se}</span>"
                                f"{desc_html}</div>"
                            )
                        st.markdown("".join(ade_items), unsafe_allow_html=True)
                    else:
                        st.caption("No ADEs found for this medication.")
                    if overlap:
                        render_sublabel("Symptom overlap")
                        render_pills(overlap, "cd-pill--red")

    # ── 3. Drug Interactions — styled cards ───────────────────────────────────
    with st.container(border=True):
        render_panel_header("🔗", "Drug Interactions", "cd-panel-icon--red")
        if len(medications) < 2:
            st.info("At least two medications are needed for interaction analysis.")
        else:
            interactions = build_drug_interactions(medications)
            if not interactions:
                st.success("No known interactions found for the current regimen.")
            else:
                ix_count = len(interactions)
                st.caption(str(ix_count) + " potential interaction" + ("s" if ix_count != 1 else "") + " identified")
                cards = []
                for item in interactions:
                    pair_raw = str(item.get("pair", ""))
                    sev_raw  = str(item.get("severity", "Monitor"))
                    mech     = html.escape(str(item.get("mechanism", "")))
                    rec      = html.escape(str(item.get("recommendation", "")))
                    if " + " in pair_raw:
                        parts_pair = pair_raw.split(" + ", 1)
                        pair_html = (
                            "<span class=’cd-ix-pair’>" + html.escape(parts_pair[0].strip()) + "</span>"
                            "<span class=’cd-ix-arrow’>&nbsp;↔&nbsp;</span>"
                            "<span class=’cd-ix-pair’>" + html.escape(parts_pair[1].strip()) + "</span>"
                        )
                    else:
                        pair_html = "<span class=’cd-ix-pair’>" + html.escape(pair_raw) + "</span>"
                    sev_lower = sev_raw.lower()
                    sev_cls = (
                        "cd-ix-sev--critical" if "critical" in sev_lower
                        else "cd-ix-sev--major" if "major" in sev_lower
                        else "cd-ix-sev--moderate" if "moderate" in sev_lower
                        else "cd-ix-sev--monitor"
                    )
                    sev_html  = f"<span class=’cd-ix-sev {sev_cls}’>{html.escape(sev_raw)}</span>"
                    mech_html = f"<div class=’cd-ix-mechanism’>⚙ {mech}</div>" if mech else ""
                    rec_html  = f"<div class=’cd-ix-rec’>💡 {rec}</div>" if rec else ""
                    cards.append(
                        f"<div class=’cd-ix-card’>"
                        f"<div class=’cd-ix-header’>{pair_html}{sev_html}</div>"
                        f"{mech_html}{rec_html}"
                        f"</div>"
                    )
                st.markdown("".join(cards), unsafe_allow_html=True)

    # ── 4. RAG Analysis — expanders per drug ──────────────────────────────────
    if rag_analysis.get("medication_analyses"):
        with st.container(border=True):
            render_panel_header("🔬", "RAG Analysis", "cd-panel-icon--blue")
            st.caption("AI-assisted medication review using the clinical knowledge base.")
            for analysis in rag_analysis["medication_analyses"]:
                drug_label = str(analysis.get("drug", "Medication"))
                raw_text   = str(analysis.get("analysis", "No analysis available."))
                raw_text   = re.sub(r"^```[^\n]*\n?", "", raw_text.strip())
                raw_text   = re.sub(r"\n?```$", "", raw_text.strip())
                sources    = analysis.get("sources", [])
                with st.expander(drug_label, expanded=False):
                    st.markdown(raw_text.strip())
                    if sources:
                        render_sublabel("Sources")
                        for s in sources:
                            st.caption("· " + str(s.get("source", "?")))


def render_export_tab(safety_summary: dict, rag_analysis: dict):
    hypo_risk = rag_analysis["hypoglycemia_risk"]

    patient_id   = str(safety_summary["patient_id"])
    review_date  = datetime.now().strftime("%Y-%m-%d %H:%M")
    age          = str(safety_summary["age"])
    gender       = str(safety_summary["gender"])
    risk_level   = str(hypo_risk["risk_level"])
    risk_score   = str(hypo_risk["risk_score"])
    red_flags    = ", ".join(rag_analysis["red_flags"]) if rag_analysis["red_flags"] else "None"
    concerns     = "\n".join("- " + c for c in safety_summary["primary_concerns"]) or "- None identified"
    actions      = "\n".join("- " + a for a in safety_summary["action_items"])

    med_lines = []
    for a in rag_analysis.get("medication_analyses", []):
        drug     = str(a.get("drug", "Medication"))
        raw      = str(a.get("analysis", "No analysis available."))
        raw      = re.sub(r"^```[^\n]*\n?", "", raw.strip())
        raw      = re.sub(r"\n?```$", "", raw.strip()).strip()
        med_lines.append(drug + "\n" + raw + "\n")
    med_analyses = "\n".join(med_lines) if med_lines else "RAG engine not available"

    note = (
        "CLINICAL REVIEW NOTE\n"
        "====================\n"
        "Patient:      " + patient_id + "\n"
        "Review date:  " + review_date + "\n"
        "Age / Gender: " + age + " / " + gender + "\n"
        "\n"
        "HYPOGLYCEMIA RISK: " + risk_level + " (score " + risk_score + ")\n"
        "Red flags: " + red_flags + "\n"
        "\n"
        "PRIMARY CONCERNS:\n" + concerns + "\n"
        "\n"
        "ACTION ITEMS:\n" + actions + "\n"
        "\n"
        "MEDICATION ANALYSES:\n" + med_analyses
    )

    filename = "clinical_note_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".txt"
    with st.container(border=True):
        render_panel_header("📄", "Export Note", "cd-panel-icon--blue")
        st.caption("Download a concise clinical note for the patient record.")
        st.download_button(
            label="⬇ Download clinical note (.txt)",
            data=note,
            file_name=filename,
            mime="text/plain",
            use_container_width=True,
            type="primary",
        )
    with st.expander("👁 Preview note", expanded=False):
        st.code(note, language="text")


def main():
    ui.inject_theme("clinician")
    inject_dashboard_styles()

    dashboard = ClinicianDashboard()
    submissions = dashboard.load_patient_submissions()

    # ── Sidebar: patient queue ─────────────────────────────────────────────────
    with st.sidebar:
        st.markdown("### Patient queue")
        if not submissions:
            st.info("No patient submissions found.")
            st.caption("Complete an intake in the Patient Portal to populate the queue.")
            render_banner()
            st.stop()

        record_count = len(submissions)
        plural = "s" if record_count != 1 else ""
        st.caption(str(record_count) + " record" + plural + " available")
        labels = [format_submission_label(sub) for sub in submissions]
        selected_label = st.selectbox("Select patient", labels, label_visibility="collapsed")
        st.markdown("---")
        st.caption("Most recent submissions appear first. Select a patient to load their full clinical review.")

    selected_patient = {format_submission_label(sub): sub for sub in submissions}[selected_label]

    # Cache RAG analysis per patient so switching patients doesn't re-run Ollama
    rag_cache_key = "rag_cache_" + selected_label
    if rag_cache_key not in st.session_state:
        with st.spinner("Generating AI medication analysis…"):
            st.session_state[rag_cache_key] = dashboard.analyze_patient_with_rag(selected_patient)
    rag_analysis = st.session_state[rag_cache_key]

    safety_summary = dashboard.create_safety_summary(selected_patient, rag_analysis)

    medications = get_effective_medications(selected_patient)

    # ── Banner ─────────────────────────────────────────────────────────────────
    render_banner()

    # ── Patient identity card + stat tiles ─────────────────────────────────────
    render_patient_card(safety_summary, medications)
    render_patient_stats(safety_summary, medications, rag_analysis.get("red_flags", []))

    # ── Tabs ──────────────────────────────────────────────────────────────────
    tab_meds, tab_history, tab_export = st.tabs(
        ["Medications & Safety", "Visit History", "Export Note"]
    )

    with tab_meds:
        render_medications_tab(selected_patient, rag_analysis)

    with tab_history:
        patient_id_for_history = selected_patient.get("patient_id") or selected_patient.get("ehr_record", {}).get("patient_id", "")
        render_visit_history_panel(patient_id_for_history, submissions, selected_patient.get("filename", ""))

    with tab_export:
        render_export_tab(safety_summary, rag_analysis)


if __name__ == "__main__":
    main()
