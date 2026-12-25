# T2DM Medication-Safety Screening Tool

## Summary

**The problem:** People with type 2 diabetes often take many medications, and side effects such as low blood sugar, stomach upset or a dry cough are easy to miss between visits. Generic symptom questionnaires ask everyone the same questions, and LLMs used alone can invent drug interactions.

**What this project does:** It builds a short, personalised symptom check-in from each patient's own medication list. The patient answers on a simple portal. The clinician then sees a triaged queue (urgent / review / routine) with each reported symptom linked to the likely medication, plus interaction and hypoglycemia-risk flags. Every safety decision comes from fixed rules and public drug databases. An LLM only writes the explanation.

**Results:** On 22 clinician-written cases, adding the tool's rule-based output raised GPT-4o-mini's ADE accuracy from 0.80 to 0.97 and interaction recall to 1.00. It also eliminated invented drugs in smaller local models.

**Built with:** Python, Streamlit, pandas, SIDER, RxNorm/RxNav, Pinecone RAG, OpenAI / Ollama.

Patient-specific adverse-drug-event (ADE) screening for people with type 2 diabetes and
polypharmacy. Patients answer a short symptom check-in generated from their own medication
list; clinicians see a triaged review with linked medications, interactions and risk flags.

> Research prototype. A screening aid for clinician review, not a diagnostic or validated
> risk-prediction tool.

## Quick start (Windows)

1. `pip install -r requirements.txt`
2. Copy `.env.example` to `.env` and fill in keys (only needed for RAG and LLM comparison).
3. Double-click **`START_APPS.bat`**. It starts two apps:

| App | File | URL | Who uses it |
| --- | --- | --- | --- |
| Symptom check-in | `Patient_survey_Sept26.py` | http://localhost:8505 | Patient |
| Clinical portal | `Clinical_portal_Sept26.py` | http://localhost:8504 | Clinician |

4. Double-click **`RUN_TESTS.bat`** to run the unit tests and both evaluations.

## How it works

```
EHR (EHR_Diabetic_Patients_MultiMed.xlsx)
   │  medications, age, conditions (from clinical notes)
   ▼
ade_utils.py ── drug-class rule table (46 classes) + SIDER side-effect data
   ▼
survey_engine.py ── candidate symptoms S, merged across drugs
   │                Algorithm 1 scoring  P = αA + βV + θF + δC
   │                patient's concern first → red flags → by priority, top K = 6
   ▼
Patient_survey_Sept26.py ── patient answers → responses/ade_survey_<ID>_<time>.json
   ▼
Clinical_portal_Sept26.py
   ├─ Check-in Review: triage queue (URGENT / REVIEW / ROUTINE), answers,
   │   medications linked to reported symptoms, downloadable note
   ├─ Medications: side effects + safety panel
   └─ RAG Analysis: retrieved evidence + cited LLM summary (Pinecone + Ollama/OpenAI)

clinical_logic.py ── interactions (20 rules), anticholinergic burden (ACB),
                     sedative load, prescribing cascades, hypoglycemia risk
```

## Files

| File | Purpose |
| --- | --- |
| `ade_utils.py` | Drug-class ADE rules, SIDER loader and lookup |
| `survey_engine.py` | Symptom catalog, complaint matching, Algorithm 1, survey selection |
| `clinical_logic.py` | Interactions, ACB, sedative load, cascades, hypoglycemia risk (pure, tested) |
| `survey_review.py` | Loads and triages submitted check-ins (pure, tested) |
| `clinical_review_ui.py` | Streamlit views for the clinical portal |
| `med_card.py`, `ui_theme.py` | Shared EHR lookup, medication cards and styling |
| `rag_engine_impl.py` (`rag_engine.py`) | RAG engine: Pinecone retrieval + cited LLM summary |
| `2_build_knowledge_base.py` | Builds / updates the Pinecone knowledge base from PDFs |
| `symptom_curation.py` | Optional LLM symptom curation (off by default) |
| `tests/` | Unit tests: `python -m unittest discover -s tests` |
| `evaluation/` | 22-vignette evaluation, Algorithm 1 analysis, LLM comparison |

## Folder layout

| Folder | Contents |
| --- | --- |
| *(root)* | The two apps, the shared modules above, the synthetic EHR workbook and the start/test scripts |
| `responses/` | Check-ins saved by the symptom check-in (created at runtime, not in git) |
| `tests/` | Unit tests |
| `evaluation/` | Evaluation scripts; outputs in `evaluation/results/` |
| `documents/` | Reference text for the RAG knowledge base |
| `sider/` | SIDER side-effect files (downloaded separately, not in git) |
| `symptom_curation_cache/` | Cached LLM symptom curation per drug |
| `legacy/` | First-prototype apps (`5_patient_interface.py`, `6_Clinical_dashboard.py`, `7_patient_portal.py`) and their `healthcare_ui.py` styling. Superseded by the two apps above; they still run from the project folder, e.g. `streamlit run legacy/6_Clinical_dashboard.py` |

### Knowledge base (RAG)

The Evidence analysis tab searches a Pinecone index (`PINECONE_INDEX_NAME`, namespace
`PINECONE_NAMESPACE`) built from 30 reference PDFs: FDA labels, ADA Standards of Care 2024
sections and journal articles. The index embeds text itself with `llama-text-embed-v2`, so
documents and questions are always embedded by the same model and no embedding key is needed.

To add documents, put the PDFs (or .txt files) in one folder and run:

```
python 2_build_knowledge_base.py "C:/path/to/folder"            # dry run: lists chunks, sends nothing
python 2_build_knowledge_base.py "C:/path/to/folder" --upload   # writes new or changed documents
python 2_build_knowledge_base.py --delete "file name.pdf"       # removes one document
```

Each document is split into ~1,000-character chunks with 150 characters of overlap.

**No duplicates.** Every chunk stores `doc_hash`, a fingerprint of its document's text.
Before writing, the script checks the index for that fingerprint: a copy under another
name (`x (1).pdf`, a re-download, a renamed file) is skipped, an unchanged document is
skipped, and a changed document replaces its old chunks. Copies inside the same folder are
also indexed once.

`1_download_documents.py` fetches some public guideline documents into `documents/`.

## Configuration

| Setting | Where | Default |
| --- | --- | --- |
| Survey length K | `SURVEY_LENGTH` in `Patient_survey_Sept26.py` | 6 |
| Equation 1 weights | `EQ1_WEIGHTS` / `PAPER_WEIGHTS` in `survey_engine.py` | (0.25, 0.35, 0.10, 0.30) / (0.35, 0.35, 0.15, 0.15) |
| LLM symptom selection | `USE_LLM_SYMPTOM_SELECTION` in `survey_engine.py` | off |
| RAG provider | `LLM_PROVIDER`, `EMBEDDING_PROVIDER` in `.env` | ollama / pinecone |

## Evaluation

| Script | What it does |
| --- | --- |
| `evaluation/run_before_after.py` | Original vs current code on the 22 clinician vignettes |
| `evaluation/evaluate_algorithm1.py` | Algorithm 1 as published: ablation, weight sensitivity, K |
| `evaluation/compare_llms.py` (`RUN_LLM_COMPARISON.bat`) | Tool vs GPT / Gemini / Claude (needs API keys and credit) |

The rules were refined on the same 22 vignettes, so these are development-set results.
Use new, held-out vignettes for reported accuracy.

## Key results (development set, 22 clinician vignettes × 3 runs)

Each LLM was tested three ways: alone (zero-shot), with an engineered prompt, and as the
writer for this tool's deterministic safety output ("tool" arm).

| Model | Arm | ADE accuracy | Interaction recall | Runs with an invented drug |
| --- | --- | --- | --- | --- |
| GPT-4o-mini | zero-shot | 0.80 | 0.73 | 0 |
| GPT-4o-mini | **tool** | **0.97** | **1.00** | 0 |
| Llama 3.2 3B | zero-shot | 0.68 | 0.20 | 10 |
| Llama 3.2 3B | **tool** | **0.88** | **1.00** | 0 |
| Qwen 2.5 3B | zero-shot | 0.36 | 0.29 | 3 |
| Qwen 2.5 3B | **tool** | **0.71** | **1.00** | 0 |

Full table: `evaluation/results/llm_comparison/summary.csv`. These are development-set
numbers (rules were refined on the same vignettes), so treat them as indicative.

**Design principle:** safety-critical values (ADE severity, drug–drug interactions,
hypoglycemia risk) come from fixed rules and public drug databases (SIDER, RxNorm, RxClass,
RxNav). The LLM only explains results that are already computed, so it cannot invent an
interaction or miss a serious side effect.

## Setup notes

- **SIDER data** is not included in this repository (large files, CC BY-NC-SA licence).
  Download it as described in `sider/README.md`. Without it, the app falls back to
  RxNorm/RxClass plus the built-in rule table.
- **API keys** go in `.env` (copy `.env.example`). Never commit `.env`.
- **Tests:** `python -m unittest discover -s tests`

## Data and privacy

`EHR_Diabetic_Patients_MultiMed.xlsx` is a **synthetic** demo EHR. It contains no real
patients. Check-in outputs (`responses/ade_survey_*.json`, and the legacy apps'
`patient_responses_*.json`) are written at runtime and are excluded from version control by
`.gitignore`. The symptom check-in shows a patient only their own name, never other patients.

## Related publication

*Patient-Specific Adverse Drug Event Questionnaires Generated by LLMs* — IEEE Healthcon 2026.
The companion evaluation harness lives in
[t2dm-safety-eval-harness](https://github.com/mukeshshubhpatel/t2dm-safety-eval-harness).

## Author

**Mukesh Kumar Patel** — [Portfolio](https://mukeshshubhpatel.github.io/Website/) ·
[LinkedIn](https://www.linkedin.com/in/mukesh-patel-413765154/) ·
[Google Scholar](https://scholar.google.com/citations?user=WOQbbZcAAAAJ&hl=en)
