# SIDER Data Folder

Place SIDER TSV/CSV/TXT exports in this folder to enable local ADE lookup in the clinician dashboard.

Source: http://sideeffects.embl.de/

Current local ADE exports:
- `meddra_all_se.tsv` from `http://sideeffects.embl.de/media/download/meddra_all_se.tsv.gz`
- `meddra_freq.tsv` from `http://sideeffects.embl.de/media/download/meddra_freq.tsv.gz`
- `drug_names.tsv`
- `drug_atc.tsv`

The loader will scan:
- `sider/`
- `documents/sider/`

It looks for common column patterns such as:
- drug name columns: `drug_name`, `drug`, `medication`, `name`
- side effect columns: `side_effect`, `adverse_event`, `reaction`, `meddra_concept_name`
- stitch/id columns for multi-file joins

If the files are not present, the dashboard falls back to RxNorm/RxClass enrichment plus the built-in rule table.
