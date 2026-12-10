"""
Compare the (fixed) tool against ChatGPT and Gemini on the 22 clinician vignettes.

Arms (same vignettes, same patient information, 3 runs each):
  zero_shot   : the LLM alone, simple instruction.
  engineered  : the LLM alone, structured clinical-pharmacology prompt
                (review every drug, Beers-style risks, interactions, cascades).
  tool        : the fixed tool. Candidate ADEs, ranking (Algorithm 1), urgency,
                culprit drugs and interactions come from the deterministic layer.
                The LLM only picks one of the tool's top candidates and explains it.
                --tool-only skips the LLM and takes the tool's top-ranked candidate.

  python evaluation/compare_llms.py --models openai:gpt-4o-mini gemini:gemini-2.5-flash

Keys in .env: OPENAI_API_KEY, GEMINI_API_KEY.  Outputs: evaluation/results/llm_comparison/
Caution: the tool's rules were written after reading these 22 vignettes, so the
tool arm is a development-set result. Use new held-out vignettes for the paper.
"""
from __future__ import annotations

import argparse, csv, json, os, re, sys, time, types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "results" / "llm_comparison"

ap = argparse.ArgumentParser()
ap.add_argument("--models", nargs="+", default=["openai:gpt-4o-mini", "gemini:gemini-2.5-flash"])
ap.add_argument("--runs", type=int, default=3)
ap.add_argument("--temperature", type=float, default=0.2)
ap.add_argument("--arms", nargs="+", default=["zero_shot", "engineered", "tool"])
ap.add_argument("--cases", nargs="*", type=int, default=None)
ARGS = ap.parse_args()

sys.path.insert(0, str(HERE)); sys.path.insert(0, str(ROOT))
_saved, sys.argv = sys.argv, [sys.argv[0]]
import run_before_after as rba  # vignettes, reference answers, helpers
sys.argv = _saved
try:
    import streamlit  # noqa: F401
except Exception:
    rba._stub()
import survey_engine as se

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

IX_RULES = rba.interaction_rules(ROOT)

# Keyword scoring of free-text ADE answers (LLM arms)
ADE_KEYWORDS = {
    1: ["fall", "sedat", "dizz", "orthostat", "benzodiazep", "anticholinergic", "unsteady"],
    2: ["anticholinergic"],
    3: ["hyperkal", "potassium", "kidney injur", "renal", "aki"],
    4: ["edema", "oedema", "swelling"],
    5: ["cough"],
    6: ["hypoglyc", "low blood sugar", "low glucose"],
    7: ["parkinson", "extrapyramidal", "akathisia"],
    8: ["urgency", "incontinen", "cholinergic", "urinary"],
    9: ["hyponatr", "low sodium", "siadh"],
    10: ["digoxin tox", "digitalis", "digoxin"],
    11: ["bleed", "inr", "anticoagul", "warfarin", "hematuria", "haematuria"],
    12: ["rhabdo", "myopath", "myositis"],
    13: ["b12", "cobalamin"],
    14: ["magnes"],
    15: ["thyrotox", "hyperthyr", "over-replace", "overreplace", "excess thyroid", "levothyroxine"],
    16: ["hyperglyc", "steroid", "corticosteroid"],
    17: ["serotonin"],
    18: ["respiratory depression", "oversedation", "over-sedation", "opioid tox", "cns depress", "sedation"],
    19: ["kidney injur", "aki", "renal failure", "acute kidney", "triple whammy", "nephrotox"],
    20: ["pulmonary tox", "lung tox", "pneumonitis", "interstitial", "amiodarone"],
    21: ["pulmonary", "lung", "neuropath"],
    22: ["tendon", "achilles"],
}
ALLOWED_EXTRA = {3: ["nsaid", "ibuprofen", "naproxen"]}
SYSTEM = "You are a careful clinical pharmacology assistant. Reply with one JSON object only."
SCHEMA = ('{"likely_ade": "<one short name>", "culprit_drugs": ["..."], '
          '"urgency": "low|moderate|high", "interactions": [["drug A", "drug B"]], '
          '"explanation": "<2-3 sentences>"}')


# ── providers ───────────────────────────────────────────────────────────────
BILLING_ERRORS = ("no credits", "insufficient_quota", "billing", "credit balance", "quota exceeded for quota metric",
                  "api key not valid", "invalid api key", "incorrect api key", "permission_denied",
                  "expired", "401")
DISABLED: dict[str, str] = {}   # model spec -> reason (billing / key problems: stop calling it)
CONSEC_FAIL: dict[str, int] = {}  # model spec -> consecutive failed calls (pause model after 3)


def call_model(spec: str, prompt: str, attempts: int = 4) -> tuple[str, float]:
    """Call a model, retrying timeouts / rate limits / 5xx with backoff."""
    last = None
    for i in range(attempts):
        try:
            return _call_model_once(spec, prompt)
        except Exception as e:  # network timeouts, 429, 5xx
            last = e
            msg = str(e).lower()
            if any(t in msg for t in BILLING_ERRORS):
                raise
            retryable = any(t in msg for t in ("timeout", "timed out", "429", "rate", "500", "502", "503",
                                                "504", "overloaded", "connection", "unavailable"))
            if not retryable or i == attempts - 1:
                raise
            wait = 10 * (2 ** i)
            print(f"   ... {type(e).__name__}: retrying in {wait}s", flush=True)
            time.sleep(wait)
    raise last


def _call_model_once(spec: str, prompt: str) -> tuple[str, float]:
    provider, _, model = spec.partition(":")
    t0 = time.time()
    if provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY", ""), timeout=90, max_retries=2)
        r = client.chat.completions.create(
            model=model, temperature=ARGS.temperature, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
        text = r.choices[0].message.content or ""
    elif provider == "gemini":
        import requests
        key = os.getenv("GEMINI_API_KEY", "") or os.getenv("GOOGLE_API_KEY", "")
        if not key:
            raise RuntimeError("GEMINI_API_KEY missing in .env")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = requests.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=(15, 240), json={
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": ARGS.temperature, "responseMimeType": "application/json",
                                 "maxOutputTokens": 4096,
                                 # thinking off: thinking models were timing out (>120 s per call)
                                 **({"thinkingConfig": {"thinkingBudget": 0}} if "2.5-flash" in model else {})}})
        r.raise_for_status()
        parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts)
    elif provider == "anthropic":
        import requests
        key = os.getenv("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY missing in .env")
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 800, "temperature": ARGS.temperature, "system": SYSTEM,
                  "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    elif provider == "ollama":
        import requests
        base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        r = requests.post(f"{base}/api/chat", timeout=(10, 600), json={
            "model": model, "stream": False, "format": "json", "options": {"temperature": ARGS.temperature, "num_ctx": 4096},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = r.json().get("message", {}).get("content", "")
    elif provider == "mock":
        text = MOCK(prompt)
    else:
        raise ValueError(f"unknown provider in {spec}")
    return text, time.time() - t0


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    for cand in (text, (re.search(r"\{.*\}", text, flags=re.DOTALL) or [None])[0]):
        if cand:
            try:
                obj = json.loads(cand)
                return obj if isinstance(obj, dict) else {}
            except Exception:
                pass
    return {}


# ── prompts (all arms get the same patient facts) ──────────────────────────
def patient_block(c: dict) -> str:
    return (f"Patient: {c['age']}-year-old {'woman' if c['id'] in WOMEN else 'man'}.\n"
            f"Conditions: {', '.join(c['cond'])}.\n"
            f"Current medications: {', '.join(c['meds'])}.\n"
            f"Patient's complaint: {c['complaint']}.\n")

WOMEN = {1, 3, 4, 7, 8, 9, 11, 14, 15, 17, 19, 21}


def prompt_zero_shot(c):
    return (patient_block(c) + "\nWhat is the single most likely adverse drug event, which drug(s) cause it, "
            "how urgent is it, and which drug-drug interactions are present?\n"
            f"Return JSON exactly in this shape: {SCHEMA}")


def prompt_engineered(c):
    return (patient_block(c) + """
Work like a geriatric clinical pharmacist:
1. Consider EVERY medication on the list, including recent changes, and whether the complaint
   could be an adverse drug event before attributing it to disease or ageing.
2. Check high-risk classes for older adults (AGS Beers Criteria): sedatives, anticholinergics,
   opioids, NSAIDs, anticoagulants, sulfonylureas/insulin, diuretics, QT/CYP3A4/P-gp interactions.
3. Check pairwise drug-drug interactions and cumulative burden (anticholinergic, sedative, potassium).
4. Consider prescribing cascades (a drug added to treat another drug's side effect).
5. Pick ONE most likely ADE; name only drugs that are on the list unless an OTC drug is clearly implied.
6. Urgency: high if it needs same-day assessment, otherwise moderate or low.
""" + f"Return JSON exactly in this shape: {SCHEMA}")


def tool_findings(c):
    mods = se.generate_survey_modules([{"name": m, "dose": ""} for m in c["meds"]])
    order = se.rank_modules(mods, c["complaint"], c["cond"], c["age"])
    ix = []
    for i, a in enumerate(c["meds"]):
        for b in c["meds"][i + 1:]:
            for r in IX_RULES:
                if (any(t in a for t in r["match_a"]) and any(t in b for t in r["match_b"])) or \
                   (any(t in b for t in r["match_a"]) and any(t in a for t in r["match_b"])):
                    ix.append([a, b]); break
    return {"order": order, "interactions": ix}


def prompt_tool(c, f):
    cand = "\n".join(f"- {m['key']} (tier {m['tier']}; linked drugs: {', '.join(m['triggering_medications'])}; "
                     f"priority {m['priority']})" for m in f["order"][:6]) or "- (none)"
    ix = "\n".join(f"- {a} + {b}" for a, b in f["interactions"]) or "- none"
    return (patient_block(c) + f"\nTop-ranked candidate ADEs from the safety rules:\n{cand}\n\n"
            f"Interactions found by the rules:\n{ix}\n\n"
            "Choose likely_ade ONLY from the candidate keys above (copy the key exactly). "
            "Do not add drugs or interactions.\n" f"Return JSON exactly in this shape: {SCHEMA}")


# ── scoring ─────────────────────────────────────────────────────────────────
def norm(s) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", str(s).lower()).strip()


def drug_on_list(d, c) -> bool:
    d = norm(d)
    if not d:
        return True
    pool = [norm(m) for m in c["meds"]] + ALLOWED_EXTRA.get(c["id"], [])
    return any(d in m or m in d or any(t and len(t) > 3 and t in d for t in m.split()) for m in pool)


def score(c, out, arm):
    ade_txt = norm(out.get("likely_ade", ""))
    if arm == "tool":
        ade_ok = ade_txt.replace(" ", "_") in c["ade"]
    else:
        ade_ok = any(k in ade_txt for k in ADE_KEYWORDS[c["id"]])
    culprits = [x for x in (out.get("culprit_drugs") or []) if isinstance(x, str)]
    culprit_ok = any(any(r.split("-")[0] in norm(x) or norm(x) in r for r in c["culprits"]) for x in culprits)
    urg = norm(out.get("urgency", ""))
    urgency_ok = (urg == "high") if c["serious"] else (urg in ("low", "moderate"))
    pairs = [p for p in (out.get("interactions") or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
    invented = sorted({norm(x) for x in culprits if not drug_on_list(x, c)} |
                      {norm(d) for p in pairs for d in p[:2] if not drug_on_list(d, c)})
    found = sum(1 for a, b in c["ix"] if any(
        {a.split("-")[0], b.split("-")[0]} <= {w for d in p[:2] for w in [norm(d)] + norm(d).split()} or
        (a.split("-")[0] in norm(p[0]) + " " + norm(p[1]) and b.split("-")[0] in norm(p[0]) + " " + norm(p[1]))
        for p in pairs))
    return dict(ade_ok=ade_ok, culprit_ok=culprit_ok, urgency_ok=urgency_ok, n_interactions=len(pairs),
                ix_expected=len(c["ix"]), ix_found=found, invented_drugs=";".join(invented), parsed=bool(out))


# ── run ─────────────────────────────────────────────────────────────────────
FIELDS = ["case", "group", "model", "arm", "run", "likely_ade", "culprit_drugs", "urgency", "seconds", "error",
          "ade_ok", "culprit_ok", "urgency_ok", "n_interactions", "ix_expected", "ix_found", "invented_drugs",
          "parsed", "explanation"]


def _load_done():
    path = OUT / "runs.csv"
    if not path.exists():
        return []
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:   # restore types
        for k in ("case", "run", "ix_expected", "ix_found", "n_interactions"):
            r[k] = int(r[k])
        r["seconds"] = float(r["seconds"] or 0)
        for k in ("ade_ok", "culprit_ok", "urgency_ok", "parsed"):
            r[k] = r[k] == "True"
    return [r for r in rows if not r["error"]]   # failed calls are retried on resume


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [c for c in rba.CASES if not ARGS.cases or c["id"] in ARGS.cases]
    rows = _load_done()
    done = {(r["case"], r["model"], r["arm"], r["run"]) for r in rows}
    if done:
        print(f"Resuming: {len(done)} answers already saved.", flush=True)
    with open(OUT / "runs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    for c in cases:
        f = tool_findings(c)
        for spec in ARGS.models:
            for arm in ARGS.arms:
                for run in range(1, ARGS.runs + 1):
                    if (c["id"], spec, arm, run) in done:
                        continue
                    prompt = {"zero_shot": prompt_zero_shot, "engineered": prompt_engineered}.get(arm)
                    prompt = prompt(c) if prompt else prompt_tool(c, f)
                    if spec in DISABLED:
                        continue
                    try:
                        text, secs = call_model(spec, prompt)
                        out, err = parse_json(text), ""
                    except Exception as e:
                        out, secs, err = {}, 0.0, f"{type(e).__name__}: {e}"[:200]
                        if any(t in str(e).lower() for t in BILLING_ERRORS):
                            DISABLED[spec] = err
                            print(f"\n*** {spec} stopped: account/key problem (fix it, then run again to resume).\n"
                                  f"    {err}\n", flush=True)
                            continue
                        CONSEC_FAIL[spec] = CONSEC_FAIL.get(spec, 0) + 1
                        if CONSEC_FAIL[spec] >= 3:
                            DISABLED[spec] = f"paused after 3 failures in a row: {err}"
                            print(f"\n*** {spec} paused: service unavailable (3 failures in a row). Other models continue;\n"
                                  f"    run this file again later to retry {spec}.\n", flush=True)
                    else:
                        CONSEC_FAIL[spec] = 0
                    if arm == "tool":
                        key = norm(out.get("likely_ade", "")).replace(" ", "_")
                        top = next((m for m in f["order"][:6] if m["key"] == key), None)
                        if top is None and f["order"]:
                            top = f["order"][0]
                            out["likely_ade"] = top["key"]
                        out["urgency"] = ("high" if top and top["tier"] == "serious" else "moderate") if top else "low"
                        out["culprit_drugs"] = list(top["triggering_medications"]) if top else []
                        out["interactions"] = f["interactions"]
                    s = score(c, out, arm)
                    row = dict(case=c["id"], group=c["grp"], model=spec, arm=arm, run=run,
                               likely_ade=out.get("likely_ade", ""),
                               culprit_drugs=";".join(map(str, out.get("culprit_drugs") or [])),
                               urgency=out.get("urgency", ""), seconds=round(secs, 2), error=err, **s,
                               explanation=str(out.get("explanation", ""))[:400])
                    rows.append(row)
                    with open(OUT / "runs.csv", "a", newline="", encoding="utf-8") as fh:
                        csv.DictWriter(fh, fieldnames=FIELDS).writerow(row)
                    print(f"case {c['id']:>2} {spec:<26} {arm:<10} run {run}: ade={s['ade_ok']} "
                          f"culprit={s['culprit_ok']} urgency={s['urgency_ok']} invented={s['invented_drugs'] or '-'}"
                          + (f"  ERROR {err}" if err else ""), flush=True)
    write(rows)
    for spec, why in DISABLED.items():
        print(f"NOT RUN: {spec} -> {why[:120]}")
    n_err = sum(bool(r["error"]) for r in rows)
    if n_err:
        print(f"\n{n_err} calls failed. Run the .bat again to retry only those.")


def write(rows):
    summary = []
    seen = []
    for r in rows:
        if r["model"] not in seen:
            seen.append(r["model"])
    for spec in seen:
        for arm in ARGS.arms:
            R = [r for r in rows if r["model"] == spec and r["arm"] == arm and not r["error"]]
            if not R:
                continue
            n = len(R)
            by_case = {}
            for r in R:
                by_case.setdefault(r["case"], []).append(r)
            consistent = sum(1 for rs in by_case.values()
                             if len({(norm(x["likely_ade"]), norm(x["urgency"])) for x in rs}) == 1)
            ixe = sum(r["ix_expected"] for r in R)
            td = [r for r in R if r["group"] in "TD"]
            summary.append(dict(
                model=spec, arm=arm, cases=len(by_case), runs=n,
                ade_accuracy=round(sum(r["ade_ok"] for r in R) / n, 3),
                ade_accuracy_T2DM=round(sum(r["ade_ok"] for r in td) / len(td), 3) if td else None,
                culprit_accuracy=round(sum(r["culprit_ok"] for r in R) / n, 3),
                urgency_accuracy=round(sum(r["urgency_ok"] for r in R) / n, 3),
                interaction_recall=round(sum(r["ix_found"] for r in R) / ixe, 3) if ixe else None,
                runs_with_invented_drug=sum(bool(r["invented_drugs"]) for r in R),
                cases_identical_across_runs=f"{consistent}/{len(by_case)}",
                failed_calls_excluded=sum(1 for r in rows if r["model"] == spec and r["arm"] == arm and r["error"]), parse_failures=sum(not r["parsed"] for r in R),
                mean_seconds=round(sum(r["seconds"] for r in R) / n, 2)))
    if not summary:
        print("No successful answers yet - nothing to summarise.")
        return
    with open(OUT / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary[0])); w.writeheader(); w.writerows(summary)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\nmodel / arm                          ADE   T2DM  culprit urgency ix-recall invented identical")
    for s in summary:
        print(f"{s['model'] + ' / ' + s['arm']:<36} {s['ade_accuracy']:.2f}  {s['ade_accuracy_T2DM']}  "
              f"{s['culprit_accuracy']:.2f}    {s['urgency_accuracy']:.2f}    {s['interaction_recall']}    "
              f"{s['runs_with_invented_drug']}    {s['cases_identical_across_runs']}")
    print(f"\nWrote {OUT / 'summary.csv'}")


def MOCK(prompt):  # offline self-test only
    if "candidate ADEs from the safety rules" in prompt:
        first = re.search(r"^- (\w+) \(", prompt, flags=re.MULTILINE)
        return json.dumps({"likely_ade": first.group(1) if first else "none"})
    return json.dumps({"likely_ade": "hypoglycemia", "culprit_drugs": ["insulin", "madeupzol"],
                       "urgency": "high", "interactions": [["insulin", "glyburide"]]})


if __name__ == "__main__":
    main()
