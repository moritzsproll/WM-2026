"""Baut die SQLite-Datenbank aus den vorhandenen Rohdaten auf."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.bluesky_import import import_bluesky_raw_files, promote_bluesky_matches
from wm_fan_core.database import connect_database, export_all_tables, initialize_database
from wm_fan_core.youtube_import import import_youtube_files


def _table_count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _none_if_nan(value: object) -> object:
    return None if pd.isna(value) else value


def ensure_reference_data(connection: sqlite3.Connection, exports_dir: Path) -> None:
    """Lädt Teams, Matches und Aliase aus Exports, falls die DB noch leer ist."""
    if _table_count(connection, "teams") and _table_count(connection, "matches"):
        return

    teams_path = exports_dir / "teams.csv"
    matches_path = exports_dir / "matches.csv"
    aliases_path = exports_dir / "team_aliases.csv"
    missing = [path for path in (teams_path, matches_path, aliases_path) if not path.exists()]
    if missing:
        names = ", ".join(str(path) for path in missing)
        raise FileNotFoundError(f"Stammdaten fehlen für frische DB: {names}")

    teams = pd.read_csv(teams_path)
    matches = pd.read_csv(matches_path)
    aliases = pd.read_csv(aliases_path)

    with connection:
        connection.executemany(
            """INSERT INTO teams(team_id, team_code, team_name)
            VALUES (?, ?, ?)
            ON CONFLICT(team_id) DO UPDATE SET
            team_code=excluded.team_code, team_name=excluded.team_name""",
            [
                (int(row.team_id), _none_if_nan(row.team_code), str(row.team_name))
                for row in teams.itertuples(index=False)
            ],
        )
        match_rows = [
            tuple(_none_if_nan(value) for value in row)
            for row in matches.itertuples(index=False, name=None)
        ]
        connection.executemany(
            """INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id) DO UPDATE SET
            competition_code=excluded.competition_code,
            season=excluded.season,
            kickoff=excluded.kickoff,
            stage=excluded.stage,
            group_name=excluded.group_name,
            home_team_id=excluded.home_team_id,
            away_team_id=excluded.away_team_id,
            regular_home_goals=excluded.regular_home_goals,
            regular_away_goals=excluded.regular_away_goals,
            extra_time_home_goals=excluded.extra_time_home_goals,
            extra_time_away_goals=excluded.extra_time_away_goals,
            penalty_home_goals=excluded.penalty_home_goals,
            penalty_away_goals=excluded.penalty_away_goals,
            winner_team_id=excluded.winner_team_id,
            decision_type=excluded.decision_type,
            status=excluded.status""",
            match_rows,
        )
        if not _table_count(connection, "team_aliases"):
            connection.executemany(
                """INSERT INTO team_aliases(alias_id, team_id, alias, language)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(alias_id) DO UPDATE SET
                team_id=excluded.team_id,
                alias=excluded.alias,
                language=excluded.language""",
                [
                    (
                        int(row.alias_id),
                        int(row.team_id),
                        str(row.alias),
                        _none_if_nan(row.language),
                    )
                    for row in aliases.itertuples(index=False)
                ],
            )


def clear_platform_tables(connection: sqlite3.Connection) -> None:
    """Entfernt alte Plattformdaten, damit der Import dem Raw-Stand entspricht."""
    with connection:
        connection.execute("DELETE FROM reaction_matches")
        connection.execute("DELETE FROM reactions WHERE platform IN ('youtube', 'bluesky')")
        connection.execute("DELETE FROM bluesky_post_validation")
        connection.execute("DELETE FROM bluesky_search_hits")
        connection.execute("DELETE FROM bluesky_posts_raw")
        connection.execute("DELETE FROM youtube_comments_raw")
        connection.execute("DELETE FROM youtube_videos")
        connection.execute("DELETE FROM collection_runs WHERE platform IN ('youtube', 'bluesky')")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=PROJECT_ROOT / "data/database/wm_fan_reactions.db")
    parser.add_argument("--exports-dir", type=Path, default=PROJECT_ROOT / "data/exports")
    parser.add_argument("--youtube-dir", type=Path, default=PROJECT_ROOT / "data/raw/youtube")
    parser.add_argument("--bluesky-dir", type=Path, default=PROJECT_ROOT / "data/raw/bluesky")
    parser.add_argument(
        "--keep-existing-platform-data",
        action="store_true",
        help="Alte Plattformdaten nicht vorher löschen; Import läuft dann als Upsert.",
    )
    parser.add_argument(
        "--export-csv",
        action="store_true",
        help="Nach dem DB-Aufbau zusätzlich data/exports/*.csv aktualisieren.",
    )
    args = parser.parse_args()

    connection = connect_database(args.db)
    initialize_database(connection)
    ensure_reference_data(connection, args.exports_dir)

    if not args.keep_existing_platform_data:
        clear_platform_tables(connection)

    video_count, comment_count, youtube_changes = import_youtube_files(
        connection,
        args.youtube_dir / "youtube_videos.csv",
        args.youtube_dir / "youtube_comments.csv",
        require_three_videos=True,
    )
    post_count, hit_count, run_count = import_bluesky_raw_files(
        connection,
        args.bluesky_dir / "bluesky_posts_raw.csv",
        args.bluesky_dir / "bluesky_search_hits.csv",
        args.bluesky_dir / "bluesky_collection_runs.csv",
    )
    accepted, rejected = promote_bluesky_matches(connection)

    if args.export_csv:
        export_all_tables(connection, args.exports_dir)

    print(f"DB: {args.db}")
    print(f"YouTube: {video_count} videos, {comment_count} comments, {youtube_changes} changes")
    print(f"Bluesky raw: {post_count} posts, {hit_count} search hits, {run_count} runs")
    print(f"Bluesky reactions: {accepted} accepted, {rejected} rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
