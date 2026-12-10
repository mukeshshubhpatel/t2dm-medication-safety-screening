"""Shared ADE / SIDER lookup utilities — used by both the clinical dashboard and patient portal."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd
import streamlit as st

log = logging.getLogger(__name__)

# ── SIDER file locations & column schemas ─────────────────────────────────────

SIDER_SOURCE_ROOTS = [
    Path(__file__).with_name("sider"),
    Path(__file__).with_name("documents") / "sider",
]
SIDER_FILE_PATTERNS  = ("*.tsv", "*.csv", "*.txt")
SIDER_ALL_SE_COLUMNS = ["stitch_flat", "stitch_stereo", "umls_id_label", "meddra_type", "umls_id_meddra", "side_effect"]
SIDER_FREQ_COLUMNS   = [
    "stitch_flat", "stitch_stereo", "umls_id_label", "placebo",
    "frequency", "lower_frequency", "upper_frequency",
    "meddra_type", "umls_id_meddra", "side_effect",
]
ADE_DISPLAY_LIMIT = 10

ADE_SEVERITY_RANK = {"Low": 1, "Moderate": 2, "High": 3, "Critical": 4}
ADE_CRITICAL_TERMS = (
    "anaphylactic", "angioedema", "arrhythmia", "cardiac arrest", "coma",
    "diabetic ketoacidosis", "hepatic failure", "hypoglycaemic coma",
    "hypoglycemic coma", "kidney failure", "lactic acidosis", "myocardial infarction",
    "renal failure", "respiratory failure", "seizure", "shock",
    "stevens-johnson", "suicidal",
)
ADE_HIGH_TERMS = (
    "acute kidney injury", "bleeding", "bone fracture", "dehydration",
    "diabetic foot", "electrolyte", "gangrene", "heart failure",
    "hyperglycaemia", "hyperglycemia", "hypoglycaemia", "hypoglycemia",
    "ketoacidosis", "pancreatitis", "pneumonia", "renal impairment",
    "rhabdomyolysis", "syncope",
)
ADE_MODERATE_TERMS = (
    "abdominal pain", "confusion", "diarrhea", "diarrhoea", "dizziness",
    "edema", "fatigue", "infection", "nausea", "oedema", "rash", "vomiting", "weight",
)

# ── Rule-based fallback (covers common T2DM / comorbidity drugs) ──────────────

ADVERSE_EFFECT_RULES = [
    {
        "match": ("metformin",), "class_match": ("biguanide",),
        "label": "Metformin",
        "common":    ["Nausea", "Diarrhea", "Abdominal discomfort", "Decreased appetite"],
        "important": ["Vitamin B12 deficiency with long-term use", "Lactic acidosis risk in renal failure"],
    },
    {
        "match": ("novolog", "humalog", "apidra", "fiasp", "afrezza", "insulin aspart", "insulin lispro",
                  "insulin glulisine", "insulin glargine", "insulin detemir",
                  "insulin degludec", "basaglar", "lantus", "levemir", "tresiba",
                  "toujeo", "insulin"),
        "class_match": ("insulin",),
        "label": "Insulin",
        "common":    ["Hypoglycemia", "Weight gain", "Injection-site irritation"],
        "important": ["Severe hypoglycemia", "Hypokalemia", "Dosing errors can cause serious events"],
    },
    {
        "match": ("glipizide", "glyburide", "glibenclamide", "glimepiride"), "class_match": ("sulfonylure",),
        "label": "Sulfonylureas",
        "common":    ["Hypoglycemia", "Weight gain", "Nausea"],
        "important": ["Prolonged or severe hypoglycemia, especially in older adults"],
    },
    {
        "match": ("semaglutide", "liraglutide", "dulaglutide", "exenatide", "ozempic",
                  "victoza", "trulicity", "byetta"),
        "class_match": ("glp-1", "glucagon-like peptide"),
        "label": "GLP-1 receptor agonists",
        "common":    ["Nausea", "Vomiting", "Diarrhea", "Constipation"],
        "important": ["Pancreatitis warning symptoms", "Gallbladder disease", "Dehydration"],
    },
    {
        "match": ("empagliflozin", "dapagliflozin", "canagliflozin", "ertugliflozin",
                  "jardiance", "farxiga", "invokana"),
        "class_match": ("sglt2",),
        "label": "SGLT2 inhibitors",
        "common":    ["Increased urination", "Genital yeast infections", "Thirst"],
        "important": ["Volume depletion", "Euglycemic ketoacidosis", "Urinary tract infections"],
    },
    {
        "match": ("sitagliptin", "linagliptin", "alogliptin", "saxagliptin",
                  "januvia", "tradjenta", "nesina", "onglyza"),
        "class_match": ("dpp-4",),
        "label": "DPP-4 inhibitors",
        "common":    ["Headache", "Upper respiratory symptoms", "Mild GI upset"],
        "important": ["Pancreatitis warning symptoms", "Severe joint pain"],
    },
    {
        "match": ("pioglitazone", "actos"), "class_match": ("thiazolidinedione",),
        "label": "Pioglitazone",
        "common":    ["Weight gain", "Edema", "Fracture risk"],
        "important": ["Worsening heart failure", "Liver injury"],
    },
    {
        "match": ("levothyroxine", "synthroid", "levoxyl", "tirosint", "unithroid"),
        "class_match": ("thyroid",),
        "label": "Levothyroxine",
        "common":    ["Palpitations", "Weight loss", "Insomnia", "Tremors"],
        "important": ["Chest pain or rapid heart rate (overdose)", "Bone loss with long-term overuse"],
    },
    {
        "match": ("lisinopril", "enalapril", "ramipril", "benazepril", "captopril"),
        "class_match": ("ace inhibitor",),
        "label": "ACE inhibitors",
        "common":    ["Dry cough", "Dizziness", "Fatigue"],
        "important": ["Angioedema (swelling of face/throat)", "Hyperkalemia", "Kidney function changes"],
    },
    {
        "match": ("amlodipine", "norvasc", "nifedipine", "felodipine", "nicardipine"),
        "class_match": ("dihydropyridine",),
        "label": "Calcium channel blockers (dihydropyridine)",
        "common":    ["Ankle swelling", "Flushing", "Headache", "Dizziness"],
        "important": [],
    },
    {
        "match": ("diltiazem", "verapamil", "cardizem"),
        "class_match": ("non-dihydropyridine",),
        "label": "Calcium channel blockers (non-dihydropyridine)",
        "common":    ["Constipation", "Dizziness", "Ankle swelling"],
        "important": ["Slow heart rate", "Worsening heart failure"],
    },
    {
        "match": ("atorvastatin", "rosuvastatin", "simvastatin", "pravastatin",
                  "lovastatin", "lipitor", "crestor", "zocor"),
        "class_match": ("statin",),
        "label": "Statins",
        "common":    ["Muscle aches", "Headache", "Nausea", "Joint pain", "Myopathy"],
        "important": ["Rhabdomyolysis (severe muscle breakdown)", "Liver enzyme elevation"],
    },
    {
        "match": ("acarbose",), "class_match": ("alpha-glucosidase",),
        "label": "Acarbose",
        "common":    ["Flatulence", "Bloating", "Diarrhea"],
        "important": ["Elevated liver enzymes", "Hypoglycemia when combined with other agents"],
    },
    {
        "match": ("glucagon", "baqsimi", "gvoke"), "class_match": ("glucagon",),
        "label": "Glucagon rescue therapy",
        "common":    ["Nausea", "Vomiting", "Headache"],
        "important": [],
    },
    {
        "match": ("aspirin",), "class_match": ("salicylate", "nsaid"),
        "label": "Aspirin",
        "common":    ["Stomach upset", "Easy bruising"],
        "important": ["Stomach bleeding (black or bloody stools)", "Unusual bleeding that won't stop"],
    },
    {
        "match": ("tramadol", "ultram"), "class_match": (),
        "label": "Tramadol",
        "common":    ["Nausea", "Dizziness", "Constipation", "Drowsiness"],
        "important": ["Serotonin syndrome when combined with antidepressants",
                      "Severe drowsiness affecting breathing", "Falls or unsteadiness"],
    },
    {
        "match": ("fluoxetine", "prozac", "sertraline", "zoloft", "paroxetine", "paxil",
                  "citalopram", "celexa", "escitalopram", "lexapro", "fluvoxamine"),
        "class_match": ("ssri",),
        "label": "SSRIs",
        "common":    ["Nausea", "Trouble sleeping", "Feeling nervous or restless", "Diarrhea"],
        "important": ["Serious mood changes or thoughts of harming yourself",
                      "Low sodium (confusion, nausea, falls)",
                      "Serotonin syndrome when combined with other serotonergic drugs",
                      "Falls or unsteadiness"],
    },
    {
        "match": ("hydrochlorothiazide", "hctz", "chlorthalidone", "indapamide"), "class_match": ("thiazide",),
        "label": "Thiazide diuretics",
        "common":    ["Increased urination", "Dizziness", "Muscle cramps"],
        "important": ["Signs of low sodium or potassium (confusion, severe weakness)",
                      "Gout flare (sudden joint pain, often in the big toe)"],
    },
    {
        "match": ("gabapentin", "neurontin", "pregabalin", "lyrica"), "class_match": ("gabapentinoid",),
        "label": "Gabapentin",
        "common":    ["Drowsiness", "Dizziness", "Swelling in hands or feet"],
        "important": ["Severe drowsiness affecting breathing", "Falls or unsteadiness", "Mood or behavior changes"],
    },

    # ── High-risk drug classes in older adults (AGS Beers Criteria classes,
    #    FDA label boxed/major warnings). Class-level, not case-specific. ──
    {
        "match": ("lorazepam", "alprazolam", "diazepam", "clonazepam", "temazepam", "ativan", "xanax", "valium"),
        "class_match": ("benzodiazepine",), "label": "Benzodiazepines",
        "common":    ["Drowsiness", "Dizziness"],
        "important": ["Falls or unsteadiness", "Confusion or memory problems",
                      "Severe drowsiness affecting breathing (especially with opioids)"],
    },
    {
        "match": ("zolpidem", "eszopiclone", "zaleplon", "ambien", "lunesta"),
        "class_match": ("hypnotic",), "label": "Sleep medicines (Z-drugs)",
        "common":    ["Drowsiness", "Dizziness"],
        "important": ["Falls or unsteadiness", "Confusion or memory problems"],
    },
    {
        "match": ("oxybutynin", "tolterodine", "solifenacin", "darifenacin", "trospium", "ditropan"),
        "class_match": ("antimuscarinic",), "label": "Bladder antimuscarinics",
        "common":    ["Dry mouth", "Constipation"],
        "important": ["Confusion or memory problems", "Falls or unsteadiness"],
    },
    {
        "match": ("diphenhydramine", "hydroxyzine", "chlorpheniramine", "doxylamine", "benadryl"),
        "class_match": ("first-generation antihistamine",), "label": "Sedating antihistamines",
        "common":    ["Drowsiness", "Dry mouth", "Constipation"],
        "important": ["Confusion or memory problems", "Falls or unsteadiness"],
    },
    {
        "match": ("amitriptyline", "nortriptyline", "imipramine", "doxepin", "clomipramine"),
        "class_match": ("tricyclic",), "label": "Tricyclic antidepressants",
        "common":    ["Dry mouth", "Constipation", "Drowsiness", "Dizziness"],
        "important": ["Confusion or memory problems", "Falls or unsteadiness", "Palpitations"],
    },
    {
        "match": ("oxycodone", "hydrocodone", "morphine", "hydromorphone", "fentanyl", "codeine",
                  "oxycontin", "percocet", "norco"),
        "class_match": ("opioid",), "label": "Opioids",
        "common":    ["Constipation", "Drowsiness", "Nausea", "Dizziness"],
        "important": ["Severe drowsiness affecting breathing", "Falls or unsteadiness",
                      "Confusion or memory problems"],
    },
    {
        "match": ("ibuprofen", "naproxen", "diclofenac", "meloxicam", "celecoxib", "ketorolac",
                  "indomethacin", "advil", "motrin", "aleve", "nsaid"),
        "class_match": ("nsaid",), "label": "NSAIDs",
        "common":    ["Stomach upset", "Ankle swelling"],
        "important": ["Stomach bleeding (black or bloody stools)", "Kidney injury",
                      "High potassium (hyperkalemia)", "Worsening heart failure"],
    },
    {
        "match": ("warfarin", "coumadin", "apixaban", "eliquis", "rivaroxaban", "xarelto",
                  "dabigatran", "edoxaban"),
        "class_match": ("anticoagulant",), "label": "Anticoagulants",
        "common":    ["Easy bruising"],
        "important": ["Unusual bleeding that won't stop", "Stomach bleeding (black or bloody stools)"],
    },
    {
        "match": ("digoxin", "lanoxin"), "class_match": ("cardiac glycoside",), "label": "Digoxin",
        "common":    ["Nausea", "Decreased appetite"],
        "important": ["Slow heart rate", "Vision changes (yellow or blurred vision)",
                      "Confusion or memory problems"],
    },
    {
        "match": ("omeprazole", "pantoprazole", "esomeprazole", "lansoprazole", "rabeprazole",
                  "prilosec", "nexium", "protonix"),
        "class_match": ("proton pump",), "label": "Proton pump inhibitors",
        "common":    ["Headache", "Diarrhea"],
        "important": ["Low magnesium with long-term use (muscle cramps, tremor, palpitations)",
                      "Vitamin B12 deficiency with long-term use",
                      "Bone loss with long-term use"],
    },
    {
        "match": ("furosemide", "bumetanide", "torsemide", "lasix"),
        "class_match": ("loop diuretic",), "label": "Loop diuretics",
        "common":    ["Increased urination", "Dizziness", "Muscle cramps"],
        "important": ["Dehydration", "Low sodium or potassium (confusion, severe weakness)",
                      "Kidney function changes", "Falls or unsteadiness"],
    },
    {
        "match": ("spironolactone", "eplerenone", "amiloride", "triamterene", "aldactone"),
        "class_match": ("potassium-sparing",), "label": "Potassium-sparing diuretics",
        "common":    ["Dizziness", "Increased urination"],
        "important": ["High potassium (hyperkalemia)", "Kidney function changes"],
    },
    {
        "match": ("losartan", "valsartan", "irbesartan", "olmesartan", "candesartan", "telmisartan"),
        "class_match": ("angiotensin receptor",), "label": "ARBs",
        "common":    ["Dizziness", "Fatigue"],
        "important": ["Hyperkalemia", "Kidney function changes"],
    },
    {
        "match": ("metoprolol", "carvedilol", "atenolol", "bisoprolol", "propranolol", "nebivolol"),
        "class_match": ("beta blocker", "beta-blocker"), "label": "Beta-blockers",
        "common":    ["Fatigue", "Dizziness"],
        "important": ["Slow heart rate"],
    },
    {
        "match": ("metoclopramide", "prochlorperazine", "promethazine", "haloperidol", "reglan", "compazine"),
        "class_match": ("dopamine antagonist",), "label": "Dopamine-blocking antiemetics/antipsychotics",
        "common":    ["Drowsiness", "Feeling nervous or restless"],
        "important": ["Tremor, stiffness or slow movement (parkinsonism)", "Falls or unsteadiness"],
    },
    {
        "match": ("donepezil", "rivastigmine", "galantamine", "aricept"),
        "class_match": ("cholinesterase inhibitor",), "label": "Cholinesterase inhibitors",
        "common":    ["Nausea", "Diarrhea", "Trouble sleeping"],
        "important": ["Urinary urgency or incontinence", "Slow heart rate"],
    },
    {
        "match": ("prednisone", "prednisolone", "methylprednisolone", "dexamethasone", "hydrocortisone"),
        "class_match": ("corticosteroid",), "label": "Corticosteroids (oral)",
        "common":    ["Trouble sleeping", "Feeling nervous or restless", "Weight gain"],
        "important": ["High blood sugar (hyperglycemia)", "Mood or behavior changes",
                      "Bone loss with long-term use", "Tendon pain or rupture (with fluoroquinolones)"],
    },
    {
        "match": ("ciprofloxacin", "levofloxacin", "moxifloxacin", "ofloxacin", "cipro", "levaquin"),
        "class_match": ("fluoroquinolone",), "label": "Fluoroquinolones",
        "common":    ["Nausea", "Diarrhea", "Dizziness"],
        "important": ["Tendon pain or rupture", "Numbness or tingling (nerve damage)",
                      "Confusion or memory problems"],
    },
    {
        "match": ("clarithromycin", "erythromycin", "azithromycin"),
        "class_match": ("macrolide",), "label": "Macrolide antibiotics",
        "common":    ["Nausea", "Diarrhea", "Abdominal discomfort"],
        "important": [],
    },
    {
        "match": ("trimethoprim", "sulfamethoxazole", "bactrim", "septra"),
        "class_match": ("sulfonamide",), "label": "Trimethoprim-sulfamethoxazole",
        "common":    ["Nausea"],
        "important": ["High potassium (hyperkalemia)", "Unusual bleeding when taken with warfarin"],
    },
    {
        "match": ("amiodarone", "pacerone", "cordarone"), "class_match": ("antiarrhythmic",),
        "label": "Amiodarone",
        "common":    ["Nausea", "Tremor"],
        "important": ["Lung damage (new cough or shortness of breath)", "Slow heart rate",
                      "Liver injury", "Vision changes"],
    },
    {
        "match": ("nitrofurantoin", "macrobid", "macrodantin"), "class_match": (),
        "label": "Nitrofurantoin",
        "common":    ["Nausea", "Headache"],
        "important": ["Lung damage (new cough or shortness of breath)",
                      "Numbness or tingling (nerve damage)", "Liver injury"],
    },
    {
        "match": ("tamsulosin", "doxazosin", "terazosin", "prazosin", "alfuzosin", "flomax"),
        "class_match": ("alpha blocker", "alpha-blocker"), "label": "Alpha-blockers",
        "common":    ["Dizziness"],
        "important": ["Falls or unsteadiness"],
    },
    {
        "match": ("tiotropium", "ipratropium", "umeclidinium", "spiriva"),
        "class_match": ("inhaled anticholinergic",), "label": "Inhaled anticholinergics",
        "common":    ["Dry mouth", "Constipation"],
        "important": [],
    },
    {
        "match": ("alendronate", "risedronate", "ibandronate", "fosamax"),
        "class_match": ("bisphosphonate",), "label": "Bisphosphonates",
        "common":    ["Stomach upset", "Muscle aches"],
        "important": [],
    },
    {
        "match": ("acetaminophen", "paracetamol", "tylenol"), "class_match": (),
        "label": "Acetaminophen",
        "common":    [],
        "important": ["Liver injury at high doses"],
    },
    # keep last: plain "potassium" also appears in salt names like "losartan potassium"
    {
        "match": ("potassium chloride", "klor-con", "k-dur", "potassium"),
        "class_match": ("potassium supplement",), "label": "Potassium supplements",
        "common":    ["Stomach upset"],
        "important": ["High potassium (hyperkalemia)"],
    },
]


# ── String normalization ───────────────────────────────────────────────────────

def normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def normalize_compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower()).strip()


def _find_column(columns: list[str], hints: tuple[str, ...]) -> str | None:
    for column in columns:
        if any(hint in normalize_compact(column) for hint in hints):
            return column
    return None


def _split_multi_value(value: str) -> list[str]:
    return [p.strip() for p in re.split(r"[|;/]", str(value or "")) if p.strip()]


# ── ADE severity scoring ──────────────────────────────────────────────────────

def parse_frequency_value(value: str) -> float:
    text = str(value or "").strip().lower()
    if not text:
        return 0.0
    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return 0.0
    number = float(m.group(0))
    if "%" in text:
        return number / 100
    return number if number <= 1 else number / 100


def infer_ade_severity(side_effect: str, frequency: str = "", preset: str = "") -> str:
    p = str(preset or "").strip().lower()
    if p in {"critical", "high", "moderate", "low"}:
        return p.title()
    if p == "important":
        return "High"
    normalized = normalize_text(side_effect)
    if any(t in normalized for t in ADE_CRITICAL_TERMS):
        return "Critical"
    if any(t in normalized for t in ADE_HIGH_TERMS):
        return "High"
    if any(t in normalized for t in ADE_MODERATE_TERMS):
        return "Moderate"
    if parse_frequency_value(frequency) >= 0.10:
        return "Moderate"
    return "Low"


def ade_sort_key(effect: dict) -> tuple:
    sev = infer_ade_severity(
        effect.get("side_effect", ""),
        effect.get("frequency", ""),
        effect.get("severity", ""),
    )
    meddra_rank = 1 if str(effect.get("meddra_type", "")).upper() == "PT" else 0
    return (
        ADE_SEVERITY_RANK.get(sev, 0),
        parse_frequency_value(effect.get("frequency", "")),
        meddra_rank,
        str(effect.get("side_effect", "")).lower(),
    )


def select_major_ades(effects: list[dict], limit: int = ADE_DISPLAY_LIMIT) -> list[dict]:
    deduped: list[dict] = []
    seen: set[str] = set()
    for effect in sorted(effects, key=ade_sort_key, reverse=True):
        se  = str(effect.get("side_effect", "")).strip()
        key = normalize_compact(se)
        if not key or key in seen:
            continue
        enriched = dict(effect)
        enriched["severity"] = infer_ade_severity(se, effect.get("frequency", ""), effect.get("severity", ""))
        deduped.append(enriched)
        seen.add(key)
        if len(deduped) >= limit:
            break
    return deduped


# ── SIDER index loader ────────────────────────────────────────────────────────

@st.cache_data(show_spinner=False, ttl=24 * 60 * 60)
def load_sider_index() -> dict:
    index: dict[str, list[dict]] = defaultdict(list)
    stitch_to_drugs: dict[str, set[str]] = defaultdict(set)
    pending_effect_rows: list[tuple] = []
    alias_map: dict[str, set[str]] = defaultdict(set)
    files_seen: list[str] = []

    data_files: list[Path] = []
    for root in SIDER_SOURCE_ROOTS:
        if not root.exists():
            continue
        for pattern in SIDER_FILE_PATTERNS:
            data_files.extend(root.rglob(pattern))

    for path in sorted(
        {item.resolve() for item in data_files if item.is_file() and not item.name.endswith(".crdownload")}
    ):
        files_seen.append(path.name)
        lower_name = path.name.lower()
        try:
            if lower_name in {"drug_names.tsv", "drug_atc.tsv"}:
                df = pd.read_csv(path, sep="\t", header=None, names=["cid", "value"], dtype=str).fillna("")
            elif lower_name in {"meddra_all_se.tsv", "meddra_freq.tsv"}:
                df = pd.DataFrame()   # read below with a fixed schema (no slow delimiter sniffing)
            else:
                df = pd.read_csv(path, sep=None, engine="python", dtype=str).fillna("")
        except Exception as exc:
            log.warning("SIDER: could not read %s: %s", path.name, exc)
            continue

        columns = list(df.columns)

        if lower_name == "drug_names.tsv":
            for _, row in df.iterrows():
                cid, name = str(row.get("cid", "")).strip(), str(row.get("value", "")).strip()
                if cid and name:
                    alias_map[cid].add(name)
            continue

        if lower_name == "drug_atc.tsv":
            for _, row in df.iterrows():
                cid, atc = str(row.get("cid", "")).strip(), str(row.get("value", "")).strip()
                if cid and atc:
                    alias_map[cid].add(atc)
            continue

        if lower_name in {"meddra_all_se.tsv", "meddra_freq.tsv"}:
            # Vectorised: the row-by-row version took ~3 minutes on these files.
            names = SIDER_FREQ_COLUMNS if lower_name == "meddra_freq.tsv" else SIDER_ALL_SE_COLUMNS
            try:
                df = pd.read_csv(path, sep="\t", header=None, names=names, dtype=str).fillna("")
            except Exception as exc:
                log.warning("SIDER: could not read %s: %s", path.name, exc)
                continue
            if "frequency" not in df.columns:
                df["frequency"] = ""
            df = df[df["side_effect"].str.strip() != ""]
            long = pd.concat([
                df[["stitch_flat", "side_effect", "frequency", "meddra_type"]].rename(columns={"stitch_flat": "sid"}),
                df[["stitch_stereo", "side_effect", "frequency", "meddra_type"]].rename(columns={"stitch_stereo": "sid"}),
            ])
            long = long[long["sid"].isin(alias_map.keys())]
            long = long.sort_values("frequency", ascending=False).drop_duplicates(subset=["sid", "side_effect"])
            for sid, effect, freq, mtype in long.itertuples(index=False, name=None):
                for drug_name in alias_map.get(sid, ()):
                    key = normalize_compact(drug_name)
                    if key:
                        index[key].append({
                            "drug_name": drug_name, "side_effect": effect.strip(), "frequency": freq.strip(),
                            "meddra_type": mtype.strip(), "source_file": path.name, "stitch_id": sid,
                        })
            continue
            for _, row in df.iterrows():
                effect = str(row.get("side_effect", "")).strip()
                if not effect:
                    continue
                freq = str(row.get("frequency", "")).strip()
                stitch_ids = {
                    str(row.get("stitch_flat", "")).strip(),
                    str(row.get("stitch_stereo", "")).strip(),
                }
                for sid in stitch_ids:
                    if not sid:
                        continue
                    for drug_name in alias_map.get(sid, set()):
                        key = normalize_compact(drug_name)
                        if key:
                            index[key].append({
                                "drug_name": drug_name, "side_effect": effect,
                                "frequency": freq,
                                "meddra_type": str(row.get("meddra_type", "")).strip(),
                                "source_file": path.name, "stitch_id": sid,
                            })
            continue

        drug_col   = _find_column(columns, ("drugname", "drug", "medication", "name"))
        effect_col = _find_column(columns, ("sideeffect", "adverseeffect", "adverseevent", "reaction", "meddraconceptname", "event"))
        stitch_col = _find_column(columns, ("stitch", "stitchid", "stitchflat"))
        freq_col   = _find_column(columns, ("freq", "frequency"))
        cid_col    = _find_column(columns, ("cid", "conceptid", "drugid"))
        atc_col    = _find_column(columns, ("atc",))

        if drug_col and effect_col:
            for _, row in df.iterrows():
                effect = str(row.get(effect_col, "")).strip()
                if not effect:
                    continue
                freq = str(row.get(freq_col, "")).strip() if freq_col else ""
                for dname in _split_multi_value(row.get(drug_col, "")):
                    key = normalize_compact(dname)
                    if key:
                        index[key].append({
                            "drug_name": dname, "side_effect": effect, "frequency": freq,
                            "meddra_type": str(row.get("meddra_type", "")).strip() if "meddra_type" in row else "",
                            "source_file": path.name,
                        })
        elif drug_col and cid_col and not effect_col:
            for _, row in df.iterrows():
                cid = str(row.get(cid_col, "")).strip()
                if cid:
                    for dname in _split_multi_value(row.get(drug_col, "")):
                        alias_map[cid].add(dname)
        elif drug_col and atc_col and not effect_col:
            for _, row in df.iterrows():
                atc = str(row.get(atc_col, "")).strip()
                if atc:
                    for dname in _split_multi_value(row.get(drug_col, "")):
                        alias_map[atc].add(dname)
        elif stitch_col and drug_col and not effect_col:
            for _, row in df.iterrows():
                sid = str(row.get(stitch_col, "")).strip()
                if sid:
                    for dname in _split_multi_value(row.get(drug_col, "")):
                        stitch_to_drugs[sid].add(dname)
        elif stitch_col and effect_col:
            for _, row in df.iterrows():
                sid    = str(row.get(stitch_col, "")).strip()
                effect = str(row.get(effect_col, "")).strip()
                if sid and effect:
                    freq = str(row.get(freq_col, "")).strip() if freq_col else ""
                    pending_effect_rows.append((sid, effect, freq, path.name))

    for sid, effect, freq, source_file in pending_effect_rows:
        for dname in stitch_to_drugs.get(sid, set()):
            key = normalize_compact(dname)
            if key:
                index[key].append({
                    "drug_name": dname, "side_effect": effect,
                    "frequency": freq, "source_file": source_file, "stitch_id": sid,
                })

    deduped: dict[str, list[dict]] = {}
    for key, records in index.items():
        seen: set[tuple] = set()
        clean: list[dict] = []
        for rec in records:
            token = (normalize_compact(rec.get("drug_name", "")), normalize_compact(rec.get("side_effect", "")))
            if token not in seen:
                seen.add(token)
                clean.append(rec)
        deduped[key] = clean

    return {"index": deduped, "aliases": {k: sorted(v) for k, v in alias_map.items()}, "files": files_seen}


SIDER_SYNONYMS = {
    "glyburide": "glibenclamide", "levothyroxine": "thyroxine", "acetaminophen": "paracetamol",
    "escitalopram": "citalopram", "albuterol": "salbutamol",
}


def lookup_sider_ades(drug_name: str, canonical_name: str = "", aliases: list[str] | None = None) -> list[dict]:
    syn = SIDER_SYNONYMS.get(normalize_text(drug_name))
    if syn:
        aliases = list(aliases or []) + [syn]
    sider     = load_sider_index()
    index     = sider.get("index", {})
    alias_map = sider.get("aliases", {})

    candidates = [drug_name, canonical_name]
    if aliases:
        candidates.extend(aliases)
    for candidate in list(candidates):
        nc = normalize_compact(candidate)
        if nc in alias_map:
            candidates.extend(alias_map[nc])

    collected: list[dict] = []
    seen: set[tuple] = set()

    def _add(records: list[dict]):
        for r in records:
            token = (normalize_compact(r.get("drug_name", "")), normalize_compact(r.get("side_effect", "")))
            if token not in seen:
                seen.add(token)
                collected.append(r)

    for candidate in candidates:
        nc = normalize_compact(candidate)
        if nc and nc in index:
            _add(index[nc])

    if not collected:
        for candidate in candidates:
            nc = normalize_compact(candidate)
            if len(nc) < 5:
                continue
            for key, records in index.items():
                if len(key) >= 5 and (nc in key or key in nc):
                    _add(records)

    return collected


# ── Plain-English ADE descriptions ───────────────────────────────────────────

_ADE_PLAIN_ENGLISH: dict[str, str] = {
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
    "dyspnoea": "Shortness of breath",
    "dyspnea": "Shortness of breath",
    "cough": "Persistent cough",
    "nasopharyngitis": "Common cold",
    "upper respiratory tract infection": "Cold or flu symptoms",
    "rhinitis": "Runny or stuffy nose",
    "bronchospasm": "Tightening of airways",
    "respiratory failure": "Lungs stop working properly",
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
    "pruritus": "Itching skin",
    "urticaria": "Itchy hives on skin",
    "rash": "Skin redness or bumps",
    "erythema": "Skin redness",
    "alopecia": "Hair loss",
    "angioedema": "Deep swelling under skin",
    "stevens-johnson syndrome": "Severe painful skin peeling",
    "hyperhidrosis": "Excessive sweating",
    "injection site reaction": "Skin irritation at injection site",
    "myalgia": "Muscle aches and pain",
    "arthralgia": "Joint pain",
    "myopathy": "Muscle weakness or damage",
    "rhabdomyolysis": "Severe muscle tissue breakdown",
    "back pain": "Lower or upper back pain",
    "muscle cramps": "Painful muscle tightening",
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
    "urinary tract infection": "Bladder or kidney infection",
    "genital infection": "Infection in genital area",
    "genital mycotic infection": "Fungal infection in genital area",
    "polyuria": "Urinating very frequently",
    "renal failure": "Kidneys stopping to work properly",
    "acute kidney injury": "Sudden kidney damage",
    "haematuria": "Blood in urine",
    "hematuria": "Blood in urine",
    "thrombocytopenia": "Low platelet count (bleeding risk)",
    "neutropenia": "Low white blood cells (infection risk)",
    "anaemia": "Low red blood cells (feels tired/weak)",
    "anemia": "Low red blood cells (feels tired/weak)",
    "hepatotoxicity": "Liver damage",
    "hepatitis": "Liver inflammation",
    "jaundice": "Yellowing of skin or eyes",
    "elevated liver enzymes": "Liver showing signs of stress",
    "blurred vision": "Difficulty seeing clearly",
    "visual impairment": "Worsened eyesight",
    "tinnitus": "Ringing in the ears",
    "palpitations": "Noticeable pounding heartbeat",
}


def plain_ade(side_effect: str) -> str:
    key = side_effect.strip().lower()
    if key in _ADE_PLAIN_ENGLISH:
        return _ADE_PLAIN_ENGLISH[key]
    best = ""
    for k in _ADE_PLAIN_ENGLISH:
        if (k in key or key in k) and len(k) > len(best):
            best = k
    return _ADE_PLAIN_ENGLISH.get(best, "")


# ── Rule-based fallback lookup ────────────────────────────────────────────────

def _match_rule(drug_name: str) -> dict | None:
    name_lower = drug_name.lower()
    for rule in ADVERSE_EFFECT_RULES:
        if any(token in name_lower for token in rule["match"]):
            return rule
    return None


def get_drug_class(drug_name: str) -> str:
    """Return the drug class label for a medication, e.g. 'Sulfonylureas'. Empty if unknown."""
    rule = _match_rule(drug_name)
    return rule["label"] if rule else ""


# ── Top-level convenience ─────────────────────────────────────────────────────

def get_top_ades(drug_name: str, limit: int = 5) -> list[dict]:
    """Return up to `limit` major ADEs for a drug.

    Uses the curated drug-class rule table first (clinically reviewed, same source
    as the survey); falls back to SIDER for drugs the rules do not cover.
    Each returned dict has keys: side_effect, severity, plain (plain-English description).
    """
    rule = _match_rule(drug_name)
    if rule:
        top = [{"side_effect": e, "severity": "Moderate"} for e in rule.get("common", [])] + \
              [{"side_effect": e, "severity": "High"} for e in rule.get("important", [])]
        top = top[:limit]
    else:
        top = select_major_ades(lookup_sider_ades(drug_name), limit=limit)

    for item in top:
        item["plain"] = plain_ade(item.get("side_effect", ""))

    return top
