"""SQLite-Verbindung und Datenbankschema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

DEFAULT_DB_PATH = Path("data/database/wm_fan_reactions.db")

EXPORT_TABLES = [
    "teams",
    "team_aliases",
    "matches",
    "bluesky_posts_raw",
    "youtube_videos",
    "youtube_comments_raw",
    "reactions",
    "bluesky_search_hits",
    "bluesky_post_validation",
    "reaction_matches",
    "collection_runs",
]


def connect_database(path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Öffnet SQLite und aktiviert die Prüfung von Fremdschlüsseln."""
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(connection: sqlite3.Connection) -> None:
    """Legt alle Tabellen und Indizes an, sofern sie noch nicht existieren."""
    schema_path = Path(__file__).with_name("schema.sql")
    connection.executescript(schema_path.read_text(encoding="utf-8"))
    # Bestehende Projekte werden ohne Datenverlust auf die neuen
    # Zuordnungstabellen migriert.
    connection.execute(
        """INSERT OR IGNORE INTO reaction_matches(reaction_id, match_id)
        SELECT reaction_id, match_id FROM reactions"""
    )
    connection.execute(
        """INSERT OR IGNORE INTO bluesky_search_hits(post_uri, match_id, search_query, collected_at)
        SELECT post_uri, candidate_match_id, search_query, collected_at
        FROM bluesky_posts_raw"""
    )
    connection.commit()


def export_all_tables(
    connection: sqlite3.Connection,
    output_dir: str | Path = "data/exports",
) -> dict[str, Path]:
    """Exportiert alle Projekttabellen als Excel-freundliche CSV-Dateien."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for table in EXPORT_TABLES:
        path = output / f"{table}.csv"
        pd.read_sql_query(f'SELECT * FROM "{table}"', connection).to_csv(
            path, index=False, encoding="utf-8-sig"
        )
        paths[table] = path

    validation_path = output / "bluesky_validation_report.csv"
    pd.read_sql_query(
        """SELECT v.match_id, h.team_name AS home_team, a.team_name AS away_team,
        v.post_uri, p.created_at, p.author_handle, p.text_original,
        v.validation_status, v.rejection_reason, v.content_type,
        GROUP_CONCAT(DISTINCT s.search_query) AS matched_queries
        FROM bluesky_post_validation v
        JOIN bluesky_posts_raw p ON p.post_uri=v.post_uri
        JOIN matches m ON m.match_id=v.match_id
        LEFT JOIN teams h ON h.team_id=m.home_team_id
        LEFT JOIN teams a ON a.team_id=m.away_team_id
        LEFT JOIN bluesky_search_hits s ON s.post_uri=v.post_uri AND s.match_id=v.match_id
        GROUP BY v.post_uri, v.match_id ORDER BY v.match_id, p.created_at""",
        connection,
    ).to_csv(validation_path, index=False, encoding="utf-8-sig")
    paths["bluesky_validation_report"] = validation_path

    joined_path = output / "reactions_with_matches.csv"
    pd.read_sql_query(
        """SELECT r.*, rm.match_id AS assigned_match_id,
        h.team_name AS home_team, a.team_name AS away_team
        FROM reactions r
        JOIN reaction_matches rm ON rm.reaction_id=r.reaction_id
        JOIN matches m ON m.match_id=rm.match_id
        LEFT JOIN teams h ON h.team_id=m.home_team_id
        LEFT JOIN teams a ON a.team_id=m.away_team_id
        ORDER BY rm.match_id, r.created_at""",
        connection,
    ).to_csv(joined_path, index=False, encoding="utf-8-sig")
    paths["reactions_with_matches"] = joined_path
    return paths
