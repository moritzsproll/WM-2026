"""Overview-Reiter: unabhängig von der globalen Filterlogik der Use-Case-Reiter."""

from __future__ import annotations

import textwrap

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.charts import FONT_FAMILY, PLATFORM_COLORS, metric_value, rgba, theme_colors
from dashboard.data import DB_PATH, STAGE_LABELS_DE, load_overview_data
from dashboard.flags import flag, team_de
from dashboard.kpi import kpi_card, kpi_css, kpi_grid
from dashboard.matches import match_score_label

BRACKET_STAGE_ORDER = ["LAST_32", "LAST_16", "QUARTER_FINALS", "SEMI_FINALS", "FINAL"]


def render_reaction_volume(volume: pd.DataFrame, milestones: pd.DataFrame) -> None:
    chart_data = volume.copy()
    chart_data["day"] = pd.to_datetime(chart_data["day"], errors="coerce")
    chart_data = chart_data.dropna(subset=["day"])
    if chart_data.empty:
        st.info("Keine Zeitverlaufsdaten vorhanden.")
        return

    colors = theme_colors()
    pivot = chart_data.pivot_table(index="day", columns="platform", values="reactions", aggfunc="sum", fill_value=0).sort_index()
    y_top = float(pivot.to_numpy().max()) if not pivot.empty else 1.0

    fig = go.Figure()
    for platform, color in PLATFORM_COLORS.items():
        if platform not in pivot.columns:
            continue
        fig.add_trace(go.Scatter(
            x=pivot.index, y=pivot[platform], name=platform, mode="lines",
            line=dict(color=color, width=2, shape="spline", smoothing=0.3),
            fill="tozeroy", fillcolor=rgba(color, 0.08),
            hovertemplate="%{y:,} Reaktionen<extra>%{fullData.name}</extra>",
        ))

    milestone_dates = pd.to_datetime(milestones["start_date"], errors="coerce", utc=True).dt.tz_localize(None)
    for label, date in zip(milestones["label"], milestone_dates):
        if pd.isna(date):
            continue
        fig.add_vline(x=date, line_width=1.5, line_dash="dash", line_color=colors["secondary"])
        fig.add_annotation(x=date, y=y_top * 1.08, text=f"<b>{label}</b>", showarrow=False, textangle=-90,
                            font=dict(size=12, color=colors["primary"]), xanchor="right", yanchor="bottom")

    fig.update_layout(
        template="plotly_white",
        hovermode="x unified",
        height=380,
        margin=dict(l=10, r=10, t=40, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, font=dict(color=colors["secondary"])),
        xaxis=dict(title=None, gridcolor=colors["grid"], showline=True, linecolor=colors["baseline"]),
        yaxis=dict(title="Reaktionen pro Tag", gridcolor=colors["grid"], showline=False, rangemode="tozero"),
        font=dict(color=colors["primary"], family=FONT_FAMILY),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render_bracket(bracket: pd.DataFrame) -> None:
    stages_present = [s for s in BRACKET_STAGE_ORDER if s in bracket["stage"].unique()]
    if not stages_present:
        st.info("Turnierbaum-Daten (K.-o.-Runde) liegen noch nicht vor.")
        return

    colors = theme_colors()
    box_w, box_h, col_gap = 2.1, 0.9, 2.4
    shapes, annotations = [], []
    hover_x, hover_y, hover_text = [], [], []
    positions: dict[int, float] = {}

    stage_frames = {stage: bracket[bracket["stage"] == stage].reset_index(drop=True) for stage in stages_present}

    # Erstrunden-Reihenfolge: von der letzten Runde (Finale = Slot 0) rueckwaerts
    # aufbauen, jeder Slot wird beim Zurueckgehen in zwei Kind-Slots aufgeteilt
    # (2*slot / 2*slot+1), je nachdem welches Vorrunden-Spiel den jeweiligen
    # Sieger gestellt hat. So bekommt jedes Erstrunden-Spiel eine eindeutige
    # Position in echter Baum-Reihenfolge. Reine Kickoff-Reihenfolge fuer die
    # Erstrunde (wie zuvor) kann dagegen dazu fuehren, dass zwei voellig
    # unabhaengige spaetere Spiele zufaellig auf denselben Mittelwert fallen
    # und sich Boxen ueberlappen (beobachtet: Argentinien/Aegypten und
    # Schweiz/Kolumbien landeten beide bei y=1.5).
    slot_by_match_id: dict[int, int] = {}
    final_matches = stage_frames[stages_present[-1]]
    if len(final_matches) == 1:
        slot_by_match_id[final_matches.iloc[0].match_id] = 0
    for col in range(len(stages_present) - 1, 0, -1):
        stage_matches = stage_frames[stages_present[col]]
        prev_matches = stage_frames[stages_present[col - 1]]
        winner_to_match_id = {
            row.winner_team: row.match_id for row in prev_matches.itertuples() if pd.notna(row.winner_team)
        }
        for row in stage_matches.itertuples():
            parent_slot = slot_by_match_id.get(row.match_id)
            if parent_slot is None:
                continue
            for side, team in enumerate((row.home_team, row.away_team)):
                feeder_id = winner_to_match_id.get(team)
                if feeder_id is not None:
                    slot_by_match_id[feeder_id] = parent_slot * 2 + side

    for col, stage in enumerate(stages_present):
        stage_matches = stage_frames[stage]
        n = len(stage_matches)
        if col == 0:
            # Nach ermitteltem Baum-Slot sortieren statt nach Kickoff-Zeit; Spiele
            # ohne ermittelbaren Slot (z.B. bei fehlenden Sieger-Daten) fallen ans
            # Ende, behalten dabei aber ihre urspruengliche relative Reihenfolge.
            order = sorted(range(n), key=lambda i: slot_by_match_id.get(stage_matches.iloc[i].match_id, 10_000 + i))
            ys_by_position = [n - 1 - rank for rank in range(n)]
            ys = [0] * n
            for rank, i in enumerate(order):
                ys[i] = ys_by_position[rank]
        else:
            prev_matches = stage_frames[stages_present[col - 1]]
            prev_match_id_by_winner = {
                row.winner_team: row.match_id for row in prev_matches.itertuples() if pd.notna(row.winner_team)
            }
            ys = []
            for _, row in stage_matches.iterrows():
                feeder_ids = [
                    prev_match_id_by_winner[team]
                    for team in (row.home_team, row.away_team)
                    if team in prev_match_id_by_winner
                ]
                ys.append(sum(positions[m] for m in feeder_ids) / len(feeder_ids) if feeder_ids else 0.0)

        for i, row in stage_matches.iterrows():
            x0, y = col * col_gap, ys[i]
            positions[row.match_id] = y
            home, away = row.home_team or "?", row.away_team or "?"
            winner, score = row.winner_team, match_score_label(row)

            home_label, away_label = f"{flag(home)} {team_de(home)}".strip(), f"{flag(away)} {team_de(away)}".strip()
            shapes.append(dict(type="rect", x0=x0, x1=x0 + box_w, y0=y - box_h / 2, y1=y + box_h / 2,
                                fillcolor=colors["surface"], line=dict(color=colors["baseline"], width=1)))
            annotations.append(dict(x=x0 + 0.08, y=y + 0.20, text=f"<b>{home_label}</b>" if winner == home else home_label,
                                     showarrow=False, font=dict(size=10.5, color=colors["primary"]), xanchor="left"))
            annotations.append(dict(x=x0 + 0.08, y=y - 0.20, text=f"<b>{away_label}</b>" if winner == away else away_label,
                                     showarrow=False, font=dict(size=10.5, color=colors["primary"]), xanchor="left"))
            if score:
                annotations.append(dict(x=x0 + box_w - 0.08, y=y, text=score, showarrow=False,
                                         font=dict(size=9.5, color=colors["muted"]), xanchor="right"))

            kickoff = str(row.kickoff)[:10] if pd.notna(row.kickoff) else "?"
            hover_x.append(x0 + box_w / 2)
            hover_y.append(y)
            hover_text.append(f"<b>{home_label} vs {away_label}</b><br>{score or 'Ergebnis offen'}<br>{kickoff}")

        annotations.append(dict(x=col * col_gap + box_w / 2, y=max(ys, default=0) + 1.0,
                                 text=f"<b>{STAGE_LABELS_DE.get(stage, stage)}</b>", showarrow=False,
                                 font=dict(size=12, color=colors["secondary"])))

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=hover_x, y=hover_y, mode="markers",
        marker=dict(size=box_h * 55, color="rgba(0,0,0,0)"),
        hovertemplate="%{text}<extra></extra>", text=hover_text,
    ))
    all_y = list(positions.values()) or [0]
    fig.update_layout(
        template="plotly_white",
        shapes=shapes, annotations=annotations,
        height=max(420, len(bracket[bracket["stage"] == stages_present[0]]) * 62),
        margin=dict(l=10, r=10, t=30, b=10),
        showlegend=False,
        xaxis=dict(visible=False, range=[-0.3, len(stages_present) * col_gap + 0.3]),
        yaxis=dict(visible=False, range=[min(all_y) - 1, max(all_y) + 1.8]),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT_FAMILY),
    )
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})


def render() -> None:
    st.markdown(kpi_css(), unsafe_allow_html=True)
    data = load_overview_data(DB_PATH.stat().st_mtime)
    date_from, date_to = data["date_range"] or (None, None)

    intro = f"""
    Dieses Dashboard sammelt und analysiert **Fan-Reaktionen zur Fussball-WM 2026** von zwei Plattformen:
    YouTube-Kommentare unter offiziellen Spielzusammenfassungen und Bluesky-Posts rund um jedes Spiel.
    Datengrundlage sind **{metric_value(data['total_comments'])} Kommentare** aus dem Zeitraum
    **{date_from or '?'} bis {date_to or '?'}** (dem gesamten Turnierverlauf von der Gruppenphase bis zum Finale).

    Jeder Kommentar wurde automatisch auf **Sentiment** (Grundstimmung: positiv/neutral/negativ),
    **Emotion** (z. B. Freude, Wut) und **Thema** hin ausgewertet -- das sind statistische Einschätzungen
    eines Sprachmodells, keine Tatsachenbehauptungen über einzelne Kommentare.

    Dieser Overview-Reiter zeigt immer das **Gesamtbild über das ganze Turnier** und reagiert bewusst nicht
    auf die Filter links -- die vier Reiter rechts (Sentimentanalyse, Emotionserkennung, Themenanalyse,
    Word Cloud) lassen sich dagegen über Plattform, Turnierphase, Team und Spiel eingrenzen.
    """
    st.markdown(textwrap.dedent(intro))

    st.markdown("#### Turnier-Kennzahlen")
    winner = data["winner"]
    winner_value = f"{flag(winner)} {team_de(winner)}".strip() if winner else "Noch offen"

    top_scorer = data["top_scorer"]
    if top_scorer:
        scorer_value = f"{top_scorer['player_name']} ({top_scorer['goals']} Tore)"
        scorer_sub = f"{flag(top_scorer['team_name'])} {team_de(top_scorer['team_name'])}".strip()
    else:
        scorer_value, scorer_sub = "Nicht verfügbar", "python scripts/update_top_scorers.py ausführen"

    most_discussed = data["most_discussed"]
    if most_discussed:
        home, away, n = most_discussed
        discussed_value = f"{flag(home)} {team_de(home)} vs {team_de(away)} {flag(away)}".strip()
        discussed_sub = f"{metric_value(n)} Reaktionen"
    else:
        discussed_value, discussed_sub = "-", ""

    cards = [
        kpi_card("WM-Sieger", winner_value, "Gewinner des Finales"),
        kpi_card("Torschützenkönig", scorer_value, scorer_sub),
        kpi_card("Kommentare gesamt", metric_value(data["total_comments"]), "YouTube + Bluesky zusammen"),
        kpi_card("Meistdiskutiertes Spiel", discussed_value, discussed_sub),
    ]
    st.markdown(kpi_grid(cards), unsafe_allow_html=True)

    st.divider()
    st.markdown("#### Reaktionsverlauf")
    st.caption(
        "Kommentarmenge pro Tag, getrennt nach Plattform. Gestrichelte Linien markieren Turnier-Meilensteine "
        "(Eröffnungsspiel, Sechzehntel-, Achtel-, Viertel-, Halbfinale, Finale). Punkt in der Grafik oder Legende "
        "für Details bzw. zum Ein-/Ausblenden einer Plattform anklicken, per Maus-Drag lässt sich ein Zeitausschnitt zoomen."
    )
    render_reaction_volume(data["volume"], data["milestones"])

    st.markdown("#### Turnierbaum")
    st.caption(
        "K.-o.-Runde vom Sechzehntelfinale bis zum Finale. Sieger sind fett markiert; beim Überfahren einer "
        "Spiel-Box erscheinen Endstand und Datum. Reine Orientierung -- filtert nicht die anderen Reiter."
    )
    render_bracket(data["bracket"])
