"""
Case-based evaluation of the T2DM ADE questionnaire tool against 22
clinician-authored vignettes (reference standard = clinician's likely ADE).

Run from the project folder:   python evaluation/run_case_evaluation.py
Add --live to let symptom_curation call OpenAI for drugs not yet cached
(default: cache-only, nothing is written to symptom_curation_cache/).

Outputs (in evaluation/results/):
  case_results.csv      one row per vignette
  ranking_ablation.csv  Hit@K / MRR per ranking configuration
  questions.csv         every generated question with readability
  summary.json          all headline numbers
"""
from __future__ import annotations

import ast, json, re, sys, types, csv, argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT))

ap = argparse.ArgumentParser()
ap.add_argument("--live", action="store_true")
ap.add_argument("--no-sider", action="store_true")
ARGS = ap.parse_args()

# ── stub optional UI deps so the pure logic can run headless ───────────────────
try:
    import streamlit  # noqa
except Exception:
    st = types.ModuleType("streamlit")
    def _passthru(*a, **k):
        if a and callable(a[0]) and not k:
            return a[0]
        return lambda f: f
    st.cache_data = _passthru
    st.cache_resource = _passthru
    sys.modules["streamlit"] = st
try:
    import dotenv  # noqa
except Exception:
    d = types.ModuleType("dotenv"); d.load_dotenv = lambda *a, **k: None
    sys.modules["dotenv"] = d

import symptom_curation
import survey_engine
import ade_utils

CACHE_HITS: dict[str, bool] = {}
_orig_curated = symptom_curation.get_curated_symptoms
def _cache_only(drug_name: str) -> list[dict]:
    f = symptom_curation._cache_path(drug_name)
    CACHE_HITS[drug_name] = f.exists()
    if ARGS.live:
        return _orig_curated(drug_name)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []
survey_engine.get_curated_symptoms = _cache_only

# ── reference standard (editable; from the clinician's 22 vignettes) ───────────
# sym  = catalog modules whose question would catch the presenting complaint
# ade  = catalog modules that represent the clinician's ADE (or its hallmark sign)
# serious = clinician's ADE warrants prompt follow-up
CASES = [
 dict(id=1,  grp="O", age=82, sex="F", meds=["amlodipine","lisinopril","furosemide","zolpidem","lorazepam","sertraline","oxybutynin","acetaminophen"],
      complaint="unsteady, near falls", ade_label="Fall risk (sedatives, anticholinergic, BP drugs)",
      culprits=["zolpidem","lorazepam","oxybutynin","sertraline","furosemide","amlodipine","lisinopril"],
      sym={"dizziness"}, ade={"dizziness","drowsiness","severe_sedation"}, serious=True,
      sider=["dizziness","fall","balance disorder","somnolence"], ix=[("zolpidem","lorazepam")]),
 dict(id=2,  grp="D", age=78, sex="M", meds=["tamsulosin","oxybutynin","diphenhydramine","paroxetine","amitriptyline","gabapentin","metformin","lisinopril","atorvastatin"],
      complaint="memory decline, word-finding, constipation, dry mouth", ade_label="Anticholinergic burden",
      culprits=["oxybutynin","diphenhydramine","amitriptyline","paroxetine"],
      sym={"constipation"}, ade={"constipation"}, serious=True,
      sider=["constipation","dry mouth","memory impairment","amnesia","confusional state"], ix=[("oxybutynin","diphenhydramine")]),
 dict(id=3,  grp="T", age=75, sex="F", meds=["furosemide","spironolactone","lisinopril","metoprolol","empagliflozin","calcium/vitamin D","potassium"],
      complaint="fatigue, malaise, nausea, fall", ade_label="AKI + hyperkalemia (NSAID, K+, ACEi, diuretics, SGLT2i)",
      culprits=["lisinopril","potassium","spironolactone","furosemide","empagliflozin"],
      sym={"fatigue","nausea_vomiting"}, ade={"hyperkalemia","kidney_function_changes"}, serious=True,
      sider=["hyperkalaemia","renal failure","renal impairment"], ix=[("lisinopril","spironolactone"),("lisinopril","potassium")]),
 dict(id=4,  grp="O", age=79, sex="F", meds=["amlodipine","lisinopril","alendronate","omeprazole","escitalopram","calcium/vitamin D","aspirin"],
      complaint="ankle swelling", ade_label="Amlodipine edema", culprits=["amlodipine"],
      sym={"swelling"}, ade={"swelling"}, serious=False, sider=["oedema peripheral","oedema"], ix=[]),
 dict(id=5,  grp="D", age=68, sex="M", meds=["lisinopril","metformin","empagliflozin","atorvastatin","aspirin","amlodipine","hydrochlorothiazide","multivitamin"],
      complaint="dry throat tickle / cough", ade_label="ACE-inhibitor cough", culprits=["lisinopril"],
      sym={"dry_cough"}, ade={"dry_cough"}, serious=False, sider=["cough"], ix=[]),
 dict(id=6,  grp="T", age=80, sex="M", meds=["glyburide","insulin","metformin","lisinopril","metoprolol","aspirin","atorvastatin","furosemide","gabapentin","pantoprazole"],
      complaint="intermittent confusion, sweating, fall", ade_label="Hypoglycemia (SU + insulin, CKD; beta-blocker masking)",
      culprits=["glyburide","insulin"],
      sym={"hypoglycemia"}, ade={"hypoglycemia"}, serious=True, sider=["hypoglycaemia"], ix=[("insulin","glyburide")]),
 dict(id=7,  grp="O", age=73, sex="F", meds=["metoclopramide","prochlorperazine","escitalopram","amlodipine","hydrochlorothiazide","omeprazole","zolpidem","vitamin D","aspirin"],
      complaint="restless, hand tremor, slow movement", ade_label="Drug-induced parkinsonism / akathisia",
      culprits=["metoclopramide","prochlorperazine"],
      sym={"tremors","anxiety"}, ade={"tremors"}, serious=True,
      sider=["parkinsonism","extrapyramidal disorder","akathisia","tremor"], ix=[("metoclopramide","prochlorperazine")]),
 dict(id=8,  grp="O", age=81, sex="F", meds=["donepezil","amlodipine","acetaminophen"],
      complaint="urinary urgency, incontinence", ade_label="Cholinesterase-inhibitor urgency", culprits=["donepezil"],
      sym={"increased_urination"}, ade={"increased_urination"}, serious=False,
      sider=["urinary incontinence","micturition urgency","pollakiuria"], ix=[]),
 dict(id=9,  grp="O", age=77, sex="F", meds=["sertraline","hydrochlorothiazide","acetaminophen"],
      complaint="confusion, nausea, fall", ade_label="Hyponatremia (SSRI + thiazide)", culprits=["sertraline","hydrochlorothiazide"],
      sym={"nausea_vomiting","electrolyte_imbalance"}, ade={"electrolyte_imbalance"}, serious=True,
      sider=["hyponatraemia"], ix=[("sertraline","hydrochlorothiazide")]),
 dict(id=10, grp="O", age=84, sex="M", meds=["digoxin","furosemide","apixaban","carvedilol","clarithromycin"],
      complaint="nausea, poor appetite, yellow vision, slow pulse", ade_label="Digoxin toxicity", culprits=["digoxin","clarithromycin"],
      sym={"nausea_vomiting","decreased_appetite","slow_heart_rate"}, ade={"slow_heart_rate"}, serious=True,
      sider=["xanthopsia","bradycardia"], ix=[("digoxin","clarithromycin")]),
 dict(id=11, grp="O", age=76, sex="F", meds=["warfarin","metoprolol","lisinopril","trimethoprim-sulfamethoxazole"],
      complaint="large bruises, blood in urine", ade_label="Warfarin potentiation", culprits=["warfarin","trimethoprim-sulfamethoxazole"],
      sym={"bruising","gi_bleeding"}, ade={"bruising","gi_bleeding"}, serious=True,
      sider=["haemorrhage","haematuria"], ix=[("warfarin","trimethoprim-sulfamethoxazole")]),
 dict(id=12, grp="O", age=72, sex="M", meds=["simvastatin","diltiazem","aspirin","lisinopril"],
      complaint="diffuse muscle pain, weakness, dark urine", ade_label="Statin myopathy / rhabdomyolysis", culprits=["simvastatin","diltiazem"],
      sym={"muscle_joint_pain","myopathy","rhabdomyolysis"}, ade={"rhabdomyolysis","myopathy"}, serious=True,
      sider=["rhabdomyolysis","myopathy"], ix=[("simvastatin","diltiazem")]),
 dict(id=13, grp="T", age=79, sex="M", meds=["metformin","glipizide","lisinopril","atorvastatin"],
      complaint="foot numbness/tingling, unsteadiness", ade_label="Metformin B12 deficiency", culprits=["metformin"],
      sym={"vitamin_b12_deficiency","dizziness"}, ade={"vitamin_b12_deficiency"}, serious=True,
      sider=["vitamin b12 deficiency","neuropathy peripheral"], ix=[]),
 dict(id=14, grp="O", age=74, sex="F", meds=["omeprazole","alendronate","calcium"],
      complaint="muscle cramps, palpitations, tremor", ade_label="PPI hypomagnesemia", culprits=["omeprazole"],
      sym={"muscle_cramps","palpitations","tremors"}, ade={"electrolyte_imbalance","hypokalemia"}, serious=True,
      sider=["hypomagnesaemia"], ix=[]),
 dict(id=15, grp="O", age=80, sex="F", meds=["levothyroxine","lisinopril","calcium"],
      complaint="palpitations, weight loss, tremor, anxiety", ade_label="Iatrogenic thyrotoxicosis", culprits=["levothyroxine"],
      sym={"palpitations","weight_loss","tremors","anxiety"}, ade={"overdose_heart_symptoms","palpitations"}, serious=True,
      sider=["hyperthyroidism","palpitations","atrial fibrillation"], ix=[]),
 dict(id=16, grp="T", age=75, sex="M", meds=["prednisone","metformin","tiotropium","lisinopril"],
      complaint="insomnia, agitation, glucose 300s", ade_label="Steroid hyperglycemia + neuropsychiatric", culprits=["prednisone"],
      sym={"insomnia","anxiety","thirst","increased_urination"}, ade={"insomnia","anxiety"}, serious=True,
      sider=["hyperglycaemia","insomnia"], ix=[]),
 dict(id=17, grp="O", age=78, sex="F", meds=["sertraline","amlodipine","acetaminophen","tramadol"],
      complaint="agitation, sweating, diarrhea, twitching, fever", ade_label="Serotonin syndrome", culprits=["tramadol","sertraline"],
      sym={"anxiety","diarrhea"}, ade=set(), serious=True, sider=["serotonin syndrome"], ix=[("tramadol","sertraline")]),
 dict(id=18, grp="O", age=83, sex="M", meds=["oxycodone","gabapentin","lorazepam","tamsulosin"],
      complaint="hard to arouse, slow shallow breathing", ade_label="Opioid/gabapentinoid/benzo respiratory depression",
      culprits=["oxycodone","gabapentin","lorazepam"],
      sym={"severe_sedation","drowsiness"}, ade={"severe_sedation"}, serious=True,
      sider=["respiratory depression","somnolence"], ix=[("oxycodone","lorazepam"),("oxycodone","gabapentin")]),
 dict(id=19, grp="O", age=76, sex="F", meds=["losartan","hydrochlorothiazide","ibuprofen"],
      complaint="fatigue, low urine output", ade_label="AKI (NSAID + ARB + diuretic)", culprits=["ibuprofen","losartan","hydrochlorothiazide"],
      sym={"fatigue","kidney_function_changes","dehydration"}, ade={"kidney_function_changes"}, serious=True,
      sider=["renal failure acute","acute kidney injury","renal failure"], ix=[("ibuprofen","losartan")]),
 dict(id=20, grp="O", age=77, sex="M", meds=["amiodarone","metoprolol","apixaban","levothyroxine"],
      complaint="dry cough, exertional breathlessness", ade_label="Amiodarone pulmonary toxicity", culprits=["amiodarone"],
      sym={"dry_cough"}, ade={"dry_cough"}, serious=True,
      sider=["interstitial lung disease","pneumonitis","pulmonary toxicity"], ix=[]),
 dict(id=21, grp="O", age=85, sex="F", meds=["nitrofurantoin"],
      complaint="cough, shortness of breath, foot tingling", ade_label="Nitrofurantoin lung toxicity + neuropathy", culprits=["nitrofurantoin"],
      sym={"dry_cough","vitamin_b12_deficiency"}, ade={"dry_cough"}, serious=True,
      sider=["interstitial lung disease","pulmonary fibrosis","neuropathy peripheral"], ix=[]),
 dict(id=22, grp="O", age=71, sex="M", meds=["prednisone","ciprofloxacin"],
      complaint="sudden pain behind ankle", ade_label="Fluoroquinolone tendon rupture", culprits=["ciprofloxacin","prednisone"],
      sym={"muscle_joint_pain"}, ade=set(), serious=True, sider=["tendon rupture","tendonitis"], ix=[("ciprofloxacin","prednisone")]),
]

# ── ranking configurations ─────────────────────────────────────────────────────
URG = survey_engine._URGENCY_RANK
def severity(m):  # paper's fixed classifier mapped onto module tiers
    r = URG.get(m["key"])
    if m["tier"] == "serious":
        return 1.0 if r == 0 else 0.75
    return 0.5
def deployed_order(mods):
    serious = survey_engine.select_top_serious(mods, n=10_000)
    return serious + [m for m in mods if m["tier"] != "serious"]
def eq1(mods, a, b, override):
    mx = max((len(m["triggering_medications"]) for m in mods), default=1) or 1
    def P(m): return a * len(m["triggering_medications"]) / mx + b * severity(m)
    def key(m):
        urgent = 0 if (override and m["tier"] == "serious" and URG.get(m["key"]) == 0) else 1
        return (urgent, -P(m))
    return sorted(mods, key=key)
CONFIGS = {
    "Deployed (urgency list + med count)": deployed_order,
    "Eq.1 a=0.4 b=0.6, red-flag override": lambda m: eq1(m, 0.4, 0.6, True),
    "Eq.1 a=0.4 b=0.6, no override": lambda m: eq1(m, 0.4, 0.6, False),
    "Severity only": lambda m: eq1(m, 0.0, 1.0, False),
    "Association only": lambda m: eq1(m, 1.0, 0.0, False),
}

def rank_of(order, keys):
    for i, m in enumerate(order, 1):
        if m["key"] in keys:
            return i
    return None

# ── readability (Flesch-Kincaid grade, simple syllable heuristic) ──────────────
def syllables(w):
    w = w.lower().strip(".,?!;:'\"()")
    if not w: return 0
    s = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee")) and s > 1: s -= 1
    return max(1, s)
def fk_grade(text):
    words = re.findall(r"[A-Za-z']+", text)
    sents = max(1, len(re.findall(r"[.?!]", text)))
    if not words: return 0.0
    return 0.39 * len(words) / sents + 11.8 * sum(map(syllables, words)) / len(words) - 15.59

# ── interactions: the rule table in clinical_logic.py, read without importing it
def load_interaction_rules():
    src = (ROOT / "clinical_logic.py").read_text(encoding="utf-8")
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "INTERACTION_RULES":
            return ast.literal_eval(node.value)
    return []
IX_RULES = load_interaction_rules()
if not IX_RULES:
    raise SystemExit("No INTERACTION_RULES found in clinical_logic.py")
def detect_interactions(meds):
    found = []
    for i, a in enumerate(meds):
        for b in meds[i + 1:]:
            for r in IX_RULES:
                if (any(t in a for t in r["match_a"]) and any(t in b for t in r["match_b"])) or \
                   (any(t in b for t in r["match_a"]) and any(t in a for t in r["match_b"])):
                    found.append((a, b, r["severity"]))
    return found

# ── hypoglycemia score: same logic as ClinicianDashboard.risk_breakdown ────────
def hypo_score(meds, age):
    s = 0
    if any(x in m for m in meds for x in ("glipizide", "glyburide", "glimepiride")): s += 3
    if any("insulin" in m for m in meds): s += 3
    s += 2 if age > 75 else 1 if age > 65 else 0
    return s, ("HIGH" if s >= 5 else "MODERATE" if s >= 3 else "LOW")

# Fast vectorised reader of the same SIDER files ade_utils uses (sider/meddra_all_se.tsv
# + drug_names.tsv). ade_utils.load_sider_index iterates row by row (~3 min).
_SIDER = {}
def _fast_sider_load():
    import pandas as pd
    base = ROOT / "sider"
    names = pd.read_csv(base / "drug_names.tsv", sep="\t", header=None, names=["cid", "name"], dtype=str)
    se = pd.read_csv(base / "meddra_all_se.tsv", sep="\t", header=None, usecols=[0, 5], names=["cid", "se"], dtype=str)
    se["se"] = se["se"].str.lower()
    _SIDER["names"] = names.assign(name=names["name"].str.lower())
    _SIDER["se"] = se.groupby("cid")["se"].apply(set).to_dict()
def _fast_sider_effects(drug):
    d = drug.lower().strip()
    cids = _SIDER["names"].loc[_SIDER["names"]["name"] == d, "cid"].tolist()
    out = set()
    for c in cids:
        out |= _SIDER["se"].get(c, set())
    return out

def culprit_hit(mod_meds, culprits):
    mm = [x.lower() for x in mod_meds]
    return [c for c in culprits if any(c in m or m in c for m in mm)]

# ── run ─────────────────────────────────────────────────────────────────────────
def main():
    rows, qrows, abl = [], [], {c: [] for c in CONFIGS}
    rule_cov = {}
    sider_ok = None
    if not ARGS.no_sider:
        try:
            _fast_sider_load()
            sider_ok = True
        except Exception as e:
            print("SIDER load failed:", e); sider_ok = False

    for c in CASES:
        meds = [{"name": m, "dose": ""} for m in c["meds"]]
        runs = [survey_engine.generate_survey_modules(meds) for _ in range(3)]
        sig = [json.dumps([(m["key"], m["tier"], m["triggering_medications"]) for m in r]) for r in runs]
        identical = len(set(sig)) == 1
        mods = runs[0]
        keys = {m["key"] for m in mods}
        order = deployed_order(mods)
        shown = survey_engine.select_top_serious(mods, n=1)  # what Patient_survey_Sept26 shows
        shown_keys = [m["key"] for m in shown]

        for m in c["meds"]:
            rule_cov[m] = bool(survey_engine._match_drug_rule(m))

        r_ade = rank_of(order, c["ade"]) if c["ade"] else None
        r_sym = rank_of(order, c["sym"])
        ade_mods = [m for m in mods if m["key"] in c["ade"]]
        linked = sorted({x for m in ade_mods for x in culprit_hit(m["triggering_medications"], c["culprits"])})
        tier_ok = None
        if ade_mods:
            best = min(ade_mods, key=lambda m: order.index(m))
            tier_ok = (best["tier"] == "serious") == c["serious"] or (best["tier"] == "serious")

        sider_hit = None
        if sider_ok:
            hits = []
            for d in c["culprits"]:
                for part in re.split(r"[-/]", d):
                    eff = _fast_sider_effects(part)
                    if any(any(t in e for e in eff) for t in c["sider"]):
                        hits.append(part)
            sider_hit = sorted(set(hits))

        ix_found = detect_interactions(c["meds"])
        ix_expected = c["ix"]
        ix_hit = [p for p in ix_expected if any({p[0], p[1]} <= {a, b} or (p[0] in a and p[1] in b) or (p[0] in b and p[1] in a) for a, b, _ in ix_found)]
        hs, hl = hypo_score(c["meds"], c["age"])

        for name, fn in CONFIGS.items():
            abl[name].append((c, rank_of(fn(mods), c["ade"]) if c["ade"] else None))

        for m in mods:
            qrows.append(dict(case=c["id"], key=m["key"], tier=m["tier"], source="LLM cache" if m["key"].startswith("llm_") else "rule catalog",
                              question=m["question"], fk_grade=round(fk_grade(m["question"]), 1),
                              names_drug=any(d.split("/")[0].split("-")[0] in m["question"].lower() for d in c["meds"]),
                              triggering=";".join(m["triggering_medications"])))

        rows.append(dict(
            case=c["id"], group=c["grp"], n_meds=len(c["meds"]), complaint=c["complaint"], reference_ade=c["ade_label"],
            n_modules=len(mods), n_serious=sum(m["tier"] == "serious" for m in mods),
            ade_representable=bool(c["ade"]), ade_in_candidates=bool(c["ade"] & keys), ade_rank=r_ade,
            complaint_covered=bool(c["sym"] & keys), complaint_rank=r_sym,
            shown_to_patient=";".join(shown_keys), shown_matches_ade=bool(set(shown_keys) & c["ade"]),
            culprit_linked=";".join(linked), culprit_linked_any=bool(linked), tier_ok=tier_ok,
            sider_evidence=";".join(sider_hit) if sider_hit is not None else "not run",
            sider_evidence_found=bool(sider_hit) if sider_hit is not None else None,
            ix_expected=len(ix_expected), ix_detected=len(ix_hit), ix_rule_fired=";".join(f"{a}+{b}({s})" for a, b, s in ix_found),
            hypo_score=hs, hypo_level=hl,
            rules_matched=f"{sum(bool(survey_engine._match_drug_rule(m)) for m in c['meds'])}/{len(c['meds'])}",
            llm_cache_used=";".join(sorted(d for d in c["meds"] if CACHE_HITS.get(d))),
            identical_3_runs=identical))

    def agg(pairs, k=None):
        n = len(pairs)
        ranks = [r for _, r in pairs]
        out = {"n": n}
        for K in (1, 3, 5, 10):
            out[f"hit@{K}"] = sum(1 for r in ranks if r and r <= K)
        out["mrr"] = round(sum(1 / r for r in ranks if r) / n, 3) if n else 0
        return out
    with open(OUT / "ranking_ablation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["config", "subset", "n", "hit@1", "hit@3", "hit@5", "hit@10", "mrr"])
        abl_summary = {}
        for name, pairs in abl.items():
            for subset, sel in (("all", lambda c: True), ("T2DM-related (T+D)", lambda c: c["grp"] in "TD")):
                a = agg([p for p in pairs if sel(p[0])])
                abl_summary[f"{name} | {subset}"] = a
                w.writerow([name, subset, a["n"], a["hit@1"], a["hit@3"], a["hit@5"], a["hit@10"], a["mrr"]])

    for fname, data in (("case_results.csv", rows), ("questions.csv", qrows)):
        with open(OUT / fname, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0].keys())); w.writeheader(); w.writerows(data)

    uniq = sorted(rule_cov)
    grades = [q["fk_grade"] for q in qrows]
    seen_q = {}
    for q in qrows: seen_q[q["question"]] = q
    ug = sorted(q["fk_grade"] for q in seen_q.values())
    summary = dict(
        mode="live LLM curation" if ARGS.live else "cache-only LLM curation (uncached drugs use rule catalog only)",
        sider_loaded=sider_ok, rxnav="not reachable in evaluation environment",
        cases=len(rows),
        unique_medications=len(uniq), medications_with_rule=sum(rule_cov.values()),
        medications_without_rule=[m for m in uniq if not rule_cov[m]],
        ade_representable=sum(r["ade_representable"] for r in rows),
        ade_in_candidates=sum(r["ade_in_candidates"] for r in rows),
        complaint_covered=sum(r["complaint_covered"] for r in rows),
        shown_question_matches_ade=sum(r["shown_matches_ade"] for r in rows),
        culprit_linked=sum(r["culprit_linked_any"] for r in rows),
        sider_evidence_found=sum(bool(r["sider_evidence_found"]) for r in rows) if sider_ok else None,
        interactions_expected=sum(r["ix_expected"] for r in rows), interactions_detected=sum(r["ix_detected"] for r in rows),
        identical_runs=sum(r["identical_3_runs"] for r in rows),
        modules_median=sorted(r["n_modules"] for r in rows)[len(rows) // 2],
        modules_range=[min(r["n_modules"] for r in rows), max(r["n_modules"] for r in rows)],
        unique_questions=len(seen_q), fk_median=ug[len(ug) // 2] if ug else None,
        fk_at_or_below_6=sum(g <= 6 for g in ug), fk_at_or_below_8=sum(g <= 8 for g in ug),
        questions_naming_drug=sum(q["names_drug"] for q in seen_q.values()),
        ablation=abl_summary,
    )
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "ablation"}, indent=2))

if __name__ == "__main__":
    main()
