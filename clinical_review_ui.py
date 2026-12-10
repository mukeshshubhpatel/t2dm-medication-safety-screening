"""Streamlit views for the clinical portal: check-in review and the medication safety panel."""
from __future__ import annotations

from urllib.parse import quote

import streamlit as st

import ui_theme as ui
from clinical_logic import (anticholinergic_burden, find_interactions, hypoglycemia_risk,
                            possible_cascades, sedative_load)
from survey_review import answer_rows, load_surveys, possible_culprits

TRIAGE_KIND = {"URGENT": "red", "REVIEW": "amber", "ROUTINE": "green"}


def inject_review_styles():
    """Kept for backwards compatibility; styling now lives in ui_theme.inject()."""
    return None


# ── Medication safety ────────────────────────────────────────────────────────

def safety_data(med_names: list[str], age=None, conditions=()) -> dict:
    med_names = [m for m in med_names if m]
    return {
        "ix": find_interactions(med_names),
        "acb": anticholinergic_burden(med_names),
        "sed": sedative_load(med_names),
        "casc": possible_cascades(med_names),
        "hypo": hypoglycemia_risk(med_names, age=age, conditions=conditions),
    }


def safety_kpis(d: dict, first: dict | None = None) -> list[dict]:
    major = sum(1 for i in d["ix"] if i["severity"] == "Major")
    items = [first] if first else []
    items += [
        {"label": "Drug interactions", "value": len(d["ix"]),
         "kind": "red" if major else ("amber" if d["ix"] else "green"),
         "desc": f"{major} major" if d["ix"] else "None found by the rules"},
        {"label": "Hypoglycemia risk", "value": d["hypo"]["level"].title(),
         "kind": ui.LEVEL_KIND[d["hypo"]["level"]], "desc": f"Score {d['hypo']['score']} of 12"},
        {"label": "Anticholinergic burden", "value": f"ACB {d['acb']['score']}",
         "kind": "red" if d["acb"]["score"] >= 3 else ("amber" if d["acb"]["score"] else "green"),
         "desc": "Score 3 or more is clinically relevant"},
    ]
    if not first:
        items.append({"label": "Sedating medicines", "value": d["sed"]["count"],
                      "kind": "red" if d["sed"]["count"] >= 3 else ("amber" if d["sed"]["count"] else "green"),
                      "desc": ", ".join(d["sed"]["drugs"]) or "None"})
    return items


def _interaction_html(ix: list[dict]) -> str:
    if not ix:
        return "<p class='ms-empty'>No interactions found by the rule set.</p>"
    return "<ul class='ms-list'>" + "".join(
        f"<li><div>{ui.level_chip(i['severity'].upper(), i['severity'])}</div><div><div class='lead'>{ui.esc(i['pair'])}</div>"
        f"<div class='muted'>{ui.esc(i['mechanism'])}</div><div class='muted'><b>Action:</b> {ui.esc(i['recommendation'])}</div></div></li>"
        for i in ix) + "</ul>"


def _cascade_html(casc: list[dict]) -> str:
    if not casc:
        return "<p class='ms-empty'>No known cascade patterns in this medication list.</p>"
    return "<ul class='ms-list'>" + "".join(
        f"<li><div><div class='lead'>{ui.esc(c['pattern'])}</div><div class='muted'>{ui.esc(', '.join(c['index_drugs']))} "
        f"&rarr; {ui.esc(', '.join(c['added_drugs']))}. Check whether the second drug was started to treat a side effect "
        f"of the first.</div></div></li>" for c in casc) + "</ul>"


def _factors_html(d: dict) -> str:
    rows = [("Hypoglycemia", f) for f in d["hypo"]["factors"]]
    rows += [("Anticholinergic", f"{m} (ACB {s})") for m, s in d["acb"]["items"]]
    if d["sed"]["count"]:
        rows.append(("Sedation", f"{d['sed']['count']} sedating medicine(s): {', '.join(d['sed']['drugs'])}"))
    if not rows:
        return "<p class='ms-empty'>No additional risk factors identified.</p>"
    return "<ul class='ms-list'>" + "".join(
        f"<li><div style='min-width:118px'>{ui.chip(k, 'gray')}</div><div>{ui.esc(v)}</div></li>" for k, v in rows) + "</ul>"


def render_safety_cards(d: dict, columns: bool = True):
    if not d["ix"] and not d["casc"] and not d["hypo"]["factors"] and not d["acb"]["items"] and not d["sed"]["count"]:
        ui.card("No safety signals", "<p class='ms-empty' style='margin:0'>No drug interactions, prescribing cascades "
                "or added risk factors were found by the rule set for this medication list.</p>")
        return
    major = sum(1 for i in d["ix"] if i["severity"] == "Major")
    blocks = [("Drug interactions", _interaction_html(d["ix"]), f"{len(d['ix'])} found · {major} major"),
              ("Possible prescribing cascades", _cascade_html(d["casc"]), f"{len(d['casc'])} found"),
              ("Risk factors", _factors_html(d), "")]
    if columns:
        c1, c2 = st.columns(2, gap="medium")
        with c1:
            ui.card(*blocks[0])
        with c2:
            ui.card(*blocks[1])
            ui.card(*blocks[2])
    else:
        for b in blocks:
            ui.card(*b)


def render_medication_safety(med_names: list[str], age=None, conditions=(), title="Medication safety review"):
    """Safety KPIs + detail cards (used on the Medications page)."""
    if not [m for m in med_names if m]:
        return
    d = safety_data(med_names, age, conditions)
    ui.section(title)
    ui.kpis(safety_kpis(d))
    render_safety_cards(d, columns=True)


# ── Check-in review ──────────────────────────────────────────────────────────

def _selected_file(surveys: list[dict], state_key: str) -> str:
    qp = st.query_params.get("checkin")
    if qp and any(s["_file"] == qp for s in surveys):
        st.session_state[state_key] = qp
    return st.session_state.get(state_key) or surveys[0]["_file"]


def render_survey_queue_sidebar(surveys: list[dict], selected: str):
    counts = {k: sum(s["triage"] == k for s in surveys) for k in ("URGENT", "REVIEW", "ROUTINE")}
    items = []
    for s in surveys:
        kind = TRIAGE_KIND[s["triage"]]
        active = " active" if s["_file"] == selected else ""
        n_pos = sum(1 for m in s.get("modules", []) if m.get("answer") == "Yes")
        items.append(
            f"<a href='?checkin={quote(s['_file'])}' target='_self'><div class='ms-qitem {kind}{active}'>"
            f"<div class='ms-qtop'><span class='ms-qname'>{ui.esc(s.get('patient_name') or s.get('patient_id'))}</span>"
            f"{ui.chip(s['triage'].title(), kind)}</div>"
            f"<div class='ms-qmeta'>{ui.esc(s.get('patient_id', ''))} · {ui.esc(ui.fmt_time(s.get('submitted_at')))}"
            f" · {n_pos} reported</div></div></a>")
    with st.sidebar:
        st.markdown(
            "<div class='ms-side-title'>Check-in queue</div><div class='ms-side-stats'>"
            f"<div class='ms-side-stat red'><b>{counts['URGENT']}</b><span>Urgent</span></div>"
            f"<div class='ms-side-stat amber'><b>{counts['REVIEW']}</b><span>Review</span></div>"
            f"<div class='ms-side-stat green'><b>{counts['ROUTINE']}</b><span>Routine</span></div></div>"
            f"<div class='ms-queue'>{''.join(items) or '<p class=ms-empty>No check-ins yet.</p>'}</div>",
            unsafe_allow_html=True)


def _answers_table(survey: dict) -> str:
    rows = answer_rows(survey)
    if not rows:
        return "<p class='ms-empty'>No questions were answered.</p>"
    kind = {"Yes": "red", "Not sure": "amber", "No": "gray"}
    body = []
    for r in rows:
        detail = " · ".join(x for x in (
            f"How bad: {r['How bad']}" if r["How bad"] else "",
            f"Still happening: {r['Still happening']}" if r["Still happening"] else "",
            f"Needed care: {r['Needed care']}" if r["Needed care"] else "",
            r["Other detail"]) if x)
        tier = ui.chip("Serious", "red") if r["Tier"] == "serious" else ui.chip("Routine", "gray")
        meds = "".join(ui.chip(m.strip(), "brand") for m in r["Possible culprit drugs"].split(",") if m.strip())
        body.append(
            f"<tr class='{'pos' if r['Answer'] == 'Yes' else ''}'><td class='q'>{ui.esc(r['Question'])}"
            + (f"<div class='sub'>{ui.esc(detail)}</div>" if detail else "")
            + f"</td><td>{ui.chip(r['Answer'], kind.get(r['Answer'], 'gray'))}</td><td>{tier}</td>"
            f"<td><div class='ms-chips'>{meds}</div></td></tr>")
    return ("<div class='ms-table-wrap'><table class='ms-table'><thead><tr><th>Question</th><th>Answer</th><th>Tier</th>"
            "<th>Linked medications</th></tr></thead><tbody>" + "".join(body) + "</tbody></table></div>")


def _culprits_html(culprits: dict) -> str:
    if not culprits:
        return "<p class='ms-empty'>No symptoms were reported.</p>"
    return "<ul class='ms-list'>" + "".join(
        f"<li><div style='flex:1'><div class='lead'>{ui.esc(med)}</div><div class='muted'>{ui.esc(', '.join(syms))}</div></div>"
        f"<div>{ui.chip(f'{len(syms)} symptom' + ('s' if len(syms) > 1 else ''), 'red' if len(syms) > 1 else 'amber')}</div></li>"
        for med, syms in culprits.items()) + "</ul>"


def render_survey_review(find_patient, state_key: str = "cr_selected_file"):
    surveys = load_surveys()
    ui.app_bar("Clinical portal")
    ui.page_head("Check-in review", "Patient-reported symptoms screened against each patient's medication list.",
                 eyebrow="Symptom surveillance")
    if not surveys:
        with st.sidebar:
            st.markdown("<div class='ms-side-title'>Check-in queue</div><p class='ms-empty'>No check-ins yet.</p>",
                        unsafe_allow_html=True)
        ui.card("No check-ins yet", "<p class='ms-empty'>Submitted patient check-ins will appear here, most urgent first.</p>")
        return
    selected = _selected_file(surveys, state_key)
    survey = next((s for s in surveys if s["_file"] == selected), surveys[0])
    render_survey_queue_sidebar(surveys, survey["_file"])

    patient = find_patient(survey.get("patient_id", "")) or {}
    banner_patient = {"name": survey.get("patient_name") or patient.get("name"), "patient_id": survey.get("patient_id"),
                      **{k: patient.get(k) for k in ("age", "gender", "diabetes_type", "medications", "conditions")}}
    banner_patient["conditions"] = banner_patient.get("conditions") or []
    kind = TRIAGE_KIND[survey["triage"]]
    side = (ui.chip(survey["triage"].title() + " priority", kind, dot=True)
            + f"<span class='ms-time'>Submitted {ui.esc(ui.fmt_time(survey.get('submitted_at')))}</span>")
    ui.patient_banner(banner_patient, side_html=side)

    meds = [m.get("name", "") for m in patient.get("medications", [])] or sorted(
        {d for m in survey.get("modules", []) for d in m.get("triggering_medications", [])})
    d = safety_data(meds, patient.get("age"), patient.get("conditions", []))
    modules = survey.get("modules", [])
    n_pos = sum(1 for m in modules if m.get("answer") == "Yes")
    n_serious = sum(1 for m in modules if m.get("answer") == "Yes" and m.get("tier") == "serious")
    ui.kpis(safety_kpis(d, first={
        "label": "Symptoms reported", "value": f"{n_pos} of {len(modules)}",
        "kind": "red" if n_serious else ("amber" if n_pos else "green"),
        "desc": f"{n_serious} serious" if n_pos else "No symptoms reported"}))

    left, right = st.columns([1.7, 1], gap="medium")
    with left:
        concern = (survey.get("main_concern") or "").strip()
        if concern:
            ui.callout("Patient's main concern", concern)
        ui.card("Survey answers", _answers_table(survey), count=f"{n_pos} positive · {len(modules)} asked")
        notes = (survey.get("additional_notes") or "").strip()
        if notes:
            ui.card("Other notes from the patient", f"<p style='margin:0'>{ui.esc(notes)}</p>")
    with right:
        reasons = "".join(ui.chip(r, kind) for r in survey["triage_reasons"])
        ui.card("Why this priority", f"<div class='ms-reasons'>{reasons}</div>")
        ui.card("Medications linked to symptoms", _culprits_html(possible_culprits(survey)))
        st.download_button("Download review note", build_note(survey, patient, possible_culprits(survey)),
                           file_name=f"checkin_review_{survey.get('patient_id', '')}.txt", width="stretch",
                           type="primary")

    ui.section("Medication safety review")
    render_safety_cards(d, columns=True)
    ui.footer("Rule-based screening aid for clinician review. It does not replace clinical judgement or a validated "
              "risk model.")


def build_note(survey: dict, patient: dict, culprits: dict) -> str:
    lines = [f"Symptom check-in review - {survey.get('patient_name') or patient.get('name', '')} "
             f"({survey.get('patient_id', '')})",
             f"Submitted: {ui.fmt_time(survey.get('submitted_at'))}",
             f"Triage: {survey['triage']} ({'; '.join(survey['triage_reasons'])})", ""]
    if survey.get("main_concern"):
        lines += [f"Main concern: {survey['main_concern']}", ""]
    lines.append("Positive or unsure answers:")
    pos = [r for r in answer_rows(survey) if r["Answer"] in ("Yes", "Not sure")]
    lines += [f"- {r['Question']} -> {r['Answer']}"
              + (f" (how bad: {r['How bad']}; still happening: {r['Still happening']}; needed care: {r['Needed care']})"
                 if r["How bad"] else "") + (f" [linked: {r['Possible culprit drugs']}]" if r['Possible culprit drugs'] else "")
              for r in pos] or ["- none"]
    if culprits:
        lines += ["", "Medications linked to reported symptoms:"] + [f"- {m}: {', '.join(s)}" for m, s in culprits.items()]
    meds = [m.get("name", "") for m in patient.get("medications", [])]
    if meds:
        ix = find_interactions(meds)
        lines += ["", "Rule-based interactions:"] + ([f"- [{i['severity']}] {i['pair']}: {i['mechanism']}" for i in ix] or ["- none"])
        for c in possible_cascades(meds):
            lines.append(f"- Possible cascade: {c['pattern']}")
    lines += ["", "Screening aid only; clinical judgement required."]
    return "\n".join(lines)
