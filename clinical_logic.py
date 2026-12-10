"""Pure clinical-safety logic shared by the portals, the dashboard and the tests.

No Streamlit imports here, so everything in this file can be unit-tested.
Rule content is class-level clinical knowledge (FDA labels, AGS Beers
Criteria, ACB scale, published prescribing cascades); it is a screening aid
for clinician review, not a validated decision tool.
"""
from __future__ import annotations

import re

INTERACTION_RULES = [
    {
        "match_a": ("insulin",),
        "match_b": ("glipizide", "glyburide", "glimepiride", "sulfonylurea"),
        "severity": "Major",
        "mechanism": "Additive glucose-lowering effect.",
        "recommendation": "Review hypoglycemia history, meals, SMBG/CGM readings, and dose timing.",
    },
    {
        "match_a": ("insulin",),
        "match_b": ("semaglutide", "liraglutide", "dulaglutide", "exenatide", "glp 1"),
        "severity": "Moderate",
        "mechanism": "Improved glycemic control can reduce insulin requirement.",
        "recommendation": "Consider insulin dose review when GLP-1 therapy is started or escalated.",
    },
    {
        "match_a": ("insulin",),
        "match_b": ("empagliflozin", "dapagliflozin", "canagliflozin", "ertugliflozin", "sglt2"),
        "severity": "Moderate",
        "mechanism": "Volume depletion and illness can increase risk during intensive glucose-lowering therapy.",
        "recommendation": "Assess hydration, sick-day plan, renal status, and symptoms of ketoacidosis.",
    },
    {
        "match_a": ("metformin",),
        "match_b": ("furosemide", "hydrochlorothiazide", "bumetanide", "torsemide", "diuretic"),
        "severity": "Moderate",
        "mechanism": "Dehydration or renal function changes can increase metformin intolerance or lactic acidosis risk.",
        "recommendation": "Check renal function and counsel on holding metformin during acute dehydration or severe illness.",
    },
    {
        "match_a": ("metformin",),
        "match_b": ("iodinated contrast", "contrast"),
        "severity": "Major",
        "mechanism": "Contrast-associated kidney injury can increase metformin accumulation risk.",
        "recommendation": "Follow local contrast/metformin renal-function protocol.",
    },
    {
        "match_a": ("glipizide", "glyburide", "glimepiride", "sulfonylurea"),
        "match_b": ("sulfamethoxazole", "trimethoprim", "warfarin", "fluconazole", "ciprofloxacin"),
        "severity": "Major",
        "mechanism": "May increase sulfonylurea exposure or hypoglycemia risk.",
        "recommendation": "Review glucose logs and consider closer monitoring or temporary dose adjustment.",
    },
    # ── Common high-risk interactions in older adults (class-level) ──
    {
        "match_a": ("oxycodone", "hydrocodone", "morphine", "hydromorphone", "fentanyl", "codeine", "tramadol"),
        "match_b": ("lorazepam", "alprazolam", "diazepam", "clonazepam", "temazepam", "zolpidem", "eszopiclone",
                    "gabapentin", "pregabalin"),
        "severity": "Major",
        "mechanism": "Additive CNS and respiratory depression (FDA boxed warning for opioid + benzodiazepine; "
                     "warning for opioid + gabapentinoid).",
        "recommendation": "Avoid the combination where possible; use lowest doses, monitor sedation and breathing.",
    },
    {
        "match_a": ("lorazepam", "alprazolam", "diazepam", "clonazepam", "temazepam"),
        "match_b": ("zolpidem", "eszopiclone", "zaleplon", "diphenhydramine", "hydroxyzine"),
        "severity": "Moderate",
        "mechanism": "Additive sedation; raises fall and confusion risk in older adults.",
        "recommendation": "Review need for each sedative; taper where possible.",
    },
    {
        "match_a": ("oxybutynin", "tolterodine", "solifenacin", "darifenacin", "trospium"),
        "match_b": ("diphenhydramine", "hydroxyzine", "chlorpheniramine", "amitriptyline", "nortriptyline",
                    "doxepin", "imipramine", "paroxetine"),
        "severity": "Moderate",
        "mechanism": "Cumulative anticholinergic burden (confusion, constipation, urinary retention, falls).",
        "recommendation": "Calculate anticholinergic burden and deprescribe where possible.",
    },
    {
        "match_a": ("donepezil", "rivastigmine", "galantamine"),
        "match_b": ("oxybutynin", "tolterodine", "solifenacin", "diphenhydramine", "amitriptyline", "paroxetine"),
        "severity": "Moderate",
        "mechanism": "Opposing effects: anticholinergic drug counteracts the cholinesterase inhibitor.",
        "recommendation": "Avoid adding an anticholinergic to treat cholinesterase-inhibitor side effects.",
    },
    {
        "match_a": ("lisinopril", "enalapril", "ramipril", "benazepril", "captopril", "losartan", "valsartan",
                    "irbesartan", "olmesartan", "candesartan", "telmisartan"),
        "match_b": ("spironolactone", "eplerenone", "amiloride", "triamterene", "potassium", "trimethoprim"),
        "severity": "Major",
        "mechanism": "Additive potassium retention; risk of hyperkalemia, especially with reduced kidney function.",
        "recommendation": "Check potassium and creatinine; review need for potassium supplements.",
    },
    {
        "match_a": ("ibuprofen", "naproxen", "diclofenac", "meloxicam", "celecoxib", "ketorolac", "indomethacin"),
        "match_b": ("lisinopril", "enalapril", "ramipril", "benazepril", "captopril", "losartan", "valsartan",
                    "irbesartan", "olmesartan", "candesartan", "telmisartan", "furosemide", "hydrochlorothiazide",
                    "spironolactone", "bumetanide", "torsemide", "chlorthalidone"),
        "severity": "Major",
        "mechanism": "NSAID with ACE inhibitor/ARB and/or diuretic reduces kidney perfusion (\"triple whammy\" AKI).",
        "recommendation": "Avoid NSAIDs; if unavoidable, check creatinine and potassium within 1-2 weeks.",
    },
    {
        "match_a": ("warfarin",),
        "match_b": ("trimethoprim", "sulfamethoxazole", "fluconazole", "metronidazole", "amiodarone",
                    "ciprofloxacin", "clarithromycin", "erythromycin", "ibuprofen", "naproxen", "aspirin"),
        "severity": "Major",
        "mechanism": "Raises warfarin effect (CYP2C9/3A4 inhibition or protein-binding displacement) "
                     "or adds bleeding risk.",
        "recommendation": "Check INR within 3-5 days; consider a non-interacting alternative.",
    },
    {
        "match_a": ("digoxin",),
        "match_b": ("clarithromycin", "erythromycin", "amiodarone", "verapamil", "diltiazem", "dronedarone"),
        "severity": "Major",
        "mechanism": "P-glycoprotein inhibition raises digoxin levels (toxicity risk).",
        "recommendation": "Check digoxin level, potassium and renal function; reduce or hold digoxin.",
    },
    {
        "match_a": ("simvastatin", "lovastatin"),
        "match_b": ("diltiazem", "verapamil", "clarithromycin", "erythromycin", "amiodarone", "itraconazole",
                    "ketoconazole"),
        "severity": "Major",
        "mechanism": "CYP3A4 inhibition raises statin levels (myopathy and rhabdomyolysis risk).",
        "recommendation": "Use a lower dose or switch to a statin less dependent on CYP3A4.",
    },
    {
        "match_a": ("tramadol", "linezolid", "methylene blue"),
        "match_b": ("sertraline", "paroxetine", "fluoxetine", "citalopram", "escitalopram", "fluvoxamine",
                    "venlafaxine", "duloxetine"),
        "severity": "Major",
        "mechanism": "Additive serotonergic effect (serotonin syndrome risk).",
        "recommendation": "Avoid the combination; choose a non-serotonergic analgesic.",
    },
    {
        "match_a": ("sertraline", "paroxetine", "fluoxetine", "citalopram", "escitalopram", "fluvoxamine"),
        "match_b": ("hydrochlorothiazide", "chlorthalidone", "indapamide"),
        "severity": "Moderate",
        "mechanism": "SSRI (SIADH) plus thiazide sodium loss: hyponatremia risk in older adults.",
        "recommendation": "Check sodium after starting or increasing either drug.",
    },
    {
        "match_a": ("ciprofloxacin", "levofloxacin", "moxifloxacin", "ofloxacin"),
        "match_b": ("prednisone", "prednisolone", "methylprednisolone", "dexamethasone", "hydrocortisone"),
        "severity": "Major",
        "mechanism": "Fluoroquinolone plus corticosteroid raises tendinopathy and tendon-rupture risk.",
        "recommendation": "Avoid fluoroquinolones when alternatives exist; counsel on tendon pain.",
    },
    {
        "match_a": ("metoclopramide",),
        "match_b": ("prochlorperazine", "promethazine", "haloperidol"),
        "severity": "Moderate",
        "mechanism": "Additive dopamine blockade (parkinsonism, akathisia).",
        "recommendation": "Use one antiemetic; reassess the indication.",
    },
    {
        "match_a": ("metoprolol", "carvedilol", "atenolol", "bisoprolol", "propranolol"),
        "match_b": ("insulin", "glipizide", "glyburide", "glimepiride"),
        "severity": "Moderate",
        "mechanism": "Beta-blockers can mask warning signs of hypoglycemia (tremor, palpitations).",
        "recommendation": "Counsel that sweating and confusion may be the only warning signs.",
    },
]


def _terms(name: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()) + " "


def pair_matches_rule(terms_a: str, terms_b: str, rule: dict) -> bool:
    a_first = any(t in terms_a for t in rule.get("match_a", ())) and any(t in terms_b for t in rule.get("match_b", ()))
    b_first = any(t in terms_b for t in rule.get("match_a", ())) and any(t in terms_a for t in rule.get("match_b", ()))
    return a_first or b_first


def find_interactions(med_names: list[str]) -> list[dict]:
    """Rule-based drug-drug interactions for a medication list (one hit per pair and rule)."""
    names = [m for m in (str(x).strip() for x in med_names) if m]
    hits, seen = [], set()
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            for rule in INTERACTION_RULES:
                if pair_matches_rule(_terms(left), _terms(right), rule):
                    key = (left.lower(), right.lower(), rule["mechanism"])
                    if key in seen:
                        continue
                    seen.add(key)
                    hits.append({"pair": f"{left} + {right}", "severity": rule["severity"],
                                 "mechanism": rule["mechanism"], "recommendation": rule["recommendation"]})
    order = {"Major": 0, "Moderate": 1, "Minor": 2}
    return sorted(hits, key=lambda h: order.get(h["severity"], 3))


# ── Anticholinergic burden (approximate ACB scale, Boustani et al. 2008) ──────
ACB_SCORES: dict[str, int] = {
    # score 3
    "amitriptyline": 3, "nortriptyline": 3, "imipramine": 3, "doxepin": 3, "clomipramine": 3,
    "oxybutynin": 3, "tolterodine": 3, "solifenacin": 3, "darifenacin": 3, "trospium": 3,
    "diphenhydramine": 3, "hydroxyzine": 3, "chlorpheniramine": 3, "promethazine": 3,
    "paroxetine": 3, "olanzapine": 3, "quetiapine": 3, "benztropine": 3, "scopolamine": 3,
    # score 2
    "cyclobenzaprine": 2, "carbamazepine": 2,
    # score 1
    "furosemide": 1, "metoprolol": 1, "atenolol": 1, "captopril": 1, "digoxin": 1, "warfarin": 1,
    "prednisone": 1, "alprazolam": 1, "codeine": 1, "trazodone": 1, "haloperidol": 1,
}


def anticholinergic_burden(med_names: list[str]) -> dict:
    items = []
    for m in med_names:
        t = _terms(m)
        for drug, score in ACB_SCORES.items():
            if f" {drug} " in t:
                items.append((m, score)); break
    total = sum(s for _, s in items)
    return {"score": total, "items": items,
            "level": "HIGH" if total >= 3 else "MODERATE" if total >= 1 else "NONE",
            "note": "ACB >= 3 is linked to cognitive impairment, falls and mortality in older adults."}


# ── Sedative / CNS-depressant load ───────────────────────────────────────────
SEDATIVE_DRUGS = (
    "lorazepam", "alprazolam", "diazepam", "clonazepam", "temazepam", "zolpidem", "eszopiclone", "zaleplon",
    "oxycodone", "hydrocodone", "morphine", "hydromorphone", "fentanyl", "codeine", "tramadol",
    "gabapentin", "pregabalin", "diphenhydramine", "hydroxyzine", "amitriptyline", "nortriptyline", "doxepin",
    "trazodone", "mirtazapine", "quetiapine", "olanzapine", "haloperidol", "cyclobenzaprine", "baclofen",
    "tizanidine", "promethazine",
)


def sedative_load(med_names: list[str]) -> dict:
    hits = [m for m in med_names if any(f" {d} " in _terms(m) for d in SEDATIVE_DRUGS)]
    return {"count": len(hits), "drugs": hits,
            "level": "HIGH" if len(hits) >= 3 else "MODERATE" if len(hits) == 2 else "LOW" if hits else "NONE"}


# ── Possible prescribing cascades (drug B often started to treat an ADE of A) ─
PRESCRIBING_CASCADES = [
    (("amlodipine", "nifedipine", "felodipine"), ("furosemide", "bumetanide", "torsemide", "hydrochlorothiazide"),
     "Calcium-channel-blocker ankle edema treated with a diuretic"),
    (("donepezil", "rivastigmine", "galantamine"), ("oxybutynin", "tolterodine", "solifenacin", "trospium"),
     "Cholinesterase-inhibitor urinary urgency treated with an anticholinergic"),
    (("metoclopramide", "prochlorperazine", "haloperidol", "promethazine"),
     ("levodopa", "carbidopa", "benztropine", "ropinirole", "pramipexole"),
     "Drug-induced parkinsonism treated as Parkinson's disease"),
    (("lisinopril", "enalapril", "ramipril", "benazepril", "captopril"),
     ("benzonatate", "dextromethorphan", "codeine"), "ACE-inhibitor cough treated with a cough suppressant"),
    (("metformin",), ("gabapentin", "pregabalin", "duloxetine"),
     "Neuropathy treated without checking metformin-related vitamin B12 deficiency"),
    (("prednisone", "prednisolone", "methylprednisolone", "dexamethasone"), ("zolpidem", "eszopiclone", "trazodone"),
     "Steroid insomnia treated with a hypnotic"),
    (("hydrochlorothiazide", "chlorthalidone", "furosemide"), ("allopurinol", "colchicine", "febuxostat"),
     "Diuretic-induced gout treated with urate-lowering therapy"),
    (("amiodarone",), ("levothyroxine",), "Amiodarone-induced hypothyroidism treated with levothyroxine"),
    (("ibuprofen", "naproxen", "diclofenac", "meloxicam", "celecoxib"),
     ("amlodipine", "lisinopril", "losartan", "hydrochlorothiazide"),
     "NSAID-raised blood pressure treated with a new antihypertensive"),
]


def possible_cascades(med_names: list[str]) -> list[dict]:
    out = []
    terms = [(m, _terms(m)) for m in med_names]
    for index_drugs, cascade_drugs, label in PRESCRIBING_CASCADES:
        a = [m for m, t in terms if any(f" {d} " in t for d in index_drugs)]
        b = [m for m, t in terms if any(f" {d} " in t for d in cascade_drugs)]
        if a and b:
            out.append({"index_drugs": a, "added_drugs": b, "pattern": label})
    return out


# ── Hypoglycemia risk score (screening aid, not a validated model) ───────────
SECRETAGOGUES = ("glipizide", "glyburide", "glibenclamide", "glimepiride", "repaglinide", "nateglinide")
BETA_BLOCKERS = ("metoprolol", "carvedilol", "atenolol", "bisoprolol", "propranolol", "nebivolol")
INSULIN_TERMS = ("insulin", "humalog", "novolog", "lantus", "tresiba", "levemir", "toujeo", "basaglar",
                 "fiasp", "apidra", "afrezza", "admelog", "lyumjev")


def has_kidney_disease(conditions) -> bool:
    if isinstance(conditions, str):
        conditions = [conditions]
    text = " ".join(str(c).lower() for c in (conditions or []))
    return any(t in text for t in ("kidney", "ckd", "renal"))


def hypoglycemia_risk(med_names: list[str], age=None, conditions=(), hypo_frequency: str = "Never",
                      meal_regularity: str = "") -> dict:
    meds = [str(m).lower() for m in med_names]
    on_su = any(t in m for m in meds for t in SECRETAGOGUES)
    on_ins = any(t in m for m in meds for t in INSULIN_TERMS)
    parts = {"Medication": 0, "Age": 0, "History": 0, "Meals": 0, "Kidney": 0}
    factors = []
    if on_su:
        parts["Medication"] += 3; factors.append("Sulfonylurea use")
    if on_ins:
        parts["Medication"] += 3; factors.append("Insulin use")
    try:
        a = float(age)
    except (TypeError, ValueError):
        a = 0
    if a > 75:
        parts["Age"] += 2; factors.append(f"Age >75 ({a:g})")
    elif a > 65:
        parts["Age"] += 1; factors.append(f"Age >65 ({a:g})")
    if hypo_frequency in ("Often (weekly)", "Frequently (daily)"):
        parts["History"] += 2; factors.append(f"Frequent hypoglycemia ({hypo_frequency})")
    elif hypo_frequency == "Sometimes (monthly)":
        parts["History"] += 1; factors.append("Occasional hypoglycemia")
    if meal_regularity in ("Sometimes", "Often"):
        parts["Meals"] += 1; factors.append("Irregular meal timing")
    if has_kidney_disease(conditions):
        factors.append("Kidney disease (reduced clearance of sulfonylureas/insulin)")
        if on_su or on_ins:
            parts["Kidney"] += 2
    if any(t in m for m in meds for t in BETA_BLOCKERS):
        factors.append("Beta-blocker may mask hypoglycemia warning signs")
    score = sum(parts.values())
    return {"score": score, "level": "HIGH" if score >= 5 else "MODERATE" if score >= 3 else "LOW",
            "breakdown": parts, "factors": factors}


# ── Conditions from free-text clinical notes (simple keyword screen) ─────────
CONDITION_KEYWORDS = {
    "chronic kidney disease": ("ckd", "chronic kidney", "renal insufficiency", "renal impairment", "egfr"),
    "heart failure": ("heart failure", "chf", "hfref", "hfpef"),
    "dementia": ("dementia", "alzheimer", "neurocognitive"),
    "COPD": ("copd", "emphysema", "chronic bronchitis"),
    "osteoporosis": ("osteoporosis", "osteopenia"),
    "pregnancy": ("pregnan",),
    "hypoglycemia history": ("hypoglycemic episode", "hypoglycaemic episode", "low blood sugar"),
}


def conditions_from_text(*texts: str) -> list[str]:
    blob = " ".join(str(t or "").lower() for t in texts)
    return [cond for cond, keys in CONDITION_KEYWORDS.items() if any(k in blob for k in keys)]


def _patient_has_kidney_disease(patient_data) -> bool:
    conds = patient_data.get("conditions", []) or []
    if isinstance(conds, str):
        conds = [conds]
    text = " ".join(str(c).lower() for c in conds)
    return any(t in text for t in ("kidney", "ckd", "renal"))


def parse_rag_risk_level(analysis_text: str) -> str:
    """Read the 'Risk Level' line of a RAG answer. Returns LOW/MODERATE/HIGH or ''."""
    m = re.search(r"risk\s*level[^A-Za-z]{0,12}(LOW|MODERATE|HIGH)\b", str(analysis_text or ""),
                  flags=re.IGNORECASE)
    return m.group(1).upper() if m else ""


