"""Aktualisiert die vier letzten WM-2026-Spiele in SQLite und den Exporten."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.football import export_match_catalog


DB_PATH = PROJECT_ROOT / "data/database/wm_fan_reactions.db"
EXPORTS_DIR = PROJECT_ROOT / "data/exports"

FINAL_FOUR = [
    {
        "match_id": 537387,
        "home_team_id": 773,
        "away_team_id": 760,
        "regular_home_goals": 0,
        "regular_away_goals": 2,
        "extra_time_home_goals": None,
        "extra_time_away_goals": None,
        "penalty_home_goals": None,
        "penalty_away_goals": None,
        "winner_team_id": 760,
        "decision_type": "REGULAR",
        "status": "FINISHED",
    },
    {
        "match_id": 537388,
        "home_team_id": 770,
        "away_team_id": 762,
        "regular_home_goals": 1,
        "regular_away_goals": 2,
        "extra_time_home_goals": None,
        "extra_time_away_goals": None,
        "penalty_home_goals": None,
        "penalty_away_goals": None,
        "winner_team_id": 762,
        "decision_type": "REGULAR",
        "status": "FINISHED",
    },
    {
        "match_id": 537389,
        "home_team_id": 773,
        "away_team_id": 770,
        "regular_home_goals": 4,
        "regular_away_goals": 6,
        "extra_time_home_goals": None,
        "extra_time_away_goals": None,
        "penalty_home_goals": None,
        "penalty_away_goals": None,
        "winner_team_id": 770,
        "decision_type": "REGULAR",
        "status": "FINISHED",
    },
    {
        "match_id": 537390,
        "home_team_id": 760,
        "away_team_id": 762,
        "regular_home_goals": 0,
        "regular_away_goals": 0,
        "extra_time_home_goals": 1,
        "extra_time_away_goals": 0,
        "penalty_home_goals": None,
        "penalty_away_goals": None,
        "winner_team_id": 760,
        "decision_type": "EXTRA_TIME",
        "status": "FINISHED",
    },
]


def update_sqlite() -> None:
    with sqlite3.connect(DB_PATH) as connection:
        with connection:
            connection.executemany(
                """UPDATE matches SET
                    home_team_id=:home_team_id,
                    away_team_id=:away_team_id,
                    regular_home_goals=:regular_home_goals,
                    regular_away_goals=:regular_away_goals,
                    extra_time_home_goals=:extra_time_home_goals,
                    extra_time_away_goals=:extra_time_away_goals,
                    penalty_home_goals=:penalty_home_goals,
                    penalty_away_goals=:penalty_away_goals,
                    winner_team_id=:winner_team_id,
                    decision_type=:decision_type,
                    status=:status
                WHERE match_id=:match_id""",
                FINAL_FOUR,
            )
        export_match_catalog(connection, EXPORTS_DIR / "match_catalog.csv")
        matches = pd.read_sql_query('SELECT * FROM "matches" ORDER BY kickoff, match_id', connection)
        matches.to_csv(EXPORTS_DIR / "matches.csv", index=False, encoding="utf-8-sig")


def main() -> int:
    update_sqlite()
    print("Final four match metadata updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
