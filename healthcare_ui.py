"""Shared healthcare UI helpers for the patient and clinician dashboards."""

from __future__ import annotations

import html

import streamlit as st


def inject_theme(mode: str = "default") -> None:
    """Inject a shared healthcare visual system."""
    accent = {
        "patient": "#0f766e",
        "clinician": "#1d4ed8",
    }.get(mode, "#0f766e")

    st.markdown(
        f"""
        <style>
        :root {{
            --hc-bg: #f4f8fb;
            --hc-surface: rgba(255, 255, 255, 0.92);
            --hc-surface-strong: #ffffff;
            --hc-border: rgba(15, 23, 42, 0.10);
            --hc-text: #0f172a;
            --hc-muted: #5b6476;
            --hc-accent: {accent};
            --hc-accent-strong: color-mix(in srgb, {accent} 90%, #000 10%);
            --hc-accent-soft: color-mix(in srgb, {accent} 14%, white 86%);
            --hc-success: #0f766e;
            --hc-warn: #b45309;
            --hc-danger: #b91c1c;
            --hc-shadow: 0 16px 40px rgba(15, 23, 42, 0.08);
            --hc-radius: 18px;
            --hc-radius-sm: 12px;
        }}

        .stApp {{
            background:
                radial-gradient(circle at top left, rgba(15, 118, 110, 0.10), transparent 32%),
                radial-gradient(circle at top right, rgba(29, 78, 216, 0.08), transparent 28%),
                linear-gradient(180deg, #f8fbfd 0%, #edf4f8 100%);
            color: var(--hc-text);
        }}

        .block-container {{
            padding-top: 1.1rem;
            padding-bottom: 1.25rem;
            max-width: 1280px;
        }}

        section[data-testid="stSidebar"] {{
            background: linear-gradient(180deg, #0b1f33 0%, #0f2941 100%);
            border-right: 1px solid rgba(255, 255, 255, 0.08);
        }}

        section[data-testid="stSidebar"] * {{
            color: rgba(255, 255, 255, 0.94);
        }}

        section[data-testid="stSidebar"] .stButton button {{
            width: 100%;
        }}

        .hc-hero {{
            border: 1px solid var(--hc-border);
            border-radius: 24px;
            background: linear-gradient(135deg, rgba(255,255,255,0.95), rgba(255,255,255,0.80));
            box-shadow: var(--hc-shadow);
            padding: 0.9rem 1rem;
            margin-bottom: 0.8rem;
            position: relative;
            overflow: hidden;
        }}

        .hc-hero::after {{
            content: "";
            position: absolute;
            inset: 0;
            background: linear-gradient(120deg, color-mix(in srgb, var(--hc-accent) 16%, transparent 84%), transparent 35%);
            pointer-events: none;
        }}

        .hc-hero-grid {{
            display: grid;
            grid-template-columns: 1.7fr auto;
            gap: 0.75rem;
            align-items: end;
            position: relative;
            z-index: 1;
        }}

        .hc-kicker {{
            text-transform: uppercase;
            letter-spacing: 0.14em;
            font-size: 0.68rem;
            font-weight: 700;
            color: var(--hc-accent-strong);
            margin: 0 0 0.22rem 0;
        }}

        .hc-title {{
            font-size: clamp(1.35rem, 1.8vw, 2.05rem);
            font-weight: 800;
            line-height: 1.05;
            margin: 0;
            color: var(--hc-text);
        }}

        .hc-subtitle {{
            margin: 0.38rem 0 0 0;
            color: var(--hc-muted);
            font-size: 0.9rem;
            max-width: 70ch;
        }}

        .hc-badges {{
            display: flex;
            gap: 0.35rem;
            flex-wrap: wrap;
            justify-content: flex-end;
        }}

        .hc-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.34rem 0.62rem;
            border-radius: 999px;
            background: var(--hc-accent-soft);
            color: var(--hc-accent-strong);
            border: 1px solid color-mix(in srgb, var(--hc-accent) 24%, white 76%);
            font-size: 0.76rem;
            font-weight: 700;
            white-space: nowrap;
        }}

        .hc-panel {{
            border: 1px solid var(--hc-border);
            border-radius: var(--hc-radius);
            background: var(--hc-surface);
            box-shadow: var(--hc-shadow);
            padding: 1rem 1.05rem;
            margin-bottom: 0.9rem;
        }}

        .hc-panel-soft {{
            background: rgba(255, 255, 255, 0.76);
        }}

        .hc-panel-title {{
            font-size: 1rem;
            font-weight: 800;
            margin: 0 0 0.2rem 0;
            color: var(--hc-text);
        }}

        .hc-panel-text {{
            margin: 0;
            color: var(--hc-muted);
            font-size: 0.92rem;
        }}

        .hc-metric-card {{
            border: 1px solid var(--hc-border);
            border-radius: 16px;
            background: var(--hc-surface-strong);
            box-shadow: 0 8px 18px rgba(15, 23, 42, 0.05);
            padding: 0.85rem 0.95rem;
        }}

        .hc-metric-label {{
            font-size: 0.78rem;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: var(--hc-muted);
            margin-bottom: 0.25rem;
        }}

        .hc-metric-value {{
            font-size: 1.45rem;
            font-weight: 800;
            line-height: 1.1;
            color: var(--hc-text);
        }}

        .hc-metric-desc {{
            margin-top: 0.2rem;
            color: var(--hc-muted);
            font-size: 0.83rem;
        }}

        .hc-section-heading {{
            display: flex;
            flex-direction: column;
            gap: 0.1rem;
            margin: 0.2rem 0 0.65rem 0;
        }}

        .hc-section-heading h2,
        .hc-section-heading h3 {{
            margin: 0;
            color: var(--hc-text);
        }}

        .hc-section-heading .hc-panel-text {{
            margin: 0;
        }}

        div[data-testid="stMetric"] {{
            background: rgba(255,255,255,0.92);
            border: 1px solid var(--hc-border);
            border-radius: 16px;
            padding: 0.7rem 0.85rem;
            box-shadow: 0 8px 18px rgba(15, 23, 42, 0.04);
        }}

        div[data-testid="stMetric"] label {{
            color: var(--hc-muted) !important;
            font-size: 0.75rem !important;
            text-transform: uppercase;
            letter-spacing: 0.08em;
        }}

        div[data-testid="stMetric"] [data-testid="metric-container"] {{
            gap: 0.15rem;
        }}

        button[kind="primary"], .stButton button {{
            border-radius: 12px !important;
            border: 1px solid color-mix(in srgb, var(--hc-accent) 28%, white 72%) !important;
            font-weight: 700 !important;
        }}

        button[kind="primary"] {{
            background: linear-gradient(135deg, var(--hc-accent) 0%, var(--hc-accent-strong) 100%) !important;
            color: white !important;
        }}

        .stTextInput input,
        .stNumberInput input,
        .stTextArea textarea,
        .stSelectbox div[data-baseweb="select"],
        .stMultiSelect div[data-baseweb="select"],
        .stRadio [role="radiogroup"],
        .stSlider [data-baseweb="slider"] {{
            border-radius: 12px !important;
        }}

        .stTextInput input,
        .stNumberInput input,
        .stTextArea textarea {{
            background: rgba(255, 255, 255, 0.95) !important;
            border: 1px solid rgba(15, 23, 42, 0.14) !important;
        }}

        div[data-testid="stDataFrame"],
        div[data-testid="stTable"] {{
            border-radius: 16px;
            overflow: hidden;
            border: 1px solid var(--hc-border);
            background: white;
            box-shadow: 0 8px 18px rgba(15, 23, 42, 0.05);
        }}

        div[data-testid="stExpander"] {{
            border: 1px solid var(--hc-border);
            border-radius: 16px;
            background: rgba(255,255,255,0.74);
            box-shadow: 0 8px 18px rgba(15, 23, 42, 0.03);
        }}

        hr {{
            border-color: rgba(15, 23, 42, 0.10);
        }}

        @media (max-width: 780px) {{
            .hc-hero-grid {{
                grid-template-columns: 1fr;
            }}

            .hc-badges {{
                justify-content: flex-start;
            }}

            .block-container {{
                padding-left: 0.85rem;
                padding-right: 0.85rem;
            }}

            .hc-title {{
                font-size: 1.45rem;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str, badges: list[str] | tuple[str, ...] = ()) -> None:
    badge_html = "".join(f"<span class='hc-pill'>{html.escape(str(badge))}</span>" for badge in badges)
    st.markdown(
        f"""
        <div class="hc-hero">
            <div class="hc-hero-grid">
                <div>
                    <p class="hc-kicker">Healthcare platform</p>
                    <h1 class="hc-title">{html.escape(title)}</h1>
                    <p class="hc-subtitle">{html.escape(subtitle)}</p>
                </div>
                <div class="hc-badges">{badge_html}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_compact_page_header(title: str, subtitle: str, badges: list[str] | tuple[str, ...] = ()) -> None:
    badge_html = "".join(f"<span class='hc-pill'>{html.escape(str(badge))}</span>" for badge in badges)
    st.markdown(
        f"""
        <div class="hc-hero" style="padding: 0.68rem 0.85rem; margin-bottom: 0.6rem; border-radius: 18px;">
            <div class="hc-hero-grid" style="grid-template-columns: 1.4fr auto; gap: 0.55rem; align-items: center;">
                <div>
                    <p class="hc-kicker" style="margin-bottom: 0.12rem;">Healthcare platform</p>
                    <h1 class="hc-title" style="font-size: clamp(1.1rem, 1.4vw, 1.65rem);">{html.escape(title)}</h1>
                    <p class="hc-subtitle" style="margin-top: 0.24rem; font-size: 0.83rem;">{html.escape(subtitle)}</p>
                </div>
                <div class="hc-badges">{badge_html}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_section_header(title: str, subtitle: str | None = None) -> None:
    subtitle_html = f"<p class='hc-panel-text'>{html.escape(subtitle)}</p>" if subtitle else ""
    st.markdown(
        f"""
        <div class="hc-section-heading">
            <h2>{html.escape(title)}</h2>
            {subtitle_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_metric_card(label: str, value: str, description: str = "") -> None:
    st.markdown(
        f"""
        <div class="hc-metric-card">
            <div class="hc-metric-label">{html.escape(label)}</div>
            <div class="hc-metric-value">{html.escape(value)}</div>
            <div class="hc-metric-desc">{html.escape(description)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
