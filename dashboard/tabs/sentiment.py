"""Sentimentanalyse-Reiter: Verteilung, Verlauf mit Meilensteinen, Plattformvergleich,
Kontext-Ansichten für Team-/Spiel-Filter und Beispielkommentare."""

from __future__ import annotations

import textwrap

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.charts import FONT_FAMILY, PLATFORM_COLORS, SENTIMENT_COLORS, metric_value, rgba, theme_colors
from dashboard.data import DB_PATH, load_milestones
from dashboard.flags import flag, team_de
from dashboard.kpi import kpi_card, kpi_css, kpi_grid, quote_card
from dashboard.matches import match_score_label, render_filter_badge, sentiment_label_from_score

LABEL_ORDER = ["negative", "neutral", "positive"]
LABEL_NAMES_DE = {"positive": "Positiv", "neutral": "Neutral", "negative": "Negativ"}


def _qualitative(score: float) -> str:
    # Schwellen an die real beobachteten Werte kalibriert, nicht an der theoretischen
    # Skala (-1..+1): einzelne Kommentare erreichen die vollen Extreme, aber gemittelt
    # (pro Spiel/Tag) liegt der Korpus nur zwischen ca. -0.3 und +0.55 (Grund: positive
    # und negative Einzelkommentare gleichen sich beim Mitteln teilweise aus). Mit den
    # alten Schwellen (+-0.35 / +-0.1) landete darum fast alles bei "neutral".
    if score >= 0.25:
        return "Positiv"
    if score >= 0.08:
        return "Leicht positiv"
    if score <= -0.25:
        return "Negativ"
    if score <= -0.08:
        return "Leicht negativ"
    return "Neutral"


def render_distribution(frame: pd.DataFrame) -> None:
    colors = theme_colors()
    counts = frame["sentiment_label"].value_counts().reindex(LABEL_ORDER, fill_value=0)
    fig = go.Figure(go.Pie(
        labels=[LABEL_NAMES_DE[l] for l in LABEL_ORDER], values=counts.to_numpy(),
        marker=dict(colors=[SENTIMENT_COLORS[l] for l in LABEL_ORDER], line=dict(color=colors["surface"], width=2)),
        hole=0.58, sort=False,
        hovertemplate="%{label}: %{value:,} Reaktionen (%{percent})<extra></extra>",
        textinfo="percent", textfont=dict(color="#ffffff", size=13),
    ))
    fig.update_layout(
        template="plotly_white", height=310, showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=-0.15, xanchor="center", x=0.5, font=dict(color=colors["secondary"])),
        margin=dict(l=10, r=10, t=10, b=10),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_platform_comparison(frame: pd.DataFrame) -> None:
    colors = theme_colors()
    pivot = frame.groupby(["platform", "sentiment_label"]).size().unstack(fill_value=0).reindex(columns=LABEL_ORDER, fill_value=0)
    shares = pivot.div(pivot.sum(axis=1), axis=0) * 100
    fig = go.Figure()
    for label in LABEL_ORDER:
        values = shares[label].to_numpy() if label in shares else np.zeros(len(shares))
        fig.add_trace(go.Bar(
            x=shares.index, y=values, name=LABEL_NAMES_DE[label], marker_color=SENTIMENT_COLORS[label],
            hovertemplate="%{y:.1f}%<extra>%{fullData.name}</extra>",
        ))
    fig.update_layout(
        template="plotly_white", barmode="stack", height=310,
        legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5, font=dict(color=colors["secondary"])),
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(gridcolor=colors["grid"]), yaxis=dict(title="Anteil (%)", gridcolor=colors["grid"], range=[0, 100]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=colors["primary"], family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_trend(frame: pd.DataFrame, milestones: pd.DataFrame) -> None:
    chart_data = frame.dropna(subset=["created_day"]).copy()
    chart_data["created_day"] = pd.to_datetime(chart_data["created_day"], errors="coerce")
    chart_data = chart_data.dropna(subset=["created_day"])
    if chart_data.empty:
        st.info("Keine Zeitverlaufsdaten für die aktuelle Auswahl.")
        return

    colors = theme_colors()
    daily = chart_data.groupby("created_day")["sentiment_score"].mean()
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=daily.index, y=daily.to_numpy(), mode="lines", name="Ø Sentiment",
        line=dict(color=colors["primary"], width=2, shape="spline", smoothing=0.3),
        fill="tozeroy", fillcolor=rgba(colors["primary"], 0.06),
        hovertemplate="Ø Sentiment: %{y:.2f}<extra></extra>",
    ))
    fig.add_hline(y=0, line_color=colors["baseline"], line_width=1)

    milestone_dates = pd.to_datetime(milestones["start_date"], errors="coerce", utc=True).dt.tz_localize(None)
    for label, date in zip(milestones["label"], milestone_dates):
        if pd.isna(date):
            continue
        fig.add_vline(x=date, line_width=1.5, line_dash="dash", line_color=colors["secondary"])
        fig.add_annotation(x=date, y=1.0, yref="paper", text=f"<b>{label}</b>", showarrow=False, textangle=-90,
                            font=dict(size=12, color=colors["primary"]), xanchor="right", yanchor="bottom")

    fig.update_layout(
        template="plotly_white", height=340, hovermode="x unified",
        margin=dict(l=10, r=10, t=45, b=10),
        xaxis=dict(gridcolor=colors["grid"], showline=True, linecolor=colors["baseline"]),
        yaxis=dict(title="Ø Sentiment (-1 bis +1)", range=[-1, 1], gridcolor=colors["grid"]),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=colors["primary"], family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_match_focus(frame: pd.DataFrame) -> None:
    """Bei Filter auf ein einzelnes Spiel: Ergebnis + Heim-/Auswärtsteam-Sentiment."""
    row = frame.iloc[0]
    home, away = row.home_team or "?", row.away_team or "?"
    score = match_score_label(row)

    st.markdown("#### Spiel im Fokus")
    st.markdown(
        f"### {flag(home)} {team_de(home)} &nbsp;&nbsp;**{score or 'Ergebnis offen'}**&nbsp;&nbsp; {team_de(away)} {flag(away)}",
        unsafe_allow_html=True,
    )

    home_scores = frame.loc[frame["home_sentiment_score"].fillna(0) != 0, "home_sentiment_score"]
    away_scores = frame.loc[frame["away_sentiment_score"].fillna(0) != 0, "away_sentiment_score"]

    st.caption(
        f"Von **{metric_value(len(frame))} Reaktionen** zu diesem Spiel nennen {metric_value(len(home_scores))} "
        f"ausdrücklich {team_de(home)} und {metric_value(len(away_scores))} ausdrücklich {team_de(away)} namentlich -- "
        "deshalb sind die Team-Werte unten kleiner als die Gesamtzahl. Die übrigen Reaktionen (z. B. reine "
        "Ergebnis-Reposts oder allgemeine Kommentare ohne Team-Nennung) gehen nur in die Charts weiter unten ein, "
        "nicht in den Team-Vergleich."
    )

    cols = st.columns(2)
    for col, team, scores in [(cols[0], home, home_scores), (cols[1], away, away_scores)]:
        if len(scores):
            col.markdown(kpi_card(
                f"{flag(team)} {team_de(team)}", _qualitative(scores.mean()),
                f"Score {scores.mean():.2f} · {metric_value(len(scores))} Reaktionen dazu",
            ), unsafe_allow_html=True)
        else:
            col.markdown(kpi_card(f"{flag(team)} {team_de(team)}", "Keine Erwähnungen"), unsafe_allow_html=True)

    if len(home_scores) or len(away_scores):
        colors = theme_colors()
        home_labels = home_scores.map(sentiment_label_from_score).value_counts().reindex(LABEL_ORDER, fill_value=0)
        away_labels = away_scores.map(sentiment_label_from_score).value_counts().reindex(LABEL_ORDER, fill_value=0)
        fig = go.Figure()
        y_axis = [f"{flag(away)} {team_de(away)}", f"{flag(home)} {team_de(home)}"]
        for label in LABEL_ORDER:
            fig.add_trace(go.Bar(
                y=y_axis, x=[away_labels[label], home_labels[label]], name=LABEL_NAMES_DE[label],
                orientation="h", marker_color=SENTIMENT_COLORS[label],
                hovertemplate="%{x} Reaktionen<extra>%{fullData.name}</extra>",
            ))
        fig.update_layout(
            template="plotly_white", barmode="stack", height=200,
            margin=dict(l=10, r=10, t=10, b=10),
            legend=dict(orientation="h", yanchor="bottom", y=-0.35, xanchor="center", x=0.5, font=dict(color=colors["secondary"])),
            xaxis=dict(gridcolor=colors["grid"]), yaxis=dict(gridcolor=colors["grid"]),
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
            font=dict(color=colors["primary"], family=FONT_FAMILY),
        )
        st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})
    st.divider()


def render_team_matches(frame: pd.DataFrame, team: str) -> None:
    """Bei Filter auf ein Team ohne konkretes Spiel: Sentiment je Spiel, nach Plattform getrennt."""
    team_frame = frame[(frame["home_team"] == team) | (frame["away_team"] == team)]
    rows = []
    for match_id, group in team_frame.groupby("match_id"):
        is_home = group["home_team"].iloc[0] == team
        score_col = "home_sentiment_score" if is_home else "away_sentiment_score"
        opponent = group["away_team"].iloc[0] if is_home else group["home_team"].iloc[0]
        winner_side = group["winner_side"].iloc[0]
        team_side = "home" if is_home else "away"
        result = "Unentschieden" if pd.isna(winner_side) else ("Sieg" if winner_side == team_side else "Niederlage")
        score_label = match_score_label(group.iloc[0]) or "Ergebnis offen"
        kickoff = group["kickoff"].iloc[0]

        overall_scores = group.loc[group[score_col].fillna(0) != 0, score_col]
        if len(overall_scores):
            rows.append({
                "match_id": match_id, "opponent": opponent, "kickoff": kickoff, "platform": "Gesamt",
                "sentiment": overall_scores.mean(), "reactions": len(overall_scores),
                "result": result, "score_label": score_label,
            })
        for platform in PLATFORM_COLORS:
            plat_group = group[group["platform"] == platform]
            scores = plat_group.loc[plat_group[score_col].fillna(0) != 0, score_col]
            if not len(scores):
                continue
            rows.append({
                "match_id": match_id, "opponent": opponent, "kickoff": kickoff,
                "platform": platform, "sentiment": scores.mean(), "reactions": len(scores),
                "result": result, "score_label": score_label,
            })
    if not rows:
        st.info(f"Keine {team_de(team)}-spezifischen Sentiment-Werte für die aktuelle Auswahl.")
        return

    summary = pd.DataFrame(rows).sort_values("kickoff")
    summary["match_label"] = summary.apply(lambda r: f"vs {flag(r.opponent)} {team_de(r.opponent)}<br>({r.score_label})", axis=1)

    st.markdown("#### Sentiment nach Spiel")
    st.caption(
        f"Bei einer Team-Auswahl ist ein einzelner Gesamtwert wenig aussagekräftig -- interessant ist, wie das "
        f"Sentiment von Spiel zu Spiel schwankt. Nur Reaktionen, die {team_de(team)} ausdrücklich nennen; "
        "Spielergebnis in Klammern an der Achse."
    )
    view = st.radio("Ansicht", ["Nach Plattform", "Gesamt"], horizontal=True, key="team_match_view", label_visibility="collapsed")

    colors = theme_colors()
    fig = go.Figure()
    if view == "Gesamt":
        plot_data = summary[summary["platform"] == "Gesamt"]
        fig.add_trace(go.Bar(
            x=plot_data["match_label"], y=plot_data["sentiment"], name="Gesamt", marker_color=colors["primary"],
            customdata=np.stack([plot_data["result"], plot_data["reactions"]], axis=-1),
            hovertemplate="%{x}<br>Ø Sentiment %{y:.2f}<br>%{customdata[0]} · %{customdata[1]} Reaktionen<extra></extra>",
        ))
        showlegend = False
    else:
        plot_data = summary[summary["platform"] != "Gesamt"]
        for platform, color in PLATFORM_COLORS.items():
            plat_data = plot_data[plot_data["platform"] == platform]
            if plat_data.empty:
                continue
            fig.add_trace(go.Bar(
                x=plat_data["match_label"], y=plat_data["sentiment"], name=platform, marker_color=color,
                customdata=np.stack([plat_data["result"], plat_data["reactions"]], axis=-1),
                hovertemplate="%{x}<br>Ø Sentiment %{y:.2f}<br>%{customdata[0]} · %{customdata[1]} Reaktionen<extra>%{fullData.name}</extra>",
            ))
        showlegend = True

    fig.add_hline(y=0, line_color=colors["baseline"], line_width=1)
    fig.update_layout(
        template="plotly_white", barmode="group", height=440,
        margin=dict(l=10, r=10, t=45 if showlegend else 15, b=10),
        showlegend=showlegend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(color=colors["secondary"], size=13)),
        xaxis=dict(gridcolor=colors["grid"], tickfont=dict(size=12)),
        yaxis=dict(title="Ø Sentiment (-1 bis +1)", range=[-1, 1], gridcolor=colors["grid"], tickfont=dict(size=12)),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=colors["primary"], size=12, family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})
    st.divider()


def _pick_example(frame: pd.DataFrame, label: str, team: str | None = None) -> pd.Series | None:
    """Waehlt den staerksten Beispielkommentar je Sentiment-Kategorie.

    Bei aktivem Team-Filter reicht "das Spiel enthaelt Team X" nicht --
    ein Kommentar wie "Kap Verde ist richtig gut!" landet sonst als
    Argentinien-Beispiel, obwohl er den Gegner lobt. Bei Team-Filter wird
    daher der bereits vorhandene team-spezifische Score (home_/away_sentiment_score,
    aus der ML-Pipeline anhand von Team-Erwaehnungen berechnet) statt des
    allgemeinen Spiel-Sentiments verwendet.
    """
    pool = frame[frame["lang"] == "de"].copy()
    pool = pool[pool["is_bot_like"].fillna(0) != 1]
    if team:
        pool["_team_score"] = pool["home_sentiment_score"].where(pool["home_team"] == team, pool["away_sentiment_score"])
        pool = pool[pool["_team_score"].notna() & (pool["_team_score"] != 0)]
        pool["_team_label"] = pool["_team_score"].map(sentiment_label_from_score)
        pool = pool[pool["_team_label"] == label]
        score_col = "_team_score"
    else:
        pool = pool[pool["sentiment_label"] == label]
        score_col = "sentiment_score"
    quality = pool[pool["text"].str.len() >= 25]
    if not quality.empty:
        pool = quality
    if pool.empty:
        return None
    if label == "neutral":
        pool = pool.sort_values("like_count", ascending=False)
    else:
        pool = pool.assign(_abs=pool[score_col].abs()).sort_values(["_abs", "like_count"], ascending=[False, False])
    row = pool.iloc[0]
    if team:
        row = row.copy()
        row["sentiment_score"] = row["_team_score"]
    return row


def render_examples(frame: pd.DataFrame, team: str | None = None) -> None:
    st.markdown("#### Beispielkommentare")
    caption = "Je ein deutschsprachiger Kommentar pro Kategorie -- Bot-/News-Reposts ausgeschlossen, sortiert nach Eindeutigkeit des Sentiments."
    if team:
        caption += f" Bei aktivem Team-Filter bezieht sich das Sentiment speziell auf {team_de(team)}, nicht auf das Spiel insgesamt."
    st.caption(caption)
    cols = st.columns(3)
    for col, label in zip(cols, LABEL_ORDER):
        example = _pick_example(frame, label, team=team)
        with col:
            st.markdown(f"**{LABEL_NAMES_DE[label]}**")
            if example is None:
                st.caption(
                    f"Kein passender deutscher Kommentar über {team_de(team)} in der aktuellen Auswahl."
                    if team else "Kein passender deutscher Kommentar in der aktuellen Auswahl."
                )
                continue
            text = example["text"][:280]
            meta = f"{example['platform']} · {example['match_label']} · {metric_value(int(example['like_count']))} Likes · Score {example['sentiment_score']:.2f}"
            st.markdown(quote_card(text, meta, SENTIMENT_COLORS[label]), unsafe_allow_html=True)


def render(frame: pd.DataFrame, filters: dict[str, object]) -> None:
    st.markdown(kpi_css(), unsafe_allow_html=True)
    render_filter_badge(frame, filters)
    scored = frame.dropna(subset=["sentiment_label"])
    if scored.empty:
        st.info("Sentimentwerte liegen für die aktuelle Auswahl noch nicht vor (Hintergrundjob läuft).")
        return

    st.markdown(textwrap.dedent("""
    **Sentiment** beschreibt die Grundstimmung eines Kommentars auf einer Skala von **-1 (sehr negativ)
    bis +1 (sehr positiv)**, automatisch erkannt durch ein mehrsprachiges KI-Modell
    (XLM-RoBERTa, trainiert auf Social-Media-Text in 8+ Sprachen). Es handelt sich um eine statistische
    Einschätzung pro Kommentar, keine Tatsachenbehauptung.
    """))

    positive_share = (scored["sentiment_label"] == "positive").mean() * 100
    negative_share = (scored["sentiment_label"] == "negative").mean() * 100
    cards = [
        kpi_card("Bewertete Reaktionen", metric_value(len(scored))),
        kpi_card("Ø Sentiment", _qualitative(scored["sentiment_score"].mean()), f"Score {scored['sentiment_score'].mean():.2f}"),
        kpi_card("Positiv-Anteil", f"{positive_share:.1f}%"),
        kpi_card("Negativ-Anteil", f"{negative_share:.1f}%"),
    ]
    st.markdown(kpi_grid(cards), unsafe_allow_html=True)

    team = filters["teams"][0] if filters.get("teams") else None
    match_id = filters.get("match_id")

    if match_id is not None:
        render_match_focus(scored)
    elif team:
        render_team_matches(scored, team)

    left, right = st.columns(2)
    with left:
        st.markdown("#### Sentiment-Verteilung")
        render_distribution(scored)
    with right:
        st.markdown("#### Plattformvergleich")
        render_platform_comparison(scored)

    if match_id is None and not team:
        st.markdown("#### Sentiment-Verlauf über Zeit")
        st.caption("Gestrichelte Linien markieren dieselben Turnier-Meilensteine wie im Overview-Reiter.")
        render_trend(scored, load_milestones(DB_PATH.stat().st_mtime))

    st.divider()
    render_examples(scored, team=team)
