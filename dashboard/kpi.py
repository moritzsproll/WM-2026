"""Gemeinsame KPI-Karten (HTML/CSS statt st.metric, damit nichts abgeschnitten wird)."""

from __future__ import annotations

from dashboard.charts import theme_colors


def kpi_css() -> str:
    """CSS für KPI-/Zitat-Karten, live an das aktuell aktive Theme angepasst --
    reine `@media (prefers-color-scheme)`-Regeln reagieren nicht auf einen im
    Streamlit-Menü (oben rechts) manuell gewählten Theme-Wechsel, nur auf die
    Betriebssystem-Einstellung."""
    c = theme_colors()
    border = "rgba(255,255,255,0.10)" if c["surface"] == "#22221f" else "rgba(11,11,11,0.10)"
    return f"""
    <style>
    .kpi-grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
        gap: 12px;
        margin: 4px 0 20px 0;
    }}
    .kpi-card {{
        background: {c['surface']};
        border: 1px solid {border};
        border-radius: 12px;
        padding: 14px 16px;
    }}
    .kpi-label {{
        font-size: 12px;
        font-weight: 600;
        color: {c['muted']};
        text-transform: uppercase;
        letter-spacing: 0.04em;
        margin-bottom: 6px;
    }}
    .kpi-value {{
        font-size: 21px;
        font-weight: 700;
        color: {c['primary']};
        line-height: 1.3;
        overflow-wrap: break-word;
    }}
    .kpi-sub {{
        font-size: 12px;
        color: {c['secondary']};
        margin-top: 4px;
        line-height: 1.35;
    }}
    .quote-card {{
        border-left: 3px solid {c['baseline']};
        background: {c['surface']};
        border-radius: 0 10px 10px 0;
        padding: 10px 14px;
        margin-bottom: 10px;
    }}
    .quote-text {{ font-size: 13.5px; color: {c['primary']}; line-height: 1.45; }}
    .quote-meta {{ font-size: 11px; color: {c['muted']}; margin-top: 6px; }}
    </style>
    """


def kpi_card(label: str, value: str, sub: str = "") -> str:
    sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
    return (
        f'<div class="kpi-card"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>{sub_html}</div>'
    )


def kpi_grid(cards: list[str]) -> str:
    return f'<div class="kpi-grid">{"".join(cards)}</div>'


def quote_card(text: str, meta: str, border_color: str) -> str:
    return (
        f'<div class="quote-card" style="border-left-color:{border_color}">'
        f'<div class="quote-text">“{text}”</div>'
        f'<div class="quote-meta">{meta}</div></div>'
    )
