"""Emotionserkennung-Reiter: Verteilung, Verlauf über Turnierphasen, Top-Kommentare."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.charts import EMOTION_COLORS, FONT_FAMILY, metric_value, theme_colors
from dashboard.data import DB_PATH, STAGE_LABELS_DE, STAGE_ORDER, load_team_aliases
from dashboard.flags import team_de
from dashboard.matches import mentions_team, render_filter_badge

EMOTION_LABELS_DE = {
    "joy": "Freude", "anger": "Wut", "fear": "Angst",
    "sadness": "Trauer", "no_emotion": "Keine dominante Emotion",
}
EMOTION_ORDER = ["joy", "anger", "fear", "sadness", "no_emotion"]


def render_distribution(frame: pd.DataFrame) -> None:
    colors = theme_colors()
    counts = frame["emotion_label"].value_counts().reindex(EMOTION_ORDER, fill_value=0)
    fig = go.Figure(go.Bar(
        x=[EMOTION_LABELS_DE[label] for label in EMOTION_ORDER],
        y=counts.to_numpy(),
        marker_color=[EMOTION_COLORS[label] for label in EMOTION_ORDER],
        hovertemplate="%{x}: %{y:,} Reaktionen<extra></extra>",
    ))
    fig.update_layout(
        template="plotly_white", height=340, showlegend=False,
        margin=dict(l=10, r=10, t=10, b=60),
        # Labels wie "Keine dominante Emotion" ueberlappen sich bei 5 Kategorien
        # in einer schmalen Spalte ohne Schraeg-Stellung.
        xaxis=dict(gridcolor=colors["grid"], tickangle=-20),
        yaxis=dict(title="Reaktionen", gridcolor=colors["grid"]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=colors["primary"], family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_stage_trend(frame: pd.DataFrame) -> None:
    stages_present = [s for s in STAGE_ORDER if s in frame["stage"].unique()]
    if not stages_present:
        st.info("Keine Turnierphasen-Daten für die aktuelle Auswahl.")
        return
    colors = theme_colors()
    pivot = (
        frame.groupby(["stage", "emotion_label"]).size().unstack(fill_value=0)
        .reindex(index=stages_present, columns=EMOTION_ORDER, fill_value=0)
    )
    shares = pivot.div(pivot.sum(axis=1).replace(0, np.nan), axis=0) * 100
    x_labels = [STAGE_LABELS_DE.get(s, s) for s in stages_present]
    fig = go.Figure()
    for label in EMOTION_ORDER:
        values = shares[label].fillna(0).to_numpy()
        fig.add_trace(go.Bar(
            x=x_labels, y=values, name=EMOTION_LABELS_DE[label], marker_color=EMOTION_COLORS[label],
            hovertemplate="%{y:.1f}%<extra>%{fullData.name}</extra>",
        ))
    fig.update_layout(
        template="plotly_white", barmode="stack", height=340,
        # Legende oben statt unten -- bei 5 Kategorien wickelt sie bei schmaler
        # Spaltenbreite auf 2 Zeilen um und ueberlappte darunter mit den
        # X-Achsen-Beschriftungen (Turnierphasen-Namen).
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5, font=dict(color=colors["secondary"])),
        margin=dict(l=10, r=10, t=60, b=10),
        xaxis=dict(gridcolor=colors["grid"]), yaxis=dict(title="Anteil (%)", gridcolor=colors["grid"], range=[0, 100]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=colors["primary"], family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_top_comments(frame: pd.DataFrame, team: str | None = None, aliases: list[str] | None = None) -> None:
    emotion_choice = st.selectbox(
        "Emotion", [label for label in EMOTION_ORDER if label != "no_emotion"],
        format_func=lambda label: EMOTION_LABELS_DE[label],
    )
    pool = frame[frame["emotion_label"] == emotion_choice]
    if team and aliases:
        # Bei Team-Filter reicht "Spiel enthaelt Team X" nicht -- ein Kommentar
        # ueber den Gegner (weil beide im selben Spiel vorkommen) landet sonst
        # als vermeintlicher Top-Kommentar zu Team X. Die Emotion-Pipeline hat
        # anders als Sentiment keinen home_/away_-Split, daher textbasiert prüfen.
        pool = pool[pool["text"].map(lambda text: mentions_team(text, aliases))]
    top = (
        pool
        .sort_values(["emotion_confidence", "like_count"], ascending=False)
        .head(10)[["platform", "match_label", "like_count", "emotion_confidence", "text"]]
        .copy()
    )
    if top.empty:
        message = "Keine Kommentare für diese Emotion in der aktuellen Auswahl."
        if team:
            message = f"Keine Kommentare über {team_de(team)} für diese Emotion in der aktuellen Auswahl."
        st.info(message)
        return
    top["emotion_confidence"] = top["emotion_confidence"].round(2)
    top["text"] = top["text"].str.slice(0, 220)
    st.markdown(top.to_html(index=False, escape=True, classes="reaction-table"), unsafe_allow_html=True)


def render(frame: pd.DataFrame, filters: dict[str, object]) -> None:
    render_filter_badge(frame, filters)
    st.caption(
        "4 von 6 Ekman-Kategorien (Freude/Wut/Angst/Trauer) statt des vollen Sets -- "
        "Überraschung/Ekel haben aktuell keine verlässliche mehrsprachige Modell-Option "
        "in vergleichbarer Qualität. Laut Spec hat das technische Team hier bewusst Flexibilität."
    )
    scored = frame.dropna(subset=["emotion_label"])
    if scored.empty:
        st.info("Emotionswerte liegen für die aktuelle Auswahl noch nicht vor (Hintergrundjob läuft).")
        return

    cols = st.columns(2)
    cols[0].metric("Bewertete Reaktionen", metric_value(len(scored)))
    dominant = scored["emotion_label"].value_counts().idxmax()
    cols[1].metric("Häufigste Emotion", EMOTION_LABELS_DE.get(dominant, dominant))

    left, right = st.columns((1.0, 1.3))
    with left:
        st.subheader("Emotionsverteilung")
        render_distribution(scored)
    with right:
        st.subheader("Verlauf über Turnierphasen")
        render_stage_trend(scored)

    team = filters["teams"][0] if filters.get("teams") else None
    aliases = load_team_aliases(DB_PATH.stat().st_mtime).get(team) if team else None

    st.subheader("Top-Kommentare je Emotion")
    render_top_comments(scored, team=team, aliases=aliases)
