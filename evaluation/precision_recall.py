"""Precision / recall / F1 / accuracy from evaluation/results/llm_comparison/runs.csv.

  python evaluation/precision_recall.py

Per model x arm, over 22 vignettes x 3 runs:
  ADE         accuracy; precision = correct / answers given (excluding "none"); recall = correct / all runs
  Culprit     drug-level: precision = correct drugs named / drugs named; recall = reference culprits named / reference culprits
  Urgency     binary (serious ADE = positive): precision, recall (sensitivity), specificity, F1, accuracy
  Interaction pair-level vs the clinician-listed interactions: recall = found / expected;
              precision = found / pairs reported (conservative: valid pairs the clinician did not list count as false)
"""
import csv, json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
_argv, sys.argv = sys.argv, [sys.argv[0]]
import run_before_after as rba
sys.argv = _argv
CASES = {c["id"]: c for c in rba.CASES}
OUT = HERE / "results" / "llm_comparison"
R = [r for r in csv.DictReader(open(OUT / "runs.csv", encoding="utf-8")) if not r["error"]]

def norm(s): return re.sub(r"[^a-z0-9 ]+", " ", str(s).lower()).strip()
def f1(p, r): return 2 * p * r / (p + r) if p + r else 0.0
def div(a, b): return a / b if b else 0.0

rows = []
for m in sorted({r["model"] for r in R}, key=lambda x: (not x.startswith("openai"), x)):
    for a in ("zero_shot", "engineered", "tool"):
        S = [r for r in R if r["model"] == m and r["arm"] == a]
        if not S: continue
        n = len(S)
        # ADE
        correct = sum(r["ade_ok"] == "True" for r in S)
        answered = sum(norm(r["likely_ade"]) not in ("", "none") for r in S)
        # culprit (drug level)
        named = hit = ref_tot = ref_hit = 0
        for r in S:
            c = CASES[int(r["case"])]
            refs = [x.lower() for x in c["culprits"]]
            drugs = [norm(d) for d in r["culprit_drugs"].split(";") if norm(d)]
            named += len(drugs)
            hit += sum(any(x.split("-")[0] in d or d in x for x in refs) for d in drugs)
            ref_tot += len(refs)
            ref_hit += sum(any(x.split("-")[0] in d or d in x for d in drugs) for x in refs)
        # urgency (serious = positive)
        tp = fp = tn = fn = 0
        for r in S:
            truth = CASES[int(r["case"])]["serious"]; pred = norm(r["urgency"]) == "high"
            tp += truth and pred; fp += (not truth) and pred; tn += (not truth) and (not pred); fn += truth and (not pred)
        # interactions
        found = sum(int(r["ix_found"]) for r in S); exp = sum(int(r["ix_expected"]) for r in S)
        rep = sum(int(r["n_interactions"]) for r in S)
        up, ur = div(tp, tp + fp), div(tp, tp + fn)
        cp, cr = div(hit, named), div(ref_hit, ref_tot)
        ip, ir = div(found, rep), div(found, exp)
        rows.append(dict(model=m, arm=a, runs=n,
            ade_accuracy=round(correct / n, 3), ade_precision=round(div(correct, answered), 3), ade_recall=round(correct / n, 3),
            culprit_precision=round(cp, 3), culprit_recall=round(cr, 3), culprit_f1=round(f1(cp, cr), 3),
            urgency_accuracy=round((tp + tn) / n, 3), urgency_precision=round(up, 3), urgency_recall=round(ur, 3),
            urgency_specificity=round(div(tn, tn + fp), 3), urgency_f1=round(f1(up, ur), 3),
            interaction_precision=round(ip, 3), interaction_recall=round(ir, 3), interaction_f1=round(f1(ip, ir), 3),
            interactions_reported=rep))
with open(OUT / "precision_recall.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(json.dumps(rows, indent=1))
