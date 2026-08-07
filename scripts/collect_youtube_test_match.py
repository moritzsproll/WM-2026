#!/usr/bin/env python3
"""Collect YouTube data for the fixed Germany vs Curacao test match."""

from __future__ import annotations

import argparse
import csv
import html
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*_args: Any, **_kwargs: Any) -> bool:
        return False


REPO_ROOT = Path(__file__).resolve().parent.parent
VIDEO_COLUMNS = [
    "video_id",
    "match_id",
    "video_title",
    "channel_name",
    "published_at",
    "video_url",
    "search_query",
    "selection_rank",
]
COMMENT_COLUMNS = [
    "comment_id",
    "video_id",
    "text_original",
    "published_at",
    "updated_at",
    "author_name",
    "like_count",
    "reply_count",
]
TRANSLATION_COLUMNS = ["comment_id", "video_id", "text_original", "text_de"]
VIDEO_IDS = ["WJubGFRy83k", "Lcsz482_7bA", "B6-Z5ul2ccQ"]
VIDEO_URLS = {
    video_id: f"https://www.youtube.com/watch?v={video_id}"
    for video_id in VIDEO_IDS
}
SELECTION_RANKS = {
    "WJubGFRy83k": 1,
    "Lcsz482_7bA": 2,
    "B6-Z5ul2ccQ": 3,
}
SEARCH_QUERY = "Deutschland Curacao WM 2026 - manuell ausgewaehltes Video"
EXPECTED_MATCH_ID = 537351
TARGET_HOME_CODE = "GER"
TARGET_AWAY_CODE = "CUW"
TARGET_HOME_NAME = "Germany"
TARGET_AWAY_NAME = "Curaçao"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3"


class CollectionError(RuntimeError):
    """Raised for expected collection and validation failures."""


@dataclass(frozen=True)
class MatchRecord:
    match_id: int
    kickoff: str
    stage: str
    status: str
    home_team_code: str
    home_team_name: str
    away_team_code: str
    away_team_name: str


def project_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else REPO_ROOT / path


def read_api_key() -> str:
    load_dotenv(REPO_ROOT / ".env")
    key = os.getenv("YOUTUBE_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if key:
        return key

    env_path = REPO_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() in {"YOUTUBE_API_KEY", "GOOGLE_API_KEY"}:
                key = value.strip().strip('"').strip("'")
                if key:
                    return key
    raise CollectionError(
        "YOUTUBE_API_KEY oder GOOGLE_API_KEY fehlt. Setze die Variable in der Umgebung "
        "oder lege lokal eine nicht versionierte .env-Datei an."
    )


def locate_match_catalog(explicit_path: str | None = None) -> Path:
    candidates = []
    if explicit_path:
        candidates.append(project_path(explicit_path))
    candidates.extend([
        REPO_ROOT / "match_catalog.csv",
        REPO_ROOT / "data" / "exports" / "match_catalog.csv",
    ])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise CollectionError(
        "match_catalog.csv wurde nicht gefunden. Erwartet wird sie in der Projektwurzel "
        "oder unter data/exports/match_catalog.csv."
    )


def read_target_match(catalog_path: Path) -> MatchRecord:
    with catalog_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    matches = [
        row for row in rows
        if row.get("home_team_code") == TARGET_HOME_CODE
        and row.get("away_team_code") == TARGET_AWAY_CODE
    ]
    if not matches:
        matches = [
            row for row in rows
            if row.get("home_team_name") == TARGET_HOME_NAME
            and row.get("away_team_name") == TARGET_AWAY_NAME
        ]
    if len(matches) != 1:
        raise CollectionError(
            f"Deutschland gegen Curacao konnte im Match-Katalog nicht eindeutig gefunden werden "
            f"(Treffer: {len(matches)})."
        )
    row = matches[0]
    try:
        match_id = int(row["match_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CollectionError("Der Match-Katalog enthaelt keine gueltige match_id.") from exc
    return MatchRecord(
        match_id=match_id,
        kickoff=row.get("kickoff", ""),
        stage=row.get("stage", ""),
        status=row.get("status", ""),
        home_team_code=row.get("home_team_code", ""),
        home_team_name=row.get("home_team_name", ""),
        away_team_code=row.get("away_team_code", ""),
        away_team_name=row.get("away_team_name", ""),
    )


def youtube_get(session: requests.Session, endpoint: str, api_key: str, params: dict[str, Any]) -> dict[str, Any]:
    request_params = dict(params)
    request_params["key"] = api_key
    url = f"{YOUTUBE_API}/{endpoint}"
    for attempt in range(1, 4):
        response = session.get(url, params=request_params, timeout=30)
        if response.status_code in {500, 502, 503, 504} and attempt < 3:
            time.sleep(2 * attempt)
            continue
        if response.status_code == 403:
            message = response.text
            if "commentsDisabled" in message:
                raise CollectionError("commentsDisabled")
            if "quotaExceeded" in message:
                raise CollectionError("quotaExceeded")
            raise CollectionError(f"YouTube API Zugriff verweigert ({response.status_code}).")
        if response.status_code == 404:
            raise CollectionError(f"YouTube API Ressource nicht gefunden ({endpoint}).")
        response.raise_for_status()
        return response.json()
    response.raise_for_status()
    return response.json()


def fetch_video_metadata(session: requests.Session, api_key: str, match: MatchRecord) -> list[dict[str, Any]]:
    payload = youtube_get(
        session,
        "videos",
        api_key,
        {
            "part": "snippet",
            "id": ",".join(VIDEO_IDS),
            "maxResults": 50,
        },
    )
    items_by_id = {item["id"]: item for item in payload.get("items", [])}
    missing = [video_id for video_id in VIDEO_IDS if video_id not in items_by_id]
    if missing:
        raise CollectionError(f"Nicht erreichbare oder fehlende Video-ID(s): {', '.join(missing)}")

    rows = []
    for video_id in VIDEO_IDS:
        snippet = items_by_id[video_id].get("snippet") or {}
        rows.append({
            "video_id": video_id,
            "match_id": match.match_id,
            "video_title": html.unescape(snippet.get("title") or "").strip(),
            "channel_name": html.unescape(snippet.get("channelTitle") or "").strip(),
            "published_at": snippet.get("publishedAt") or "",
            "video_url": VIDEO_URLS[video_id],
            "search_query": SEARCH_QUERY,
            "selection_rank": SELECTION_RANKS[video_id],
        })
    return rows


def fetch_comments_for_video(session: requests.Session, api_key: str, video_id: str) -> tuple[list[dict[str, Any]], str | None]:
    rows: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        params = {
            "part": "snippet",
            "videoId": video_id,
            "maxResults": 100,
            "textFormat": "plainText",
            "order": "time",
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            payload = youtube_get(session, "commentThreads", api_key, params)
        except CollectionError as exc:
            if str(exc) in {"commentsDisabled", "quotaExceeded"}:
                return rows, str(exc)
            raise

        for item in payload.get("items", []):
            snippet = item.get("snippet") or {}
            top = (snippet.get("topLevelComment") or {}).get("snippet") or {}
            comment_id = (snippet.get("topLevelComment") or {}).get("id") or item.get("id")
            text = html.unescape(top.get("textOriginal") or "").strip()
            if not comment_id or not text:
                continue
            rows.append({
                "comment_id": comment_id,
                "video_id": video_id,
                "text_original": text,
                "published_at": top.get("publishedAt") or "",
                "updated_at": top.get("updatedAt") or top.get("publishedAt") or "",
                "author_name": html.unescape(top.get("authorDisplayName") or "").strip(),
                "like_count": int(top.get("likeCount") or 0),
                "reply_count": int(snippet.get("totalReplyCount") or 0),
            })

        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    return rows, None


def read_csv_or_empty(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [column for column in columns if column not in frame.columns]
    extra = [column for column in frame.columns if column not in columns]
    if missing or extra:
        raise CollectionError(f"Ungueltige Spalten in {path}: missing={missing}, extra={extra}")
    return frame[columns]


def write_csv(path: Path, rows: pd.DataFrame, columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(path, columns=columns, index=False, encoding="utf-8", lineterminator="\n")


def merge_rows(
    videos_path: Path,
    comments_path: Path,
    new_videos: list[dict[str, Any]],
    new_comments: list[dict[str, Any]],
    match: MatchRecord,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    existing_videos = read_csv_or_empty(videos_path, VIDEO_COLUMNS)
    existing_comments = read_csv_or_empty(comments_path, COMMENT_COLUMNS)
    new_videos_frame = pd.DataFrame(new_videos, columns=VIDEO_COLUMNS).astype(str)
    new_comments_frame = pd.DataFrame(new_comments, columns=COMMENT_COLUMNS).astype(str)

    kept_videos = existing_videos[
        (existing_videos["match_id"].astype(str) != str(match.match_id))
        & (~existing_videos["video_id"].isin(VIDEO_IDS))
    ]
    target_video_ids = set(new_videos_frame["video_id"].astype(str))
    kept_comments = existing_comments[
        ~existing_comments["video_id"].isin(target_video_ids)
        & ~existing_comments["comment_id"].isin(new_comments_frame["comment_id"])
    ]
    merged_videos = pd.concat([kept_videos, new_videos_frame], ignore_index=True)[VIDEO_COLUMNS]
    merged_comments = pd.concat([kept_comments, new_comments_frame], ignore_index=True)[COMMENT_COLUMNS]
    merged_videos = merged_videos.drop_duplicates(subset=["video_id"], keep="last")
    merged_comments = merged_comments.drop_duplicates(subset=["comment_id"], keep="last")
    return merged_videos, merged_comments


COMMON_ENGLISH_WORDS = {
    "a", "about", "after", "all", "and", "are", "as", "at", "be", "but", "for", "from",
    "game", "germany", "good", "great", "have", "is", "it", "match", "not", "of", "on",
    "that", "the", "they", "this", "to", "was", "were", "what", "with", "world", "you",
}
COMMON_GERMAN_WORDS = {
    "aber", "auf", "das", "der", "die", "ein", "eine", "für", "gut", "ich", "ist",
    "mit", "nicht", "spiel", "und", "war", "wir", "zu",
}


def looks_mostly_english(text: str) -> bool:
    words = re.findall(r"[A-Za-zÄÖÜäöüß']+", text.lower())
    if not words:
        return False
    english_hits = sum(1 for word in words if word in COMMON_ENGLISH_WORDS)
    german_hits = sum(1 for word in words if word in COMMON_GERMAN_WORDS)
    ascii_ratio = sum(1 for char in text if ord(char) < 128) / max(len(text), 1)
    return english_hits >= 2 and english_hits > german_hits and ascii_ratio > 0.75


def write_translation_skeleton(comments: pd.DataFrame, path: Path) -> tuple[int, int]:
    existing_translations: dict[str, str] = {}
    if path.exists():
        existing = pd.read_csv(path, dtype=str, keep_default_na=False)
        if set(TRANSLATION_COLUMNS).issubset(existing.columns):
            existing_translations = dict(zip(existing["comment_id"], existing["text_de"]))

    third_video_comments = comments[comments["video_id"] == "B6-Z5ul2ccQ"]
    english_comments = third_video_comments[
        third_video_comments["text_original"].map(lambda value: looks_mostly_english(str(value)))
    ]
    if english_comments.empty:
        frame = pd.DataFrame(columns=TRANSLATION_COLUMNS)
    else:
        frame = english_comments[["comment_id", "video_id", "text_original"]].copy()
        frame["text_de"] = frame["comment_id"].map(existing_translations).fillna("")
    write_csv(path, frame, TRANSLATION_COLUMNS)
    translated_count = int(frame["text_de"].astype(str).str.strip().ne("").sum()) if not frame.empty else 0
    return len(frame), translated_count


def parse_timestamp(value: str) -> None:
    if not value or not str(value).strip():
        raise ValueError("empty timestamp")
    datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def validate_files(videos: pd.DataFrame, comments: pd.DataFrame, match: MatchRecord) -> list[str]:
    errors: list[str] = []
    if list(videos.columns) != VIDEO_COLUMNS:
        errors.append("Video-Spalten entsprechen nicht der Vorlage.")
    if list(comments.columns) != COMMENT_COLUMNS:
        errors.append("Kommentar-Spalten entsprechen nicht der Vorlage.")

    target_videos = videos[videos["match_id"].astype(str) == str(match.match_id)]
    if len(target_videos) != 3:
        errors.append(f"Fuer das Testspiel wurden {len(target_videos)} statt 3 Videozeilen gefunden.")
    if set(target_videos["video_id"].astype(str)) != set(VIDEO_IDS):
        errors.append("Die Video-IDs fuer das Testspiel entsprechen nicht exakt der Vorgabe.")
    ranks = sorted(pd.to_numeric(target_videos["selection_rank"], errors="coerce").dropna().astype(int).tolist())
    if ranks != [1, 2, 3]:
        errors.append(f"selection_rank ist nicht exakt [1, 2, 3]: {ranks}")
    if videos["video_id"].duplicated().any():
        errors.append("Doppelte video_id gefunden.")
    if comments["comment_id"].duplicated().any():
        errors.append("Doppelte comment_id gefunden.")
    unknown_video_ids = set(comments["video_id"].astype(str)) - set(videos["video_id"].astype(str))
    if unknown_video_ids:
        errors.append(f"Kommentare verweisen auf unbekannte video_id(s): {sorted(unknown_video_ids)}")

    for column in ["video_id", "match_id", "video_title", "published_at", "video_url", "search_query", "selection_rank"]:
        if target_videos[column].astype(str).str.strip().eq("").any():
            errors.append(f"Leeres Video-Pflichtfeld: {column}")
    for column in ["comment_id", "video_id", "text_original", "published_at", "updated_at", "author_name"]:
        if comments[column].astype(str).str.strip().eq("").any():
            errors.append(f"Leeres Kommentar-Pflichtfeld: {column}")

    for label, frame, column in [
        ("Video", target_videos, "published_at"),
        ("Kommentar", comments, "published_at"),
        ("Kommentar", comments, "updated_at"),
    ]:
        for value in frame[column].astype(str):
            try:
                parse_timestamp(value)
            except ValueError:
                errors.append(f"Ungueltiger {label}-Zeitstempel in {column}: {value!r}")
                break

    for column in ["like_count", "reply_count"]:
        numeric = pd.to_numeric(comments[column], errors="coerce")
        if numeric.isna().any() or (numeric < 0).any() or (numeric % 1 != 0).any():
            errors.append(f"{column} ist nicht ueberall eine nichtnegative ganze Zahl.")

    return errors


def validate_import(videos_path: Path, comments_path: Path, match: MatchRecord) -> tuple[int, int, int]:
    sys.path.insert(0, str(REPO_ROOT))
    from wm_fan_core.database import initialize_database
    from wm_fan_core.youtube_import import import_youtube_files

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    initialize_database(connection)
    with connection:
        connection.execute(
            "INSERT INTO teams(team_id, team_code, team_name) VALUES (?, ?, ?), (?, ?, ?)",
            (1, match.home_team_code, match.home_team_name, 2, match.away_team_code, match.away_team_name),
        )
        connection.execute(
            """INSERT INTO matches(
                match_id, competition_code, season, kickoff, stage, group_name, home_team_id, away_team_id,
                regular_home_goals, regular_away_goals, extra_time_home_goals, extra_time_away_goals,
                penalty_home_goals, penalty_away_goals, winner_team_id, decision_type, status
            ) VALUES (?, 'WC', 2026, ?, ?, NULL, 1, 2, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, ?)""",
            (match.match_id, match.kickoff, match.stage, match.status),
        )
    return import_youtube_files(connection, videos_path, comments_path, require_three_videos=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-catalog", help="Pfad zu match_catalog.csv")
    parser.add_argument("--videos-out", default="data/raw/youtube/youtube_videos.csv")
    parser.add_argument("--comments-out", default="data/raw/youtube/youtube_comments.csv")
    parser.add_argument("--translations-out", default="data/raw/youtube/youtube_comments_translated_de.csv")
    args = parser.parse_args()

    catalog_path = locate_match_catalog(args.match_catalog)
    match = read_target_match(catalog_path)
    if match.match_id != EXPECTED_MATCH_ID:
        print(
            f"Hinweis: Der Katalog enthaelt fuer Deutschland gegen Curacao match_id={match.match_id}, "
            f"nicht {EXPECTED_MATCH_ID}. Der Katalogwert wird verwendet.",
            file=sys.stderr,
        )

    api_key = read_api_key()
    videos_path = project_path(args.videos_out)
    comments_path = project_path(args.comments_out)
    translations_path = project_path(args.translations_out)

    session = requests.Session()
    video_rows = fetch_video_metadata(session, api_key, match)
    comment_rows: list[dict[str, Any]] = []
    comment_statuses: dict[str, str] = {}
    for video_id in VIDEO_IDS:
        rows, status = fetch_comments_for_video(session, api_key, video_id)
        comment_rows.extend(rows)
        comment_statuses[video_id] = status or "ok"
        print(f"{video_id}: {len(rows)} Top-Level-Kommentare ({comment_statuses[video_id]})")

    merged_videos, merged_comments = merge_rows(videos_path, comments_path, video_rows, comment_rows, match)
    validation_errors = validate_files(merged_videos, merged_comments, match)
    if validation_errors:
        for error in validation_errors:
            print(f"VALIDIERUNGSFEHLER: {error}", file=sys.stderr)
        return 2

    write_csv(videos_path, merged_videos, VIDEO_COLUMNS)
    write_csv(comments_path, merged_comments, COMMENT_COLUMNS)
    english_count, translated_count = write_translation_skeleton(merged_comments, translations_path)
    imported = validate_import(videos_path, comments_path, match)

    print(f"Match: {match.home_team_name} vs {match.away_team_name}, match_id={match.match_id}")
    for row in video_rows:
        print(f"Video {row['selection_rank']}: {row['video_id']} | {row['video_title']} | {row['channel_name']}")
    print(f"CSV geschrieben: {videos_path}")
    print(f"CSV geschrieben: {comments_path}")
    print(f"Uebersetzungs-Hilfsdatei geschrieben: {translations_path}")
    print(f"Englisch erkannte Kommentare im dritten Video: {english_count}")
    print(f"Bereits befuellte deutsche Uebersetzungen: {translated_count}")
    print(f"Temporaerer Import erfolgreich: videos={imported[0]}, comments={imported[1]}, db_changes={imported[2]}")
    if english_count and translated_count < english_count:
        print(
            "Hinweis: text_de in der Uebersetzungs-Hilfsdatei muss fuer erkannte englische Kommentare "
            "noch befuellt werden; die offiziellen Import-CSVs bleiben unveraendert."
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CollectionError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        raise SystemExit(1)
