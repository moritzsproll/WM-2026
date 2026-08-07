"""Abruf und Speicherung von WM-Spielen über football-data.org."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

try:
    from dotenv import load_dotenv
except ImportError:  # Umgebungsvariable funktioniert auch ohne optionale .env-Unterstützung.
    def load_dotenv() -> bool:
        return False

BASE_URL = "https://api.football-data.org/v4"


def get_api_key() -> str:
    load_dotenv()
    key = os.getenv("FOOTBALL_DATA_API_KEY", "").strip()
    if not key:
        # Suche sowohl im aktuellen Ordner als auch zuverlässig in der
        # Projektwurzel. Das ist wichtig, wenn Jupyter aus notebooks/ läuft.
        project_root = Path(__file__).resolve().parent.parent
        env_candidates = [Path.cwd() / ".env", project_root / ".env"]
        for env_path in env_candidates:
            if not env_path.exists():
                continue
            for line in env_path.read_text(encoding="utf-8-sig").splitlines():
                name, separator, value = line.partition("=")
                if separator and name.strip() == "FOOTBALL_DATA_API_KEY":
                    key = value.strip().strip('"').strip("'")
                    break
            if key:
                break
    if not key:
        raise RuntimeError("FOOTBALL_DATA_API_KEY fehlt. Siehe README.md.")
    return key


def fetch_world_cup_matches(api_key: str | None = None, season: int | None = None) -> dict[str, Any]:
    params = {"season": season} if season is not None else None
    response = requests.get(
        f"{BASE_URL}/competitions/WC/matches",
        headers={"X-Auth-Token": api_key or get_api_key()},
        params=params,
        timeout=30,
    )
    if response.status_code == 403:
        raise RuntimeError("Football-API: Zugriff verweigert. Schlüssel oder Tarif prüfen.")
    if response.status_code == 429:
        raise RuntimeError("Football-API: Anfragegrenze erreicht. Später erneut versuchen.")
    response.raise_for_status()
    return response.json()


def fetch_top_scorers(
    api_key: str | None = None,
    competition: str = "WC",
    season: int | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Ruft die Torschuetzenliste ueber den dedizierten scorers-Endpunkt ab.

    Der Match-Detail-Endpunkt liefert in diesem Tarif kein goals/scorer-Array
    (getestet); /v4/competitions/{code}/scorers existiert separat und
    funktioniert. Wirft RuntimeError mit verstaendlicher Meldung bei
    Rate-Limit, fehlenden Rechten oder Netzwerkproblemen, statt still zu
    scheitern.
    """
    params: dict[str, Any] = {"limit": limit}
    if season is not None:
        params["season"] = season
    try:
        response = requests.get(
            f"{BASE_URL}/competitions/{competition}/scorers",
            headers={"X-Auth-Token": api_key or get_api_key()},
            params=params,
            timeout=30,
        )
    except requests.exceptions.Timeout as error:
        raise RuntimeError("Football-API: Zeitüberschreitung beim Abruf der Torschützenliste.") from error
    except requests.exceptions.ConnectionError as error:
        raise RuntimeError("Football-API: Keine Verbindung möglich (Netzwerkproblem).") from error

    if response.status_code == 403:
        raise RuntimeError("Football-API: Zugriff verweigert. Schlüssel oder Tarif prüfen.")
    if response.status_code == 429:
        raise RuntimeError("Football-API: Anfragegrenze erreicht. Später erneut versuchen.")
    response.raise_for_status()

    scorers = response.json().get("scorers", [])
    return [
        {
            "rank": index + 1,
            "player_name": (entry.get("player") or {}).get("name"),
            "team_name": (entry.get("team") or {}).get("name"),
            "goals": entry.get("goals"),
            "assists": entry.get("assists"),
            "played_matches": entry.get("playedMatches"),
        }
        for index, entry in enumerate(scorers)
    ]


def save_raw_payload(payload: dict[str, Any], directory: str | Path = "data/raw/football") -> Path:
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = output / f"world_cup_matches_{stamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _winner_team_id(match: dict[str, Any]) -> int | None:
    winner = (match.get("score") or {}).get("winner")
    if winner == "HOME_TEAM":
        return (match.get("homeTeam") or {}).get("id")
    if winner == "AWAY_TEAM":
        return (match.get("awayTeam") or {}).get("id")
    return None


def _decision_type(score: dict[str, Any]) -> str | None:
    duration = score.get("duration")
    if duration:
        return duration
    penalties = score.get("penalties") or {}
    extra_time = score.get("extraTime") or {}
    if penalties.get("home") is not None:
        return "PENALTY_SHOOTOUT"
    if extra_time.get("home") is not None:
        return "EXTRA_TIME"
    return "REGULAR" if score.get("fullTime") else None


def store_world_cup_data(connection: sqlite3.Connection, payload: dict[str, Any]) -> tuple[int, int]:
    competition = payload.get("competition") or {}
    season_data = payload.get("season") or {}
    season = season_data.get("startDate", "")[:4]
    season_value = int(season) if season.isdigit() else None
    teams: dict[int, tuple[int, str, str]] = {}
    match_rows: list[tuple[Any, ...]] = []

    for match in payload.get("matches", []):
        home = match.get("homeTeam") or {}
        away = match.get("awayTeam") or {}
        for team in (home, away):
            if team.get("id") is not None:
                teams[team["id"]] = (team["id"], team.get("tla") or "", team.get("name") or "Unbekannt")

        score = match.get("score") or {}
        regular = score.get("regularTime") or score.get("fullTime") or {}
        extra = score.get("extraTime") or {}
        penalties = score.get("penalties") or {}
        match_rows.append((
            match.get("id"), competition.get("code") or "WC", season_value,
            match.get("utcDate"), match.get("stage"), match.get("group"),
            home.get("id"), away.get("id"), regular.get("home"), regular.get("away"),
            extra.get("home"), extra.get("away"), penalties.get("home"), penalties.get("away"),
            _winner_team_id(match), _decision_type(score), match.get("status") or "UNKNOWN",
        ))

    with connection:
        connection.executemany(
            "INSERT INTO teams(team_id, team_code, team_name) VALUES (?, ?, ?) "
            "ON CONFLICT(team_id) DO UPDATE SET team_code=excluded.team_code, team_name=excluded.team_name",
            teams.values(),
        )
        connection.executemany(
            """INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id) DO UPDATE SET
            competition_code=excluded.competition_code, season=excluded.season, kickoff=excluded.kickoff,
            stage=excluded.stage, group_name=excluded.group_name, home_team_id=excluded.home_team_id,
            away_team_id=excluded.away_team_id, regular_home_goals=excluded.regular_home_goals,
            regular_away_goals=excluded.regular_away_goals,
            extra_time_home_goals=excluded.extra_time_home_goals,
            extra_time_away_goals=excluded.extra_time_away_goals,
            penalty_home_goals=excluded.penalty_home_goals,
            penalty_away_goals=excluded.penalty_away_goals,
            winner_team_id=excluded.winner_team_id, decision_type=excluded.decision_type,
            status=excluded.status""",
            match_rows,
        )
    return len(teams), len(match_rows)


def export_match_catalog(connection: sqlite3.Connection, path: str | Path = "data/exports/match_catalog.csv") -> Path:
    query = """SELECT m.match_id, m.kickoff, m.stage, m.status,
    ht.team_code AS home_team_code, ht.team_name AS home_team_name,
    at.team_code AS away_team_code, at.team_name AS away_team_name
    FROM matches m
    LEFT JOIN teams ht ON ht.team_id = m.home_team_id
    LEFT JOIN teams at ON at.team_id = m.away_team_id
    ORDER BY m.kickoff, m.match_id"""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    pd.read_sql_query(query, connection).to_csv(output, index=False, encoding="utf-8-sig")
    return output
