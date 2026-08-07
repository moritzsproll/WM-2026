"""Aktualisiert die Torschuetzenliste (fuer die Overview-KPI 'Torschuetzenkoenig').

Nutzt den dedizierten /v4/competitions/{code}/scorers-Endpunkt von
football-data.org (der Match-Detail-Endpunkt liefert in unserem Tarif keine
Scorer-Daten). Bei API-Fehlern bleibt die zuletzt erfolgreich abgerufene
Liste in der Datenbank stehen, das Dashboard zeigt dann einen Hinweis mit
Zeitstempel statt eines Absturzes.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.football import fetch_top_scorers

DEFAULT_DB = PROJECT_ROOT / "data/database/wm_fan_reactions.db"


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS top_scorers (
            competition_code TEXT NOT NULL,
            rank INTEGER NOT NULL,
            player_name TEXT,
            team_name TEXT,
            goals INTEGER,
            assists INTEGER,
            played_matches INTEGER,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (competition_code, rank)
        )"""
    )
    connection.commit()


def main() -> int:
    connection = sqlite3.connect(DEFAULT_DB)
    ensure_schema(connection)

    try:
        scorers = fetch_top_scorers(competition="WC", limit=5)
    except RuntimeError as error:
        print(f"Warnung: {error}")
        print("Bestehende Torschuetzenliste in der Datenbank bleibt unveraendert.")
        connection.close()
        return 1

    if not scorers:
        print("Warnung: Football-API lieferte keine Torschuetzendaten (leere Liste).")
        connection.close()
        return 1

    fetched_at = datetime.now(timezone.utc).isoformat()
    with connection:
        connection.execute("DELETE FROM top_scorers WHERE competition_code = 'WC'")
        connection.executemany(
            """INSERT INTO top_scorers (
                competition_code, rank, player_name, team_name, goals, assists, played_matches, fetched_at
            ) VALUES ('WC', ?, ?, ?, ?, ?, ?, ?)""",
            [
                (s["rank"], s["player_name"], s["team_name"], s["goals"], s["assists"], s["played_matches"], fetched_at)
                for s in scorers
            ],
        )

    print(f"Torschuetzenliste aktualisiert: {scorers[0]['player_name']} ({scorers[0]['team_name']}, {scorers[0]['goals']} Tore)")
    connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
