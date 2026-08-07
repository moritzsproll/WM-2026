"""Gemeinsame Farb-Palette und Chart-Hilfsfunktionen für alle Reiter.

Farben aus der validierten dataviz-Palette (siehe Skill): Kategorial-Slots 1/2
(blau/orange) für Plattformen, Status-Palette (good/critical) für Sentiment --
beides in fester Reihenfolge, CVD-sicher, nicht frei gewählt.
"""

from __future__ import annotations

import streamlit as st

PLATFORM_COLORS = {"bluesky": "#2a78d6", "youtube": "#eb6834"}
SENTIMENT_COLORS = {"positive": "#0ca30c", "neutral": "#898781", "negative": "#d03b3b"}
EMOTION_COLORS = {
    "joy": "#eda100", "anger": "#d03b3b", "fear": "#4a3aa7",
    "sadness": "#2a78d6", "no_emotion": "#898781",
}

# Light-Mode-Werte (Standard/Fallback).
INK_PRIMARY = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRIDLINE = "#e1e0d9"
BASELINE = "#c3c2b7"
SURFACE = "#f7f7f5"
FONT_FAMILY = "system-ui, -apple-system, 'Segoe UI', sans-serif"

# Dark-Mode-Gegenstuecke -- Plotly-Papier/Plot-Hintergrund ist ueberall transparent
# (folgt also automatisch dem App-Hintergrund), aber Text/Gitterlinien sind fest
# codiert und wurden ohne dieses Modul im Dark Theme fast unsichtbar (dunkler
# Text auf dunklem Grund). st.context.theme.type liefert das tatsaechlich aktive
# Theme (auch wenn es ueber das Streamlit-Menue oben rechts gewaehlt wurde, nicht
# nur bei OS-Dark-Mode via prefers-color-scheme).
_DARK = dict(
    primary="#f2f1ee", secondary="#c9c8c2", muted="#9a9994",
    grid="#3a3a38", baseline="#55544f", surface="#22221f",
)


def is_dark_theme() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def theme_colors() -> dict[str, str]:
    """Ink-/Gitter-/Oberflaechenfarben passend zum aktuell aktiven Theme."""
    if is_dark_theme():
        return _DARK
    return dict(primary=INK_PRIMARY, secondary=INK_SECONDARY, muted=INK_MUTED,
                grid=GRIDLINE, baseline=BASELINE, surface=SURFACE)


def plot_font() -> dict:
    return dict(color=theme_colors()["primary"], family=FONT_FAMILY)


def rgba(hex_color: str, alpha: float) -> str:
    hex_color = hex_color.lstrip("#")
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def short_label(value: object, length: int = 34) -> str:
    text = str(value)
    return text if len(text) <= length else text[: length - 1] + "..."


def metric_value(value: int | float, suffix: str = "") -> str:
    if isinstance(value, float):
        return f"{value:,.2f}{suffix}".replace(",", ".")
    return f"{value:,}{suffix}".replace(",", ".")
