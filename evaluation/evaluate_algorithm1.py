"""
Evaluation of Algorithm 1 (paper Section II.C) on the 22 clinician vignettes.

  python evaluation/evaluate_algorithm1.py

Two information settings:
  H0  : no prior patient reports (survey generated from EHR medications + conditions only)
  H1  : the patient's reported complaint is available as a prior report (H)
Outputs: evaluation/results/algorithm1/*.csv and summary.json
Caution: drug rules were written after reading these vignettes (development set).
"""
from __future__ import annotations
import csv, itertools, json, re, statistics, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "results" / "algorithm1"
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(ROOT))
_saved, sys.argv = sys.argv, [sys.argv[0]]
import run_before_after as rba
sys.argv = _saved
try:
    import streamlit  # noqa
except Exception:
    rba._stub()
import survey_engine as se

K = 6
CASES = rba.CASES
MODS = {c["id"]: se.generate_survey_modules([{"name": m, "dose": ""} for m in c["meds"]]) for c in CASES}


def run(c, setting, **kw):
    H = [c["complaint"]] if setting == "H1" else []
    return se.algorithm1([dict(m) for m in MODS[c["id"]]], c["cond"], c["age"], H, **kw)


def case_metrics(c, res):
    L, Q = res["L"], res["Q"]
    rank = next((i for i, x in enumerate(L, 1) if x["key"] in c["ade"]), None)
    urgent_in_S = [x["key"] for x in L if x["urgent"]]
    return dict(
        case=c["id"], group=c["grp"], S=res["S_size"], Q=len(Q),
        red_flags_in_S=len(urgent_in_S), red_flags_in_Q=sum(x["urgent"] for x in Q),
        ade_in_S=bool(rank), ade_rank_in_L=rank or "", ade_in_Q=any(x["key"] in c["ade"] for x in Q),
        hit1=bool(rank and rank <= 1), hit3=bool(rank and rank <= 3), hitK=bool(rank and rank <= K),
        rr=(1 / rank) if rank else 0.0, Q_keys=";".join(x["key"] for x in Q))


def aggregate(rows):
    n = len(rows)
    td = [r for r in rows if r["group"] in "TD"]
    return {
        "candidate recall (ADE in S)": f"{sum(r['ade_in_S'] for r in rows)}/{n}",
        "ADE in survey Q": f"{sum(r['ade_in_Q'] for r in rows)}/{n}",
        "  T2DM-related (T+D)": f"{sum(r['ade_in_Q'] for r in td)}/{len(td)}",
        "Hit@1": f"{sum(r['hit1'] for r in rows)}/{n}",
        "Hit@3": f"{sum(r['hit3'] for r in rows)}/{n}",
        f"Hit@{K}": f"{sum(r['hitK'] for r in rows)}/{n}",
        "MRR": round(sum(r["rr"] for r in rows) / n, 3),
        "red-flag retention": f"{sum(r['red_flags_in_Q'] for r in rows)}/{sum(r['red_flags_in_S'] for r in rows)}",
        "|S| median (range)": f"{statistics.median(r['S'] for r in rows)} ({min(r['S'] for r in rows)}-{max(r['S'] for r in rows)})",
        "|Q| median (range)": f"{statistics.median(r['Q'] for r in rows)} ({min(r['Q'] for r in rows)}-{max(r['Q'] for r in rows)})",
        "surveys longer than K": sum(r["Q"] > K for r in rows),
        "burden reduction 1-|Q|/|S| (median)": round(statistics.median(1 - r["Q"] / r["S"] for r in rows if r["S"]), 2),
    }


def hitQ_mrr(setting, **kw):
    rows = [case_metrics(c, run(c, setting, **kw)) for c in CASES]
    return sum(r["ade_in_Q"] for r in rows), round(sum(r["rr"] for r in rows) / len(rows), 3), \
        statistics.median(r["Q"] for r in rows)


def fk_grade(text):
    words = re.findall(r"[A-Za-z']+", text)
    sents = max(1, len(re.findall(r"[.?!]", text)))
    def syl(w):
        w = w.lower(); s_ = len(re.findall(r"[aeiouy]+", w))
        if w.endswith("e") and not w.endswith(("le", "ee")) and s_ > 1: s_ -= 1
        return max(1, s_)
    return 0.39 * len(words) / sents + 11.8 * sum(map(syl, words)) / len(words) - 15.59 if words else 0


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {}

    # 1. main result, paper weights, both settings
    for setting in ("H0", "H1"):
        rows = [case_metrics(c, run(c, setting)) for c in CASES]
        with open(OUT / f"cases_{setting}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
        summary[f"main_{setting}"] = aggregate(rows)

    # 2. reproducibility
    same = 0
    for c in CASES:
        outs = {json.dumps([x["key"] for x in se.algorithm1(
            se.generate_survey_modules([{"name": m} for m in c["meds"]]), c["cond"], c["age"], [c["complaint"]])["Q"]])
            for _ in range(3)}
        same += len(outs) == 1
    summary["reproducible_surveys"] = f"{same}/{len(CASES)}"

    # 3. component ablation (H1)
    abl = {}
    a, b, t, d = se.PAPER_WEIGHTS
    variants = {
        "Paper weights (0.35, 0.35, 0.15, 0.15)": dict(),
        "without A (association)": dict(weights=(0, b, t, d)),
        "without V (severity)": dict(weights=(a, 0, t, d)),
        "without F (frequency + reports)": dict(weights=(a, b, 0, d)),
        "without C (patient relevance)": dict(weights=(a, b, t, 0)),
        "equal weights (0.25 each)": dict(weights=(0.25, 0.25, 0.25, 0.25)),
        "no red-flag bypass": dict(red_flag_bypass=False),
        "red-flag bypass, cap at K (drop extra red flags)": dict(retain_all_red_flags=False),
    }
    for setting in ("H0", "H1"):
        for name, kw in variants.items():
            hq, mrr, medq = hitQ_mrr(setting, **kw)
            abl.setdefault(name, {})[setting] = {"ADE in Q": f"{hq}/22", "MRR": mrr, "median |Q|": medq}
    summary["ablation"] = abl

    # 4. weight sensitivity: all weight vectors on a 0.1 grid summing to 1
    grid = [w for w in itertools.product([i / 10 for i in range(11)], repeat=4) if abs(sum(w) - 1) < 1e-9]
    sens = {}
    with open(OUT / "weight_grid.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh); wr.writerow(["alpha", "beta", "theta", "delta", "setting", "ade_in_Q", "mrr"])
        for setting in ("H0", "H1"):
            res = []
            for w in grid:
                hq, mrr, _ = hitQ_mrr(setting, weights=w)
                res.append((mrr, hq, w)); wr.writerow([*w, setting, hq, mrr])
            mrrs = sorted(r[0] for r in res)
            paper = hitQ_mrr(setting)[1]
            best = max(res)
            sens[setting] = {
                "weight vectors tested": len(res),
                "MRR min / median / max": [mrrs[0], mrrs[len(mrrs) // 2], mrrs[-1]],
                "ADE in Q min / max": [min(r[1] for r in res), max(r[1] for r in res)],
                "paper weights MRR": paper,
                "paper weights percentile": round(100 * sum(m <= paper for m in mrrs) / len(mrrs)),
                "best weights (alpha,beta,theta,delta)": best[2], "best MRR": best[0],
                "vectors within 0.02 MRR of best": sum(1 for m in mrrs if m >= best[0] - 0.02),
            }
    summary["weight_sensitivity"] = sens

    # 5. survey length K
    ks = {}
    for kk in (3, 4, 6, 8, 10):
        ks[kk] = {s_: dict(zip(("ADE in Q", "MRR", "median |Q|"), hitQ_mrr(s_, k=kk))) for s_ in ("H0", "H1")}
    summary["K_sweep"] = ks

    # 6. question wording (catalog questions actually placed in surveys)
    qs = {}
    for c in CASES:
        for x in run(c, "H1")["Q"]:
            qs[x["question"]] = x["key"]
    grades = sorted(fk_grade(q) for q in qs)
    drugs = {m.lower() for c in CASES for m in c["meds"]}
    summary["question_wording"] = {
        "unique questions used": len(qs),
        "FK grade median": round(statistics.median(grades), 1),
        "at or below grade 8": f"{sum(g <= 8 for g in grades)}/{len(grades)}",
        "questions naming a drug": sum(any(d in q.lower() for d in drugs) for q in qs),
    }

    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
