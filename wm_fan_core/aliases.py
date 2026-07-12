"""Pflege alternativer Mannschaftsnamen für Suchanfragen."""

from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path

import pandas as pd

CURATED_ALIASES = {
    "GER": [("Deutschland", "de"), ("DFB", "de")],
    "BRA": [("Brasil", "pt"), ("Brasilien", "de"), ("Selecao", "pt")],
    "ARG": [("Argentinien", "de"), ("Albiceleste", "es")],
    "ESP": [("España", "es"), ("Spanien", "de")],
    "FRA": [("Frankreich", "de"), ("Les Bleus", "fr")],
    "ENG": [("England national team", "en"), ("Three Lions", "en")],
    "NED": [("Nederland", "nl"), ("Holland", "nl"), ("Niederlande", "de")],
    "POR": [("Portugal national team", "en"), ("Seleção Portuguesa", "pt")],
    "SUI": [("Schoweiz", "de"), ("Suisse", "fr"), ("Svizzera", "it")],
    "AUT": [("Österreich", "de")],
    "BEL": [("Belgique", "fr"), ("België", "nl"), ("Belgien", "de")],
    "CRO": [("Hrvatska", "hr"), ("Kroatien", "de")],
    "CZE": [("Czech Republic", "en"), ("Česko", "cs"), ("Tschechien", "de")],
    "BIH": [("Bosnia", "en"), ("Bosna i Hercegovina", "bs")],
    "CIV": [("Côte d'Ivoire", "fr"), ("Cote d'Ivoire", "fr")],
    "COD": [("DR Congo", "en"), ("RD Congo", "fr")],
    "CPV": [("Cape Verde", "en"), ("Cabo Verde", "pt")],
    "KOR": [("Korea Republic", "en"), ("대한민국", "ko")],
    "USA": [("USA", "en"), ("USMNT", "en"), ("United States national team", "en")],
    "KSA": [("Saudi", "en"), ("Saudi-Arabien", "de")],
    "RSA": [("South Africa national team", "en"), ("Bafana Bafana", "en")],
    "MAR": [("Maroc", "fr"), ("Marokko", "de"), ("Atlas Lions", "en")],
    "TUR": [("Türkiye", "tr"), ("Türkei", "de")],
    "IRN": [("Team Melli", "fa")],
    "JPN": [("Nippon", "ja"), ("Samurai Blue", "en")],
    "CUW": [("Curacao", "ascii")],
}


def add_alias(connection: sqlite3.Connection, team_id: int, alias: str, language: str | None = None) -> None:
    alias = alias.strip()
    if not alias:
        raise ValueError("Alias darf nicht leer sein.")
    with connection:
        connection.execute(
            "INSERT INTO team_aliases(team_id, alias, language) VALUES (?, ?, ?) "
            "ON CONFLICT(team_id, alias) DO UPDATE SET language=excluded.language",
            (team_id, alias, language),
        )


def seed_default_aliases(connection: sqlite3.Connection) -> int:
    """Erzeugt für jedes Team zunächst Name und Code als Suchaliase."""
    teams = connection.execute("SELECT team_id, team_code, team_name FROM teams").fetchall()
    before = connection.total_changes
    for team in teams:
        add_alias(connection, team["team_id"], team["team_name"], None)
        if team["team_code"]:
            add_alias(connection, team["team_id"], team["team_code"], "code")
        ascii_name = unicodedata.normalize("NFKD", team["team_name"]).encode("ascii", "ignore").decode()
        if ascii_name and ascii_name != team["team_name"]:
            add_alias(connection, team["team_id"], ascii_name, "ascii")
        for alias, language in CURATED_ALIASES.get(team["team_code"], []):
            add_alias(connection, team["team_id"], alias, language)
    return connection.total_changes - before


def match_queries(connection: sqlite3.Connection, match_id: int, max_queries: int = 8) -> list[str]:
    """Erzeugt wenige, nachvollziehbare Suchvarianten für ein Match."""
    match = connection.execute(
        """SELECT h.team_name home_name, h.team_code home_code,
        a.team_name away_name, a.team_code away_code,
        m.home_team_id, m.away_team_id
        FROM matches m JOIN teams h ON h.team_id=m.home_team_id
        JOIN teams a ON a.team_id=m.away_team_id WHERE m.match_id=?""",
        (match_id,),
    ).fetchone()
    if match is None:
        raise ValueError(f"Match {match_id} besitzt noch keine beiden Mannschaften.")
    home_aliases = [row[0] for row in connection.execute(
        "SELECT alias FROM team_aliases WHERE team_id=? ORDER BY alias_id", (match["home_team_id"],)
    )]
    away_aliases = [row[0] for row in connection.execute(
        "SELECT alias FROM team_aliases WHERE team_id=? ORDER BY alias_id", (match["away_team_id"],)
    )]
    candidates = [
        f"{match['home_name']} {match['away_name']}",
        f"{match['home_code']} {match['away_code']}",
    ]
    candidates.extend(f"{alias} {match['away_name']}" for alias in home_aliases[2:])
    candidates.extend(f"{match['home_name']} {alias}" for alias in away_aliases[2:])
    result: list[str] = []
    for query in candidates:
        if query.casefold() not in {item.casefold() for item in result}:
            result.append(query)
        if len(result) >= max_queries:
            break
    return result


def import_aliases_csv(connection: sqlite3.Connection, path: str | Path) -> int:
    """Importiert zusätzliche, gemeinsam gepflegte Aliase über den Teamcode."""
    frame = pd.read_csv(path).fillna("")
    expected = ["team_code", "alias", "language"]
    if list(frame.columns) != expected:
        raise ValueError(f"Alias-CSV benötigt exakt diese Spalten: {expected}")
    before = connection.total_changes
    for row in frame.itertuples(index=False):
        team = connection.execute(
            "SELECT team_id FROM teams WHERE team_code=?", (str(row.team_code).strip(),)
        ).fetchone()
        if team is None:
            raise ValueError(f"Unbekannter Teamcode in Alias-CSV: {row.team_code}")
        add_alias(connection, team["team_id"], str(row.alias), str(row.language) or None)
    return connection.total_changes - before
