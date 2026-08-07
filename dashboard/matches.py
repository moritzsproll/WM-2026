"""Gemeinsame Spiel-Hilfsfunktionen (Ergebnis-Formatierung, Sentiment-Label-Schwelle)."""

from __future__ import annotations

import re

import pandas as pd
import streamlit as st

from dashboard.flags import flag, team_de
from wm_fan_core.sentiment import _normalized_text, _split_aliases

# Gleiche Schwelle wie wm_fan_core.sentiment_ml.LABEL_THRESHOLD, damit ein im
# Dashboard aus dem rohen Score abgeleitetes Label mit der Pipeline übereinstimmt.
SENTIMENT_THRESHOLD = 0.35


def sentiment_label_from_score(score: float | None) -> str | None:
    if score is None or pd.isna(score):
        return None
    if score > SENTIMENT_THRESHOLD:
        return "positive"
    if score < -SENTIMENT_THRESHOLD:
        return "negative"
    return "neutral"


def mentions_team(text: str, aliases: list[str]) -> bool:
    """Prüft per Alias-Abgleich (gleiche Logik wie die Sentiment-Pipeline), ob ein
    Kommentar das gegebene Team tatsächlich erwähnt -- statt nur "kam im Spiel
    dieses Teams vor". Für die Emotion-Pipeline, die keinen home_/away_-Split kennt.
    """
    normalized = _normalized_text(text)
    for alias in _split_aliases(aliases):
        if re.search(r"\b" + re.escape(alias) + r"\b", normalized):
            return True
    return False


def match_score_label(row: pd.Series) -> str:
    home_goals = row.regular_home_goals
    away_goals = row.regular_away_goals
    if pd.isna(home_goals) or pd.isna(away_goals):
        return ""
    label = f"{int(home_goals)}:{int(away_goals)}"
    if pd.notna(row.extra_time_home_goals):
        label += f" n.V. {int(row.regular_home_goals) + int(row.extra_time_home_goals)}:{int(row.regular_away_goals) + int(row.extra_time_away_goals)}"
    if pd.notna(row.penalty_home_goals):
        label += f" i.E. {int(row.penalty_home_goals)}:{int(row.penalty_away_goals)}"
    return label


def render_filter_badge(frame: pd.DataFrame, filters: dict[str, object]) -> None:
    """Zeigt die Flagge(n) des aktuell gesetzten Team-/Spiel-Filters -- einheitlich
    auf allen 4 Analyse-Reitern, damit die Auswahl links immer sichtbar bleibt,
    auch ohne die Team-/Spiel-Namen selbst nochmal zu lesen."""
    match_id = filters.get("match_id")
    team = filters["teams"][0] if filters.get("teams") else None
    if match_id is not None and not frame.empty:
        row = frame.iloc[0]
        home, away = row.home_team or "?", row.away_team or "?"
        score = match_score_label(row) or "Ergebnis offen"
        st.markdown(f"##### {flag(home)} {team_de(home)}&nbsp;&nbsp;**{score}**&nbsp;&nbsp;{team_de(away)} {flag(away)}")
    elif team:
        st.markdown(f"##### {flag(team)} {team_de(team)}")
