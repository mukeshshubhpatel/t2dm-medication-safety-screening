"""LLM-curated major-symptom extraction per drug, backed by real SIDER data.

Raw SIDER postmarketing data has no usable frequency signal in this
project's dataset (0 of hundreds of effects have a real frequency % for
common drugs like Metformin/Lisinopril/Atorvastatin), so a purely automated
top-N selection surfaces rare-report noise ("Vulvovaginal mycotic
infection" as a top Gabapentin symptom, "Shock"/"Anaphylactic shock" as
top-severity items for nearly every drug) rather than genuinely major,
clinically relevant symptoms.

Instead: pull the raw SIDER term list for a specific drug, then ask the LLM
to select the ones actually worth screening a patient about and phrase them
in plain language. This runs ONCE per unique drug name — never per-patient,
never per survey render — and the result is cached to disk.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from ade_utils import lookup_sider_ades, normalize_compact

CACHE_DIR = Path(__file__).resolve().parent / "symptom_curation_cache"
CACHE_DIR.mkdir(exist_ok=True)

RAW_TERM_LIMIT = 60  # candidate terms handed to the LLM for judgment


def _cache_path(drug_name: str) -> Path:
    return CACHE_DIR / f"{normalize_compact(drug_name)}.json"


def _collect_raw_terms(drug_name: str) -> list[str]:
    effects = lookup_sider_ades(drug_name)
    seen: set[str] = set()
    terms: list[str] = []
    for e in effects:
        term = str(e.get("side_effect", "")).strip()
        key = normalize_compact(term)
        if term and key not in seen:
            seen.add(key)
            terms.append(term)
        if len(terms) >= RAW_TERM_LIMIT:
            break
    return terms


def _curate_with_llm(drug_name: str, raw_terms: list[str]) -> list[dict]:
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini").strip()
    if not api_key or not raw_terms:
        return []

    from openai import OpenAI
    client = OpenAI(api_key=api_key)

    prompt = f"""You are helping build a plain-language patient symptom screening survey.

Below is a list of adverse-event terms reported in postmarketing safety data for the medication "{drug_name}". Many of these are rare, generic, or background noise unrelated to this specific drug (e.g. common infections that show up in reports for almost any medication). Your job:

1. Select the 6 to 10 terms that are genuinely major, well-recognized effects of THIS medication -- the ones a clinician would actually want a patient screened for.
2. Classify each as "routine" (common/expected, not urgent) or "serious" (warrants clinical follow-up).
3. Write a plain-language yes/no screening QUESTION for each, at a 6th-8th grade reading level. Do not name the medication in the question. Ask about the observable symptom only -- never ask the patient to judge whether the medication caused it.

Terms:
{chr(10).join(f"- {t}" for t in raw_terms)}

Return ONLY a JSON array, no other text, no markdown code fences:
[{{"term": "...", "tier": "routine", "question": "..."}}]
"""

    try:
        completion = client.chat.completions.create(
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": "You output only valid JSON. No markdown fences, no commentary."},
                {"role": "user", "content": prompt},
            ],
        )
        raw = completion.choices[0].message.content or "[]"
        raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
        data = json.loads(raw)
        cleaned = []
        for item in data:
            term = str(item.get("term", "")).strip()
            tier = str(item.get("tier", "routine")).strip().lower()
            question = str(item.get("question", "")).strip()
            if term and question and tier in ("routine", "serious"):
                cleaned.append({"term": term, "tier": tier, "question": question})
        return cleaned
    except Exception as exc:
        logging.getLogger(__name__).warning("LLM symptom curation failed for %s: %s", drug_name, exc)
        return []


def get_curated_symptoms(drug_name: str) -> list[dict]:
    """Major symptoms for a specific drug: SIDER-sourced candidates,
    LLM-selected and plain-language phrased. Cached to disk per unique drug
    name after the first lookup -- returns [] (never raises) if the LLM
    call fails or no API key is configured, so callers should treat this as
    a best-effort enrichment, not a required data source."""
    cache_file = _cache_path(drug_name)
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    raw_terms = _collect_raw_terms(drug_name)
    curated = _curate_with_llm(drug_name, raw_terms) if raw_terms else []

    try:
        cache_file.write_text(json.dumps(curated, indent=2), encoding="utf-8")
    except Exception:
        pass

    return curated
