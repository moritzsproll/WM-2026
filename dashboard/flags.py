"""Länder-Flaggen (Unicode-Emoji) und deutsche Team-Namen für die Anzeige.

Wichtig: Die Datenbank speichert Team-Namen auf Englisch (aus football-data.org).
Diese englischen Namen bleiben überall in der Filter-/Vergleichslogik (WHERE-Klauseln,
== -Vergleiche für Sieger/Heim-Auswärts-Zuordnung) unverändert bestehen -- nur beim
Rendern von sichtbarem Text wird über team_de() ins Deutsche übersetzt.
"""

from __future__ import annotations

# England/Schottland haben keinen ISO-3166-1-Ländercode -- ihre Flaggen sind
# Unicode-Tag-Sequenzen (schwarze Flagge + versteckte "gbeng"/"gbsct"-Tag-Zeichen).
# Ein Ersatz durch den Union Jack waere im Fussball-Kontext schlicht falsch.
SUBDIVISION_TAG_CODES = {
    "England": "gbeng",
    "Scotland": "gbsct",
}


def _tag_flag(subdivision_code: str) -> str:
    tag_chars = "".join(chr(0xE0000 + ord(letter)) for letter in subdivision_code)
    return "\U0001F3F4" + tag_chars + "\U000E007F"


# ISO-3166-1-alpha-2 je WM-2026-Team (England/Schottland siehe SUBDIVISION_TAG_CODES oben).
TEAM_ISO_CODES = {
    "Algeria": "DZ", "Argentina": "AR", "Australia": "AU", "Austria": "AT",
    "Belgium": "BE", "Bosnia-Herzegovina": "BA", "Brazil": "BR", "Canada": "CA",
    "Cape Verde Islands": "CV", "Colombia": "CO", "Congo DR": "CD", "Croatia": "HR",
    "Curaçao": "CW", "Czechia": "CZ", "Ecuador": "EC", "Egypt": "EG", "France": "FR",
    "Germany": "DE", "Ghana": "GH", "Haiti": "HT", "Iran": "IR", "Iraq": "IQ",
    "Ivory Coast": "CI", "Japan": "JP", "Jordan": "JO", "Mexico": "MX", "Morocco": "MA",
    "Netherlands": "NL", "New Zealand": "NZ", "Norway": "NO", "Panama": "PA",
    "Paraguay": "PY", "Portugal": "PT", "Qatar": "QA", "Saudi Arabia": "SA",
    "Senegal": "SN", "South Africa": "ZA", "South Korea": "KR", "Spain": "ES",
    "Sweden": "SE", "Switzerland": "CH", "Tunisia": "TN", "Turkey": "TR",
    "United States": "US", "Uruguay": "UY", "Uzbekistan": "UZ",
}

TEAM_NAMES_DE = {
    "Algeria": "Algerien", "Argentina": "Argentinien", "Australia": "Australien",
    "Austria": "Österreich", "Belgium": "Belgien", "Bosnia-Herzegovina": "Bosnien-Herzegowina",
    "Brazil": "Brasilien", "Canada": "Kanada", "Cape Verde Islands": "Kap Verde",
    "Colombia": "Kolumbien", "Congo DR": "DR Kongo", "Croatia": "Kroatien",
    "Curaçao": "Curaçao", "Czechia": "Tschechien", "Ecuador": "Ecuador",
    "Egypt": "Ägypten", "England": "England", "France": "Frankreich",
    "Germany": "Deutschland", "Ghana": "Ghana", "Haiti": "Haiti", "Iran": "Iran",
    "Iraq": "Irak", "Ivory Coast": "Elfenbeinküste", "Japan": "Japan",
    "Jordan": "Jordanien", "Mexico": "Mexiko", "Morocco": "Marokko",
    "Netherlands": "Niederlande", "New Zealand": "Neuseeland", "Norway": "Norwegen",
    "Panama": "Panama", "Paraguay": "Paraguay", "Portugal": "Portugal",
    "Qatar": "Katar", "Saudi Arabia": "Saudi-Arabien", "Scotland": "Schottland",
    "Senegal": "Senegal", "South Africa": "Südafrika", "South Korea": "Südkorea",
    "Spain": "Spanien", "Sweden": "Schweden", "Switzerland": "Schweiz",
    "Tunisia": "Tunesien", "Turkey": "Türkei", "United States": "USA",
    "Uruguay": "Uruguay", "Uzbekistan": "Usbekistan",
}


def flag(team_name: str | None) -> str:
    """Flaggen-Emoji aus Regional-Indicator-Symbolen (oder Tag-Sequenz fuer England/
    Schottland), oder '' wenn kein Mapping da ist."""
    if team_name in SUBDIVISION_TAG_CODES:
        return _tag_flag(SUBDIVISION_TAG_CODES[team_name])
    code = TEAM_ISO_CODES.get(team_name or "")
    if not code:
        return ""
    return "".join(chr(0x1F1E6 + ord(letter) - ord("A")) for letter in code)


def team_de(team_name: str | None) -> str:
    """Deutscher Anzeigename eines Teams; Fallback auf den Originalnamen ohne Mapping."""
    if not team_name:
        return team_name or ""
    return TEAM_NAMES_DE.get(team_name, team_name)


def match_label_de(home: str | None, away: str | None) -> str:
    return f"{team_de(home) or '?'} vs {team_de(away) or '?'}"
