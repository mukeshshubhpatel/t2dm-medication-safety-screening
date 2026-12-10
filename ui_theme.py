"""Design system for the T2DM medication-safety apps (clinical portal, patient portal, check-in).

One stylesheet + small HTML components, so every page shares the same spacing, type scale,
colours and card geometry. Components return/emit a single HTML block each, which keeps
grids aligned (Streamlit cannot wrap separate elements in one <div>).
"""
from __future__ import annotations

import html
from datetime import datetime

import streamlit as st

APP_NAME = "MedSafe T2DM"

ACCENTS = {
    "clinician": {"brand": "#1d4ed8", "brand_strong": "#1e3a8a", "brand_soft": "#eff4ff", "brand_line": "#c7d7fe"},
    "patient": {"brand": "#0f766e", "brand_strong": "#134e4a", "brand_soft": "#ecfdf8", "brand_line": "#a7e8d8"},
}

LEVEL_KIND = {"HIGH": "red", "URGENT": "red", "MAJOR": "red", "MODERATE": "amber", "REVIEW": "amber",
              "LOW": "green", "ROUTINE": "green", "NONE": "gray", "MINOR": "gray"}


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def inject(mode: str = "clinician") -> None:
    a = ACCENTS.get(mode, ACCENTS["clinician"])
    base_size = "16px" if mode == "patient" else "15px"
    css = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
:root {
  --brand: %(brand)s; --brand-strong: %(brand_strong)s; --brand-soft: %(brand_soft)s; --brand-line: %(brand_line)s;
  --ink: #0f172a; --ink-2: #334155; --muted: #64748b; --faint: #94a3b8;
  --line: #e5e9f0; --line-2: #eef1f6; --bg: #f5f7fb; --surface: #ffffff;
  --red: #b42318; --red-bg: #fef3f2; --red-line: #fecdca;
  --amber: #b54708; --amber-bg: #fffaeb; --amber-line: #fedf89;
  --green: #067647; --green-bg: #ecfdf3; --green-line: #abefc6;
  --gray: #475467; --gray-bg: #f2f4f7; --gray-line: #e4e7ec;
  --r-lg: 14px; --r-md: 10px; --r-sm: 8px;
  --shadow: 0 1px 2px rgba(16,24,40,.05), 0 1px 3px rgba(16,24,40,.06);
  --shadow-lg: 0 4px 16px rgba(16,24,40,.08);
  --base: %(base)s;
}
html, body, .stApp, .stApp button, .stApp input, .stApp textarea, .stApp select {
  font-family: 'Inter', -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif !important;
}
.stApp { background: var(--bg) !important; color: var(--ink); font-size: var(--base); }
.stApp p, .stApp li { font-size: var(--base); line-height: 1.55; }
[data-testid="stIconMaterial"], .material-symbols-rounded { font-family: 'Material Symbols Rounded' !important; }

/* Streamlit chrome */
header[data-testid="stHeader"] { background: rgba(255,255,255,.92) !important; backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--line) !important; height: 3.4rem !important; }
[data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stMainMenu"],
[data-testid="stDecoration"], [data-testid="stStatusWidget"], .stDeployButton, #MainMenu, footer { display: none !important; }
[data-testid="stTopNav"] { gap: .25rem; }
[data-testid="stTopNav"] a { border-radius: 999px !important; padding: .35rem .9rem !important; }
[data-testid="stTopNav"] a span, [data-testid="stTopNav"] a p { font-size: 14px !important; font-weight: 550; color: var(--ink-2) !important; }
[data-testid="stTopNav"] a[aria-current="page"], [data-testid="stTopNav"] a[aria-selected="true"] { background: var(--brand-soft) !important; }
[data-testid="stTopNav"] a[aria-current="page"] span, [data-testid="stTopNav"] a[aria-current="page"] p { color: var(--brand-strong) !important; font-weight: 650; }
[data-testid="stHeaderActionElements"] { display: none !important; }
.block-container { max-width: 1240px !important; padding: 4.6rem 2rem 3rem !important; }
@media (max-width: 760px) { .block-container { padding: 4.2rem 1rem 2rem !important; } }

/* Sidebar */
section[data-testid="stSidebar"] { background: var(--surface) !important; border-right: 1px solid var(--line) !important; }
section[data-testid="stSidebar"] > div { padding-top: 0.6rem; }
section[data-testid="stSidebar"] * { color: var(--ink); }
[data-testid="stSidebarNav"] a, [data-testid="stSidebarNavLink"] { border-radius: var(--r-sm) !important; }
[data-testid="stSidebarNavLink"][aria-current="page"], [data-testid="stSidebarNav"] a[aria-current="page"] {
  background: var(--brand-soft) !important; }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color: var(--brand-strong) !important; font-weight: 600; }

/* Top navigation (st.navigation position="top") */
[data-testid="stTopNavLink"], [data-testid="stNavSectionHeader"] { font-weight: 500; }

/* Inputs and buttons */
.stTextInput input, .stTextArea textarea, .stNumberInput input, .stDateInput input {
  border-radius: var(--r-sm) !important; border: 1px solid #d0d5dd !important; background: #fff !important;
  font-size: var(--base) !important; }
.stTextInput input:focus, .stTextArea textarea:focus { border-color: var(--brand) !important;
  box-shadow: 0 0 0 3px var(--brand-soft) !important; }
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
  border-radius: var(--r-sm) !important; font-weight: 600 !important; min-height: 2.5rem;
  border: 1px solid #d0d5dd !important; background: #fff !important; color: var(--ink-2) !important;
  box-shadow: var(--shadow) !important; transition: all .15s ease; }
.stButton > button:hover, .stDownloadButton > button:hover { border-color: var(--brand) !important; color: var(--brand) !important; }
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"], .stDownloadButton > button[kind="primary"] {
  background: var(--brand) !important; border-color: var(--brand) !important; color: #fff !important; }
.stButton > button[kind="primary"]:hover, .stDownloadButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primaryFormSubmit"]:hover { background: var(--brand-strong) !important; color: #fff !important; }
.stButton > button p, .stDownloadButton > button p { font-size: 14px !important; }

/* Radios as segmented pills */
[data-testid="stRadioGroup"], .stRadio [role="radiogroup"] { gap: .45rem !important; flex-wrap: wrap; }
[data-testid="stRadioOption"] { border: 1px solid #d0d5dd; border-radius: 999px; padding: .38rem 1rem !important;
  background: #fff; margin: 0 !important; cursor: pointer; transition: all .12s ease; }
[data-testid="stRadioOption"]:hover { border-color: var(--brand); }
[data-testid="stRadioOption"] > div > div:first-child { display: none !important; }
[data-testid="stRadioOption"] p { margin: 0 !important; font-weight: 550; color: var(--ink-2); }
[data-testid="stRadioOption"][data-selected], [data-testid="stRadioOption"]:has(input:checked) {
  background: var(--brand) !important; border-color: var(--brand) !important; }
[data-testid="stRadioOption"][data-selected] p, [data-testid="stRadioOption"]:has(input:checked) p { color: #fff !important; }
[data-testid="stDateInputField"], [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {
  background: #fff !important; border-radius: var(--r-sm) !important; }
[data-testid="stDateInputField"] { border: 1px solid #d0d5dd !important; }
[data-testid="stProgress"] [role="progressbar"] > div > div > div { background-color: var(--brand) !important; }
[data-testid="stProgress"] p { font-size: 14px !important; color: var(--muted) !important; }
/* Expanders, alerts, dataframes */
[data-testid="stExpander"] { border: 1px solid var(--line) !important; border-radius: var(--r-md) !important;
  background: var(--surface) !important; box-shadow: none !important; }
[data-testid="stExpander"] summary p { font-weight: 600; font-size: 14px !important; }
[data-testid="stAlert"] { border-radius: var(--r-md) !important; }
[data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: var(--r-md); overflow: hidden; }
[data-testid="stVerticalBlockBorderWrapper"] { border-radius: var(--r-lg) !important; }
div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div > .ms-card-anchor),
div[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ms-card-anchor) {
  background: var(--surface) !important; border: 1px solid var(--line) !important; border-radius: var(--r-lg) !important;
  box-shadow: var(--shadow); padding: 1.05rem 1.15rem !important; margin-bottom: .35rem; }
[data-testid="stElementContainer"]:has(.ms-card-anchor) { display: none !important; }

/* ── Components ─────────────────────────────────────────────── */
.ms-appbar { display:flex; align-items:center; justify-content:space-between; gap:1rem; margin: 0 0 1.25rem; }
.ms-brand { display:flex; align-items:center; gap:.7rem; }
.ms-logo { width:38px; height:38px; border-radius:10px; background: linear-gradient(135deg, var(--brand), var(--brand-strong));
  display:flex; align-items:center; justify-content:center; color:#fff; font-weight:800; font-size:15px; letter-spacing:-.02em;
  box-shadow: 0 4px 10px color-mix(in srgb, var(--brand) 35%%, transparent); }
.ms-brand-name { font-weight:700; font-size:15px; color:var(--ink); line-height:1.1; }
.ms-brand-sub { font-size:12.5px; color:var(--muted); line-height:1.2; }
.ms-appbar-right { display:flex; align-items:center; gap:.5rem; flex-wrap:wrap; justify-content:flex-end; }

.ms-page-head { margin: .2rem 0 1.1rem; }
.ms-eyebrow { font-size:12px; font-weight:600; letter-spacing:.08em; text-transform:uppercase; color:var(--brand); margin:0 0 .25rem; }
.ms-title { font-size: 28px !important; font-weight: 750; letter-spacing:-.02em; color:var(--ink); margin:0; line-height:1.15; }
.ms-subtitle { font-size: 15px; color: var(--muted); margin:.35rem 0 0; max-width: 92ch; }

.ms-card { background:var(--surface); border:1px solid var(--line); border-radius:var(--r-lg); box-shadow:var(--shadow);
  padding: 1.1rem 1.2rem; margin-bottom: 1rem; }
.ms-card-title { display:flex; align-items:center; justify-content:space-between; gap:.6rem; margin:0 0 .75rem; }
.ms-card-title h3 { font-size:15px !important; font-weight:650; color:var(--ink); margin:0 !important; padding:0 !important; letter-spacing:-.005em; }
.ms-card-title .ms-count { font-size:12.5px; color:var(--muted); font-weight:500; }
.ms-section { font-size:13px; font-weight:650; color:var(--ink-2); text-transform:uppercase; letter-spacing:.06em; margin: 1.4rem 0 .6rem; }

.ms-chip { display:inline-flex; align-items:center; gap:.35rem; padding:.18rem .6rem; border-radius:999px; font-size:12.5px;
  font-weight:600; border:1px solid var(--gray-line); background:var(--gray-bg); color:var(--gray); white-space:nowrap; line-height:1.5; }
.ms-chip.red { background:var(--red-bg); color:var(--red); border-color:var(--red-line); }
.ms-chip.amber { background:var(--amber-bg); color:var(--amber); border-color:var(--amber-line); }
.ms-chip.green { background:var(--green-bg); color:var(--green); border-color:var(--green-line); }
.ms-chip.brand { background:var(--brand-soft); color:var(--brand-strong); border-color:var(--brand-line); }
.ms-chip .dot { width:7px; height:7px; border-radius:50%%; background:currentColor; }
.ms-chips { display:flex; flex-wrap:wrap; gap:.4rem; }

.ms-banner { display:grid; grid-template-columns: auto 1fr auto; gap:1rem 1.2rem; align-items:center; }
.ms-avatar { width:54px; height:54px; border-radius:50%%; background: var(--brand-soft); color: var(--brand-strong);
  display:flex; align-items:center; justify-content:center; font-weight:750; font-size:18px; border:1px solid var(--brand-line); }
.ms-banner-name { font-size:21px !important; font-weight:750; letter-spacing:-.015em; margin:0; color:var(--ink); line-height:1.2; }
.ms-banner-meta { display:flex; flex-wrap:wrap; gap:.25rem 1.1rem; margin:.3rem 0 .5rem; font-size:14px; color:var(--muted); }
.ms-banner-meta b { color:var(--ink-2); font-weight:600; }
.ms-banner-side { text-align:right; display:flex; flex-direction:column; align-items:flex-end; gap:.4rem; }
.ms-banner-side .ms-time { font-size:13px; color:var(--muted); }
@media (max-width: 760px) { .ms-banner { grid-template-columns: auto 1fr; } .ms-banner-side { grid-column: 1 / -1; align-items:flex-start; text-align:left; } }

.ms-kpis { display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: .9rem; margin: 0 0 1rem; }
@media (max-width: 980px) { .ms-kpis { grid-template-columns: repeat(2, minmax(0,1fr)); } }
@media (max-width: 520px) { .ms-kpis { grid-template-columns: 1fr; } }
.ms-kpi { background:var(--surface); border:1px solid var(--line); border-radius:var(--r-lg); box-shadow:var(--shadow);
  padding: .95rem 1.05rem; display:flex; flex-direction:column; gap:.35rem; min-height: 116px; position:relative; overflow:hidden; }
.ms-kpi::before { content:""; position:absolute; left:0; top:0; bottom:0; width:4px; background: var(--kpi, var(--line)); }
.ms-kpi.red { --kpi: #f04438; } .ms-kpi.amber { --kpi: #f79009; } .ms-kpi.green { --kpi: #17b26a; } .ms-kpi.gray { --kpi: #d0d5dd; }
.ms-kpi-label { font-size:12.5px; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:.06em; }
.ms-kpi-value { font-size: 26px; font-weight: 750; color: var(--ink); letter-spacing:-.02em; line-height:1.1; }
.ms-kpi.red .ms-kpi-value { color: var(--red); } .ms-kpi.amber .ms-kpi-value { color: var(--amber); }
.ms-kpi.green .ms-kpi-value { color: var(--green); }
.ms-kpi-desc { font-size: 13px; color: var(--muted); margin-top:auto; line-height:1.4; }

.ms-callout { border:1px solid var(--brand-line); background: var(--brand-soft); border-radius: var(--r-md);
  padding: .85rem 1rem; display:flex; gap:.75rem; align-items:flex-start; margin-bottom: 1rem; }
.ms-callout .q { font-size: 26px; line-height: .8; color: var(--brand); font-weight: 800; font-family: Georgia, serif; }
.ms-callout-label { font-size:12px; font-weight:650; text-transform:uppercase; letter-spacing:.06em; color:var(--brand-strong); }
.ms-callout-text { font-size:16px; color:var(--ink); margin-top:.15rem; line-height:1.5; }

.ms-reasons { margin:.1rem 0 0; display:flex; flex-wrap:wrap; gap:.35rem; }

.ms-table { width:100%%; border-collapse: separate; border-spacing:0; font-size:14px; }
.ms-table th { text-align:left; font-size:12px; font-weight:650; color:var(--muted); text-transform:uppercase; letter-spacing:.05em;
  padding:.55rem .7rem; border-bottom:1px solid var(--line); background:#fafbfc; white-space:nowrap; }
.ms-table td { padding:.7rem .7rem; border-bottom:1px solid var(--line-2); vertical-align:top; color:var(--ink-2); }
.ms-table tr:last-child td { border-bottom:none; }
.ms-table tr.pos td { background: #fffdfa; }
.ms-table td.q { color:var(--ink); font-weight:500; min-width: 240px; }
.ms-table .sub { color:var(--muted); font-size:12.5px; margin-top:.2rem; }
.ms-table-wrap { border:1px solid var(--line); border-radius: var(--r-md); overflow:auto; background:#fff; }

.ms-list { list-style:none !important; margin:0 !important; padding:0 !important; }
.ms-list li { margin:0 !important; display:flex; gap:.65rem; padding:.6rem 0; border-bottom:1px solid var(--line-2); font-size:14px; color:var(--ink-2); }
.ms-list li:last-child { border-bottom:none; padding-bottom:0; } .ms-list li:first-child { padding-top:0; }
.ms-list .lead { font-weight:600; color:var(--ink); }
.ms-list .muted { color:var(--muted); font-size:13px; }
.ms-empty { color: var(--muted); font-size: 14px; font-style: normal; }

.ms-grid-2 { display:grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 1rem; }
@media (max-width: 900px) { .ms-grid-2 { grid-template-columns: 1fr; } }
.ms-med { background:var(--surface); border:1px solid var(--line); border-radius:var(--r-lg); box-shadow:var(--shadow);
  padding: 1.05rem 1.15rem; display:flex; flex-direction:column; gap:.8rem; }
.ms-med-head { display:flex; justify-content:space-between; align-items:flex-start; gap:.8rem; }
.ms-med-name { font-size:17px !important; font-weight:700; color:var(--ink); margin:0; letter-spacing:-.01em; }
.ms-med-dose { font-size:13.5px; color:var(--muted); margin-top:.1rem; }
.ms-med-cols { display:grid; grid-template-columns: 1fr 1fr; gap:.8rem; }
@media (max-width: 520px) { .ms-med-cols { grid-template-columns: 1fr; } }
.ms-med-box { border-radius: var(--r-md); padding:.7rem .8rem; background:#fafbfc; border:1px solid var(--line-2); }
.ms-med-box.serious { background: var(--red-bg); border-color: var(--red-line); }
.ms-med-box h4 { font-size:12px !important; font-weight:650 !important; text-transform:uppercase; letter-spacing:.06em;
  color:var(--muted); margin:0 0 .45rem !important; padding:0 !important; }
.ms-med-box.serious h4 { color: var(--red); }
.ms-med-box ul { margin:0; padding-left: 1rem; }
.ms-med-box li { font-size:14px; margin:.15rem 0; color:var(--ink-2); line-height:1.45; }
.ms-med-box li span { color: var(--muted); }

.ms-queue { display:flex; flex-direction:column; gap:.5rem; margin-top:.4rem; }
.ms-queue a { text-decoration:none !important; }
.ms-qitem { display:block; border:1px solid var(--line); border-left:4px solid var(--qc, var(--line)); border-radius: var(--r-md);
  padding:.6rem .75rem; background:#fff; transition: all .12s ease; }
.ms-qitem:hover { border-color: var(--brand-line); box-shadow: var(--shadow); }
.ms-qitem.active { background: var(--brand-soft); border-color: var(--brand-line); border-left-color: var(--qc); }
.ms-qitem.red { --qc:#f04438; } .ms-qitem.amber { --qc:#f79009; } .ms-qitem.green { --qc:#17b26a; }
.ms-qtop { display:flex; justify-content:space-between; align-items:center; gap:.5rem; }
.ms-qname { font-weight:650; font-size:14px; color:var(--ink) !important; }
.ms-qmeta { font-size:12.5px; color:var(--muted) !important; margin-top:.15rem; }
.ms-side-title { font-size:12px; font-weight:650; text-transform:uppercase; letter-spacing:.07em; color:var(--muted) !important; margin: .9rem 0 .2rem; }
.ms-side-stats { display:grid; grid-template-columns: repeat(3,1fr); gap:.4rem; margin:.4rem 0 .2rem; }
.ms-side-stat { border:1px solid var(--line); border-radius: var(--r-sm); padding:.4rem .5rem; text-align:center; }
.ms-side-stat b { display:block; font-size:18px; font-weight:750; }
.ms-side-stat span { font-size:11.5px; color:var(--muted) !important; text-transform:uppercase; letter-spacing:.05em; }
.ms-side-stat.red b { color: var(--red) !important; } .ms-side-stat.amber b { color: var(--amber) !important; }
.ms-side-stat.green b { color: var(--green) !important; }

.ms-step { display:flex; gap:.75rem; align-items:flex-start; margin: 1.6rem 0 .7rem; }
.ms-step-num { flex:none; width:30px; height:30px; border-radius:50%%; background:var(--brand); color:#fff; font-weight:700;
  display:flex; align-items:center; justify-content:center; font-size:14px; }
.ms-step-title { font-size:18px; font-weight:700; color:var(--ink); line-height:1.3; letter-spacing:-.01em; }
.ms-step-hint { font-size:14.5px; color:var(--muted); margin-top:.1rem; }
.ms-qnum { display:inline-block; font-size:12px; font-weight:650; letter-spacing:.06em; text-transform:uppercase;
  color: var(--brand); margin-bottom:.15rem; }
.ms-hero { background: linear-gradient(135deg, var(--brand-soft), #fff 70%%); border:1px solid var(--brand-line);
  border-radius: var(--r-lg); padding: 1.4rem 1.5rem; margin-bottom: 1rem; }
.ms-hero h2 { font-size: 26px !important; font-weight: 750 !important; letter-spacing:-.02em; margin:0 0 .35rem !important; padding:0 !important; color: var(--ink); }
.ms-hero p { margin:0; color: var(--ink-2); font-size: 16px; }
.ms-foot { margin-top: 2rem; padding-top: 1rem; border-top:1px solid var(--line); color: var(--faint); font-size: 12.5px; }
.ms-rag { font-size:14.5px; color: var(--ink-2); }
.ms-rag h1, .ms-rag h2, .ms-rag h3 { font-size:15px !important; margin: .9rem 0 .35rem !important; }
</style>
""" % {**a, "base": base_size}
    # Markdown ends an HTML block at a blank line, so the stylesheet must have none.
    css = "\n".join(line for line in css.splitlines() if line.strip())
    st.markdown(css, unsafe_allow_html=True)


# ── Components ───────────────────────────────────────────────────────────────

def chip(text, kind: str = "gray", dot: bool = False) -> str:
    return f"<span class='ms-chip {kind}'>{'<span class=dot></span>' if dot else ''}{esc(text)}</span>"


def level_chip(level: str, label: str | None = None) -> str:
    return chip(label or level, LEVEL_KIND.get(str(level).upper(), "gray"), dot=True)


def app_bar(subtitle: str, right_html: str = "") -> None:
    """Brand block at the top of the sidebar (the page header bar holds the navigation)."""
    with st.sidebar:
        st.markdown(
            f"<div class='ms-brand' style='margin:.2rem 0 .4rem'><div class='ms-logo'>Rx</div><div>"
            f"<div class='ms-brand-name'>{esc(APP_NAME)}</div><div class='ms-brand-sub'>{esc(subtitle)}</div></div></div>",
            unsafe_allow_html=True)
    if right_html:
        st.markdown(f"<div class='ms-appbar' style='justify-content:flex-end;margin:0 0 .4rem'>"
                    f"<div class='ms-appbar-right'>{right_html}</div></div>", unsafe_allow_html=True)


def brand_header(subtitle: str, right_html: str = "") -> None:
    """Inline brand bar for pages without a sidebar (patient-facing apps)."""
    st.markdown(
        f"<div class='ms-appbar'><div class='ms-brand'><div class='ms-logo'>Rx</div><div>"
        f"<div class='ms-brand-name'>{esc(APP_NAME)}</div><div class='ms-brand-sub'>{esc(subtitle)}</div></div></div>"
        f"<div class='ms-appbar-right'>{right_html}</div></div>", unsafe_allow_html=True)


def step(num: int, title: str, hint: str = "") -> None:
    st.markdown(f"<div class='ms-step'><span class='ms-step-num'>{num}</span><div><div class='ms-step-title'>{esc(title)}</div>"
                + (f"<div class='ms-step-hint'>{esc(hint)}</div>" if hint else "") + "</div></div>", unsafe_allow_html=True)


def _unused_app_bar(subtitle: str, right_html: str = "") -> None:
    st.markdown(
        f"<div class='ms-appbar'><div class='ms-brand'><div class='ms-logo'>Rx</div><div>"
        f"<div class='ms-brand-name'>{esc(APP_NAME)}</div><div class='ms-brand-sub'>{esc(subtitle)}</div></div></div>"
        f"<div class='ms-appbar-right'>{right_html}</div></div>", unsafe_allow_html=True)


def page_head(title: str, subtitle: str = "", eyebrow: str = "") -> None:
    st.markdown(
        "<div class='ms-page-head'>"
        + (f"<p class='ms-eyebrow'>{esc(eyebrow)}</p>" if eyebrow else "")
        + f"<div class='ms-title' role='heading' aria-level='1'>{esc(title)}</div>"
        + (f"<p class='ms-subtitle'>{esc(subtitle)}</p>" if subtitle else "")
        + "</div>", unsafe_allow_html=True)


def section(title: str) -> None:
    st.markdown(f"<div class='ms-section'>{esc(title)}</div>", unsafe_allow_html=True)


def initials(name: str) -> str:
    parts = [p for p in str(name or "").split() if p[:1].isalpha()]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper() if parts else "?"


def fmt_time(ts) -> str:
    try:
        return datetime.fromisoformat(str(ts)).strftime("%b %d, %Y · %H:%M")
    except Exception:
        return str(ts or "")


def patient_banner(patient: dict, side_html: str = "", chips_html: str = "") -> None:
    name = patient.get("name") or patient.get("patient_id", "")
    meta = []
    for label, key in (("ID", "patient_id"), ("Age", "age"), ("Sex", "gender"), ("Diabetes", "diabetes_type")):
        v = patient.get(key)
        if v not in (None, "", "nan"):
            meta.append(f"<span>{label} <b>{esc(v)}</b></span>")
    n_meds = len(patient.get("medications", []) or [])
    if n_meds:
        meta.append(f"<span>Medications <b>{n_meds}</b></span>")
    conds = [c for c in patient.get("conditions", []) if not str(c).lower().startswith("diabetes")]
    chips_html = chips_html + "".join(chip(c, "brand") for c in conds)
    st.markdown(
        f"<div class='ms-card'><div class='ms-banner'><div class='ms-avatar'>{esc(initials(name))}</div>"
        f"<div><div class='ms-banner-name'>{esc(name)}</div><div class='ms-banner-meta'>{''.join(meta)}</div>"
        f"<div class='ms-chips'>{chips_html}</div></div>"
        f"<div class='ms-banner-side'>{side_html}</div></div></div>", unsafe_allow_html=True)


def kpis(items: list[dict]) -> None:
    """items: [{label, value, kind, desc}] rendered in one equal-height grid."""
    cells = "".join(
        f"<div class='ms-kpi {esc(i.get('kind', 'gray'))}'><div class='ms-kpi-label'>{esc(i['label'])}</div>"
        f"<div class='ms-kpi-value'>{esc(i['value'])}</div><div class='ms-kpi-desc'>{esc(i.get('desc', ''))}</div></div>"
        for i in items)
    st.markdown(f"<div class='ms-kpis'>{cells}</div>", unsafe_allow_html=True)


def card(title: str, body_html: str, count: str = "", right_html: str = "") -> None:
    st.markdown(
        f"<div class='ms-card'><div class='ms-card-title'><h3>{esc(title)}</h3>"
        f"<span class='ms-count'>{esc(count)}{right_html}</span></div>{body_html}</div>", unsafe_allow_html=True)


def callout(label: str, text: str) -> None:
    st.markdown(f"<div class='ms-callout'><div class='q'>&ldquo;</div><div><div class='ms-callout-label'>{esc(label)}</div>"
                f"<div class='ms-callout-text'>{esc(text)}</div></div></div>", unsafe_allow_html=True)


def footer(text: str) -> None:
    st.markdown(f"<div class='ms-foot'>{esc(text)}</div>", unsafe_allow_html=True)
