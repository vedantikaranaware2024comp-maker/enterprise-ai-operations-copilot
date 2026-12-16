"""Shared enterprise visual design system, CSS styling, and Plotly chart formatting."""

from __future__ import annotations

from typing import Optional

import plotly.graph_objects as go
import streamlit as st

ENTERPRISE_PALETTE = [
    "#0F766E",  # Primary Teal
    "#1E3A5F",  # Deep Enterprise Navy
    "#2563EB",  # Restrained Cobalt Blue
    "#64748B",  # Neutral Slate
    "#0284C7",  # Sky Steel
    "#334155",  # Charcoal Slate
]

ENTERPRISE_CSS = """
<style>
    /* Global layout & typography */
    .block-container {
        padding-top: 1.75rem;
        padding-bottom: 2.5rem;
        max-width: 1320px;
    }

    /* Deep Navy Sidebar */
    section[data-testid="stSidebar"] {
        background-color: #0F172A;
        border-right: 1px solid #1E293B;
    }
    section[data-testid="stSidebar"] * {
        color: #E2E8F0;
    }
    section[data-testid="stSidebar"] .stRadio label {
        padding: 0.28rem 0.4rem;
        border-radius: 4px;
        font-size: 0.90rem;
    }
    section[data-testid="stSidebar"] .stRadio label:hover {
        background-color: #1E293B;
    }
    section[data-testid="stSidebar"] hr {
        border-color: #1E293B;
        margin: 0.75rem 0;
    }
    section[data-testid="stSidebar"] button {
        background-color: #1E293B !important;
        color: #F8FAFC !important;
        border: 1px solid #334155 !important;
        border-radius: 5px !important;
    }
    section[data-testid="stSidebar"] button:hover {
        border-color: #0F766E !important;
        background-color: #0F766E !important;
    }

    /* Metric KPI Cards */
    div[data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 3px solid #0F766E;
        border-radius: 6px;
        padding: 0.85rem 1rem;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }
    div[data-testid="stMetricLabel"] {
        font-size: 0.80rem;
        font-weight: 600;
        color: #475569;
        text-transform: uppercase;
        letter-spacing: 0.03em;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.55rem;
        font-weight: 700;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
    }

    /* Expanders & Tabs */
    div[data-testid="stExpander"] {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 6px;
    }
    button[data-baseweb="tab"] {
        font-weight: 600;
        color: #334155;
    }

    /* Clean Page Headers & Containers */
    .eoc-header {
        border-bottom: 1px solid #E2E8F0;
        padding-bottom: 0.75rem;
        margin-bottom: 1.25rem;
    }
    .eoc-title {
        font-size: 1.65rem;
        font-weight: 700;
        color: #0F172A;
        margin: 0;
        line-height: 1.25;
    }
    .eoc-subtitle {
        font-size: 0.92rem;
        color: #475569;
        margin-top: 0.3rem;
        margin-bottom: 0;
    }
    .eoc-badge {
        display: inline-block;
        padding: 0.18rem 0.55rem;
        font-size: 0.75rem;
        font-weight: 600;
        border-radius: 4px;
        background-color: #F0FDFA;
        color: #0F766E;
        border: 1px solid #CCFBF1;
        margin-top: 0.45rem;
    }
    .eoc-sidebar-card {
        background-color: #1E293B;
        border: 1px solid #334155;
        border-radius: 6px;
        padding: 0.75rem 0.85rem;
        margin-bottom: 0.65rem;
    }
    .eoc-provenance {
        font-size: 0.78rem;
        color: #64748B;
        border-top: 1px solid #E2E8F0;
        padding-top: 0.6rem;
        margin-top: 1.25rem;
    }
</style>
"""


def inject_enterprise_theme() -> None:
    """Inject enterprise CSS tokens once per page render."""
    st.markdown(ENTERPRISE_CSS, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str, badge: Optional[str] = None) -> None:
    """Render a consistent enterprise page header with title, subtitle, and optional badge."""
    st.header(title)
    badge_html = f'<div class="eoc-badge">{badge}</div>' if badge else ""
    st.markdown(
        f'<div class="eoc-header">'
        f'<p class="eoc-subtitle">{subtitle}</p>'
        f'{badge_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_provenance_footer(text: str) -> None:
    """Render a clean data-source attribution footer."""
    st.markdown(f'<div class="eoc-provenance">{text}</div>', unsafe_allow_html=True)


def apply_chart_style(
    fig: go.Figure,
    title: str,
    x_title: str = "",
    y_title: str = "",
    height: int = 360,
    is_pie: bool = False,
) -> go.Figure:
    """Apply consistent enterprise styling to Plotly figures."""
    layout_kwargs = dict(
        title=dict(text=title, font=dict(size=14, color="#0F172A", family="sans-serif"), x=0.0),
        height=height,
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color="#334155", size=12),
        margin=dict(t=52, l=18, r=18, b=32),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, title=None),
    )
    if not is_pie:
        layout_kwargs["xaxis"] = dict(title=x_title, showgrid=False, linecolor="#CBD5E1", automargin=True)
        layout_kwargs["yaxis"] = dict(title=y_title, gridcolor="#E2E8F0", zerolinecolor="#CBD5E1", automargin=True)
    fig.update_layout(**layout_kwargs)
    return fig
