"""Themenanalyse-Reiter: Themencluster, Entwicklung über Zeit, Sentiment pro Thema."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard.charts import metric_value, plot_font, short_label, theme_colors
from dashboard.matches import render_filter_badge

TOP_N_TOPICS = 12
OUTLIER_TOPIC_ID = -1


def _top_topics(frame: pd.DataFrame, n: int = TOP_N_TOPICS) -> pd.DataFrame:
    return (
        frame[frame["topic_id"] != OUTLIER_TOPIC_ID]
        .groupby(["topic_id", "topic_label"], as_index=False)
        .size().rename(columns={"size": "reactions"})
        .sort_values("reactions", ascending=False)
        .head(n)
    )


def _topic_color_map(topic_ids: list[int]) -> dict[int, str]:
    """Feste Farbe je Topic-ID -- damit dieselbe Farbe in Treemap, Balken und
    Zeitverlauf dasselbe Thema markiert (Identität, nicht Rang)."""
    palette = px.colors.qualitative.Dark24
    return {tid: palette[i % len(palette)] for i, tid in enumerate(topic_ids)}


def render_treemap(top_topics: pd.DataFrame, color_map: dict[int, str]) -> None:
    colors = theme_colors()
    labels = [short_label(label, 40) for label in top_topics["topic_label"]]
    fig = go.Figure(go.Treemap(
        ids=top_topics["topic_id"].astype(str),
        labels=labels,
        parents=[""] * len(top_topics),
        values=top_topics["reactions"],
        marker=dict(colors=[color_map[tid] for tid in top_topics["topic_id"]], line=dict(width=2, color=colors["surface"])),
        texttemplate="<b>%{label}</b><br>%{value:,}",
        textfont=dict(size=13, color="#ffffff"),
        hovertemplate="<b>%{label}</b><br>%{value:,} Reaktionen (%{percentRoot:.1%})<extra></extra>",
        pathbar=dict(visible=True, thickness=20),
    ))
    fig.update_layout(
        height=440, margin=dict(l=4, r=4, t=4, b=4), font=plot_font(),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_topic_bars(top_topics: pd.DataFrame, color_map: dict[int, str]) -> None:
    colors = theme_colors()
    chart_data = top_topics.sort_values("reactions", ascending=True)
    labels = [short_label(label, 34) for label in chart_data["topic_label"]]
    fig = go.Figure(go.Bar(
        y=labels, x=chart_data["reactions"], orientation="h",
        marker_color=[color_map[tid] for tid in chart_data["topic_id"]],
        hovertemplate="%{y}<br>%{x:,} Reaktionen<extra></extra>",
    ))
    fig.update_layout(
        template="plotly_white", height=max(320, len(chart_data) * 34),
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(title="Reaktionen", gridcolor=colors["grid"]),
        yaxis=dict(gridcolor=colors["grid"]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=plot_font(),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_time_trend(
    frame: pd.DataFrame, top_topic_ids: list[int], topic_labels: dict[int, str], color_map: dict[int, str]
) -> None:
    chart_data = frame[frame["topic_id"].isin(top_topic_ids)].dropna(subset=["created_day"]).copy()
    if chart_data.empty:
        st.info("Keine Zeitverlaufsdaten für die Top-Themen in der aktuellen Auswahl.")
        return
    colors = theme_colors()
    chart_data["created_day"] = pd.to_datetime(chart_data["created_day"], errors="coerce")
    pivot = chart_data.groupby(["created_day", "topic_id"]).size().unstack(fill_value=0).sort_index()

    fig = go.Figure()
    for topic_id in top_topic_ids:
        if topic_id not in pivot.columns:
            continue
        fig.add_trace(go.Scatter(
            x=pivot.index, y=pivot[topic_id], mode="lines", line=dict(color=color_map[topic_id], width=2),
            name=short_label(topic_labels.get(topic_id, str(topic_id)), 24),
            hovertemplate="%{x|%d.%m.%Y}<br>%{y:,} Reaktionen<extra>%{fullData.name}</extra>",
        ))
    fig.update_layout(
        template="plotly_white", height=380, hovermode="x unified",
        margin=dict(l=10, r=10, t=10, b=10),
        legend=dict(font=dict(size=10, color=colors["secondary"]), yanchor="top", y=1, xanchor="left", x=1.02),
        xaxis=dict(gridcolor=colors["grid"]),
        yaxis=dict(title="Reaktionen", gridcolor=colors["grid"]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=plot_font(),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_sentiment_per_topic(frame: pd.DataFrame, top_topic_ids: list[int], topic_labels: dict[int, str]) -> None:
    scored = frame[frame["topic_id"].isin(top_topic_ids) & frame["sentiment_score"].notna()]
    if scored.empty:
        st.info("Sentimentwerte liegen für die Top-Themen noch nicht vor.")
        return
    colors = theme_colors()
    summary = scored.groupby("topic_id")["sentiment_score"].mean().reindex(top_topic_ids)
    labels = [short_label(topic_labels.get(tid, str(tid)), 30) for tid in summary.index]
    values = summary.fillna(0)
    fig = go.Figure(go.Bar(
        y=labels, x=values, orientation="h",
        marker=dict(color=values, colorscale="RdYlGn", cmin=-1, cmax=1),
        hovertemplate="%{y}<br>Ø Sentiment %{x:.2f}<extra></extra>",
    ))
    fig.add_vline(x=0, line_color=colors["baseline"], line_width=1)
    fig.update_layout(
        template="plotly_white", height=max(320, len(values) * 34),
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(title="Ø Sentiment", range=[-1, 1], gridcolor=colors["grid"]),
        yaxis=dict(gridcolor=colors["grid"]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=plot_font(),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render(frame: pd.DataFrame, filters: dict[str, object]) -> None:
    render_filter_badge(frame, filters)
    scored = frame.dropna(subset=["topic_id"])
    if scored.empty:
        st.info("Themen-Cluster liegen für die aktuelle Auswahl noch nicht vor (Hintergrundjob läuft).")
        return
    scored = scored.copy()
    scored["topic_id"] = scored["topic_id"].astype(int)

    top_topics = _top_topics(scored)
    if top_topics.empty:
        st.info("Nur Ausreißer-Themen ('Sonstiges') in der aktuellen Auswahl -- keine klaren Cluster.")
        return
    top_topic_ids = top_topics["topic_id"].tolist()
    topic_labels = dict(zip(top_topics["topic_id"], top_topics["topic_label"]))
    color_map = _topic_color_map(top_topic_ids)

    outlier_share = (scored["topic_id"] == OUTLIER_TOPIC_ID).mean() * 100
    cols = st.columns(2)
    cols[0].metric("Erkannte Themen (Top-Auswahl)", metric_value(len(top_topics)))
    cols[1].metric("Ohne klares Thema", f"{outlier_share:.1f}%")

    st.subheader("Themencluster")
    view = st.radio("Darstellung", ["Treemap", "Balken"], horizontal=True, label_visibility="collapsed")
    if view == "Treemap":
        render_treemap(top_topics, color_map)
    else:
        render_topic_bars(top_topics, color_map)

    left, right = st.columns((1.2, 1.0))
    with left:
        st.subheader("Entwicklung über Zeit")
        render_time_trend(scored, top_topic_ids, topic_labels, color_map)
    with right:
        st.subheader("Sentiment pro Thema")
        render_sentiment_per_topic(scored, top_topic_ids, topic_labels)
