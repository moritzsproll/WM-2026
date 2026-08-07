"""Gemeinsamer Datenzugriff für alle Dashboard-Reiter."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard.flags import match_label_de, team_de

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data/database/wm_fan_reactions.db"

SENTIMENT_METHOD = "xlmr_twitter_v1"
EMOTION_METHOD = "xlm_emo_t_v1"
TOPIC_METHOD = "bertopic_multilingual_v1"

STAGE_ORDER = [
    "GROUP_STAGE", "LAST_32", "LAST_16", "QUARTER_FINALS",
    "SEMI_FINALS", "THIRD_PLACE", "FINAL",
]
STAGE_LABELS_DE = {
    "GROUP_STAGE": "Gruppenphase", "LAST_32": "Sechzehntelfinale", "LAST_16": "Achtelfinale",
    "QUARTER_FINALS": "Viertelfinale", "SEMI_FINALS": "Halbfinale",
    "THIRD_PLACE": "Spiel um Platz 3", "FINAL": "Finale",
}


def connect() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH)


def table_exists(connection: sqlite3.Connection, name: str) -> bool:
    return bool(
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
    )


@st.cache_data(show_spinner=False, ttl=30)
def pipeline_status(db_mtime: float) -> dict[str, tuple[int, int]]:
    """Fortschritt (bewertet/gesamt) je NLP-Pipeline, für Status-Hinweise im UI."""
    with connect() as connection:
        total = connection.execute("SELECT COUNT(*) FROM reactions").fetchone()[0]
        status = {}
        for label, table, method_col, method in [
            ("sentiment", "reaction_sentiment", "sentiment_method", SENTIMENT_METHOD),
            ("emotion", "reaction_emotion", "emotion_method", EMOTION_METHOD),
            ("topics", "reaction_topic", "topic_method", TOPIC_METHOD),
        ]:
            if table_exists(connection, table):
                done = connection.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE {method_col} = ?", (method,)
                ).fetchone()[0]
            else:
                done = 0
            status[label] = (done, total)
    return status


@st.cache_data(show_spinner=False)
def load_filter_options(db_mtime: float) -> dict[str, object]:
    with connect() as connection:
        platforms = pd.read_sql_query(
            "SELECT DISTINCT platform FROM reactions ORDER BY platform", connection
        )["platform"].dropna().tolist()
        stages_present = set(
            pd.read_sql_query(
                "SELECT DISTINCT COALESCE(stage, 'UNKNOWN') AS stage FROM matches", connection
            )["stage"].dropna().tolist()
        )
        stages = [s for s in STAGE_ORDER if s in stages_present] + sorted(stages_present - set(STAGE_ORDER))
        teams = pd.read_sql_query(
            "SELECT team_name FROM teams WHERE team_name IS NOT NULL", connection
        )["team_name"].dropna().tolist()
        teams = sorted(teams, key=team_de)
        matches = pd.read_sql_query(
            """
            SELECT m.match_id, m.kickoff, h.team_name AS home_team, a.team_name AS away_team
            FROM matches m
            LEFT JOIN teams h ON h.team_id = m.home_team_id
            LEFT JOIN teams a ON a.team_id = m.away_team_id
            ORDER BY m.kickoff, m.match_id
            """,
            connection,
        )
    matches["kickoff_utc"] = pd.to_datetime(matches["kickoff"], utc=True, errors="coerce", format="mixed")
    matches = matches.sort_values(["kickoff_utc", "match_id"])
    match_labels = {
        int(row.match_id): f"{int(row.match_id)} - {match_label_de(row.home_team, row.away_team)}"
        for row in matches.itertuples(index=False)
    }
    return {
        "platforms": platforms,
        "stages": stages,
        "teams": teams,
        "match_ids": list(match_labels.keys()),
        "match_labels": match_labels,
    }


def _placeholders(values: list[object]) -> str:
    return ", ".join("?" for _ in values)


def build_where(filters: dict[str, object]) -> tuple[str, list[object]]:
    """Baut die WHERE-Klausel für genau die 4 global erlaubten Filter."""
    clauses = []
    params: list[object] = []

    platforms = list(filters["platforms"])
    if platforms:
        clauses.append(f"r.platform IN ({_placeholders(platforms)})")
        params.extend(platforms)
    else:
        clauses.append("1 = 0")

    stages = list(filters["stages"])
    if stages:
        clauses.append(f"COALESCE(m.stage, 'UNKNOWN') IN ({_placeholders(stages)})")
        params.extend(stages)
    else:
        clauses.append("1 = 0")

    teams = list(filters["teams"])
    if teams:
        marks = _placeholders(teams)
        clauses.append(f"(h.team_name IN ({marks}) OR a.team_name IN ({marks}))")
        params.extend(teams)
        params.extend(teams)

    match_id = filters.get("match_id")
    if match_id is not None:
        clauses.append("r.match_id = ?")
        params.append(match_id)

    return " AND ".join(clauses), params


def load_reactions(filters: dict[str, object]) -> pd.DataFrame:
    """Lädt Reaktionen inkl. Sentiment/Emotion/Topic (LEFT JOIN, Pipelines können noch laufen)."""
    where_sql, params = build_where(filters)
    with connect() as connection:
        has_sentiment = table_exists(connection, "reaction_sentiment")
        has_emotion = table_exists(connection, "reaction_emotion")
        has_topic = table_exists(connection, "reaction_topic")

        sentiment_cols = (
            "rs.sentiment_score, rs.sentiment_label, rs.lang, rs.is_bot_like, "
            "rs.home_sentiment_score, rs.away_sentiment_score, rs.target_side"
            if has_sentiment else
            "NULL AS sentiment_score, NULL AS sentiment_label, NULL AS lang, NULL AS is_bot_like, "
            "NULL AS home_sentiment_score, NULL AS away_sentiment_score, NULL AS target_side"
        )
        query = f"""
            SELECT
                r.reaction_id, r.platform, r.match_id, r.text, r.created_at,
                COALESCE(r.like_count, 0) AS like_count,
                COALESCE(m.stage, 'UNKNOWN') AS stage, m.kickoff,
                m.regular_home_goals, m.regular_away_goals,
                m.extra_time_home_goals, m.extra_time_away_goals,
                m.penalty_home_goals, m.penalty_away_goals,
                CASE WHEN m.winner_team_id = m.home_team_id THEN 'home'
                     WHEN m.winner_team_id = m.away_team_id THEN 'away' ELSE NULL END AS winner_side,
                h.team_name AS home_team, a.team_name AS away_team,
                {sentiment_cols},
                {"re.emotion_label, re.emotion_confidence" if has_emotion else "NULL AS emotion_label, NULL AS emotion_confidence"},
                {"rt.topic_id" if has_topic else "NULL AS topic_id"}
            FROM reactions r
            JOIN matches m ON m.match_id = r.match_id
            LEFT JOIN teams h ON h.team_id = m.home_team_id
            LEFT JOIN teams a ON a.team_id = m.away_team_id
            {"LEFT JOIN reaction_sentiment rs ON rs.reaction_id = r.reaction_id AND rs.sentiment_method = :sentiment_method" if has_sentiment else ""}
            {"LEFT JOIN reaction_emotion re ON re.reaction_id = r.reaction_id AND re.emotion_method = :emotion_method" if has_emotion else ""}
            {"LEFT JOIN reaction_topic rt ON rt.reaction_id = r.reaction_id AND rt.topic_method = :topic_method" if has_topic else ""}
            WHERE {where_sql}
        """
        query = query.replace(":sentiment_method", "?").replace(":emotion_method", "?").replace(":topic_method", "?")
        extra_params = []
        if has_sentiment:
            extra_params.append(SENTIMENT_METHOD)
        if has_emotion:
            extra_params.append(EMOTION_METHOD)
        if has_topic:
            extra_params.append(TOPIC_METHOD)
        frame = pd.read_sql_query(query, connection, params=[*extra_params, *params])

        topic_catalog = (
            pd.read_sql_query(
                "SELECT topic_id, label, size FROM topics_catalog WHERE topic_method = ?",
                connection, params=(TOPIC_METHOD,),
            )
            if table_exists(connection, "topics_catalog") else pd.DataFrame(columns=["topic_id", "label", "size"])
        )

    if frame.empty:
        return frame

    frame["created_at_utc"] = pd.to_datetime(frame["created_at"], utc=True, errors="coerce", format="mixed")
    frame["created_day"] = frame["created_at_utc"].dt.strftime("%Y-%m-%d")
    frame["match_label"] = [match_label_de(h, a) for h, a in zip(frame["home_team"], frame["away_team"])]
    if not topic_catalog.empty:
        # topic_id kommt aus SQLite als object-Spalte, sobald NULLs dabei sind
        # (Topic-Job noch nicht durch/kein Cluster) -- ohne Angleichung an den
        # int64-Typ von topics_catalog bricht der merge mit einem dtype-Fehler ab.
        frame["topic_id"] = pd.to_numeric(frame["topic_id"], errors="coerce")
        topic_catalog = topic_catalog.copy()
        topic_catalog["topic_id"] = pd.to_numeric(topic_catalog["topic_id"], errors="coerce")
        frame = frame.merge(topic_catalog, on="topic_id", how="left", suffixes=("", "_topic"))
        frame = frame.rename(columns={"label": "topic_label"})
    else:
        frame["topic_label"] = None
    return frame


@st.cache_data(show_spinner=False)
def load_team_aliases(db_mtime: float) -> dict[str, list[str]]:
    """Team-Namens-Aliase je Team (für Team-Erwähnungs-Erkennung, z.B. Bug-Fix
    'Top-Kommentare je Emotion' -- die Emotion-Pipeline kennt anders als Sentiment
    kein home_/away_-Split, daher muss die Team-Zuordnung hier textbasiert erfolgen).
    """
    with connect() as connection:
        rows = pd.read_sql_query(
            """
            SELECT t.team_name, ta.alias
            FROM team_aliases ta
            JOIN teams t ON t.team_id = ta.team_id
            """,
            connection,
        )
    aliases: dict[str, list[str]] = {}
    for row in rows.itertuples(index=False):
        aliases.setdefault(row.team_name, []).append(row.alias)
    return aliases


@st.cache_data(show_spinner=False)
def load_milestones(db_mtime: float) -> pd.DataFrame:
    """Die 5 Turnier-Meilensteine (Spec 2.3): Eröffnungsspiel + vier K.-o.-Runden-Starts."""
    with connect() as connection:
        opening = connection.execute("SELECT MIN(kickoff) FROM matches").fetchone()[0]
        rows = [("Eröffnungsspiel", opening)]
        for stage, label in [
            ("LAST_32", "Sechzehntelfinale"), ("LAST_16", "Achtelfinale"), ("QUARTER_FINALS", "Viertelfinale"),
            ("SEMI_FINALS", "Halbfinale"), ("FINAL", "Finale"),
        ]:
            row = connection.execute("SELECT MIN(kickoff) FROM matches WHERE stage = ?", (stage,)).fetchone()
            if row and row[0]:
                rows.append((label, row[0]))
    return pd.DataFrame(rows, columns=["label", "start_date"])


@st.cache_data(show_spinner=False)
def load_overview_data(db_mtime: float) -> dict[str, object]:
    """Ungefilterte Daten für den Overview-Reiter (unabhängig von den globalen Filtern)."""
    with connect() as connection:
        total_comments = connection.execute("SELECT COUNT(*) FROM reactions").fetchone()[0]
        date_bounds = connection.execute(
            "SELECT MIN(substr(created_at,1,10)), MAX(substr(created_at,1,10)) FROM reactions"
        ).fetchone()

        winner_row = connection.execute(
            """SELECT t.team_name FROM matches m JOIN teams t ON t.team_id = m.winner_team_id
            WHERE m.stage = 'FINAL'"""
        ).fetchone()
        winner = winner_row[0] if winner_row else None

        top_scorer = None
        if table_exists(connection, "top_scorers"):
            row = connection.execute(
                """SELECT player_name, team_name, goals, fetched_at FROM top_scorers
                WHERE competition_code = 'WC' ORDER BY rank LIMIT 1"""
            ).fetchone()
            if row:
                top_scorer = {"player_name": row[0], "team_name": row[1], "goals": row[2], "fetched_at": row[3]}

        most_discussed = connection.execute(
            """
            SELECT h.team_name, a.team_name, COUNT(*) AS n
            FROM reactions r
            JOIN matches m ON m.match_id = r.match_id
            LEFT JOIN teams h ON h.team_id = m.home_team_id
            LEFT JOIN teams a ON a.team_id = m.away_team_id
            GROUP BY r.match_id ORDER BY n DESC LIMIT 1
            """
        ).fetchone()

        volume = pd.read_sql_query(
            """
            SELECT substr(r.created_at, 1, 10) AS day, r.platform, COUNT(*) AS reactions
            FROM reactions r WHERE r.created_at IS NOT NULL
            GROUP BY day, r.platform ORDER BY day
            """,
            connection,
        )

        bracket = pd.read_sql_query(
            """
            SELECT m.match_id, m.stage, m.kickoff,
                h.team_name AS home_team, a.team_name AS away_team,
                m.regular_home_goals, m.regular_away_goals,
                m.extra_time_home_goals, m.extra_time_away_goals,
                m.penalty_home_goals, m.penalty_away_goals,
                w.team_name AS winner_team
            FROM matches m
            LEFT JOIN teams h ON h.team_id = m.home_team_id
            LEFT JOIN teams a ON a.team_id = m.away_team_id
            LEFT JOIN teams w ON w.team_id = m.winner_team_id
            WHERE m.stage IN ('LAST_32','LAST_16','QUARTER_FINALS','SEMI_FINALS','THIRD_PLACE','FINAL')
            ORDER BY m.kickoff
            """,
            connection,
        )

    return {
        "total_comments": total_comments,
        "date_range": date_bounds,
        "winner": winner,
        "top_scorer": top_scorer,
        "most_discussed": most_discussed,
        "volume": volume,
        "milestones": load_milestones(db_mtime),
        "bracket": bracket,
    }
