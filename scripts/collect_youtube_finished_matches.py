#!/usr/bin/env python3
"""Collect YouTube videos and top-level comments for all finished World Cup matches."""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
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

SOURCE_CHANNELS = {
    "FIFA": "UCpcTrCXblq78GZrTUTLWeBw",
    "MAGENTA SPORT": "UChr7ZXDFiPOEl543HM4Aj8g",
    "Sportschau Fußball": "UCqrBvmQ2--9BO4hTOedYyoQ",
    "sportstudio fußball": "UClCIWcZNvq15p0Y-E4ToGOw",
}
CHANNEL_PRIORITY = {
    "FIFA": 0,
    "MAGENTA SPORT": 1,
    "Sportschau Fußball": 2,
    "sportstudio fußball": 3,
}

GERMAN_TEAM_ALIASES = {
    "ALG": ["Algerien"],
    "ARG": ["Argentinien"],
    "AUS": ["Australien"],
    "AUT": ["Oesterreich", "Österreich"],
    "BEL": ["Belgien"],
    "BIH": ["Bosnien", "Bosnien-Herzegowina", "Bosnia"],
    "BRA": ["Brasilien"],
    "CAN": ["Kanada"],
    "CIV": ["Elfenbeinkueste", "Elfenbeinküste", "Cote d'Ivoire", "Côte d'Ivoire"],
    "COD": ["DR Kongo", "Kongo DR", "Democratic Republic of Congo"],
    "COL": ["Kolumbien"],
    "CPV": ["Kap Verde", "Cabo Verde", "Cape Verde"],
    "CRO": ["Kroatien"],
    "CUW": ["Curacao", "Curaçao"],
    "CZE": ["Tschechien"],
    "ECU": ["Ecuador"],
    "EGY": ["Aegypten", "Ägypten"],
    "ENG": ["England"],
    "FRA": ["Frankreich"],
    "GER": ["Deutschland"],
    "GHA": ["Ghana"],
    "HAI": ["Haiti"],
    "IRN": ["Iran"],
    "IRQ": ["Irak"],
    "JOR": ["Jordanien"],
    "JPN": ["Japan"],
    "KOR": ["Suedkorea", "Südkorea", "South Korea", "Korea Republic"],
    "KSA": ["Saudi-Arabien", "Saudi Arabia"],
    "MAR": ["Marokko"],
    "MEX": ["Mexiko"],
    "NED": ["Niederlande", "Holland", "Netherlands"],
    "NOR": ["Norwegen"],
    "NZL": ["Neuseeland", "New Zealand"],
    "PAN": ["Panama"],
    "PAR": ["Paraguay"],
    "POR": ["Portugal"],
    "QAT": ["Katar", "Qatar"],
    "RSA": ["Suedafrika", "Südafrika", "South Africa"],
    "SCO": ["Schottland"],
    "SEN": ["Senegal"],
    "ESP": ["Spanien"],
    "SUI": ["Schweiz", "Switzerland"],
    "SWE": ["Schweden", "Sweden"],
    "TUN": ["Tunesien"],
    "TUR": ["Turkey", "Tuerkei", "Türkei", "Türkiye", "Turkiye"],
    "URU": ["Uruguay"],
    "UZB": ["Usbekistan", "Uzbekistan"],
    "USA": ["United States", "Vereinigte Staaten", "USMNT"],
}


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

    @property
    def kickoff_dt(self) -> datetime:
        return parse_timestamp(self.kickoff)


@dataclass(frozen=True)
class VideoCandidate:
    video_id: str
    title: str
    channel_name: str
    channel_id: str
    published_at: str
    description: str

    @property
    def published_dt(self) -> datetime:
        return parse_timestamp(self.published_at)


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
    raise CollectionError("YOUTUBE_API_KEY oder GOOGLE_API_KEY fehlt.")


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    value = value.replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def alias_variants(team_code: str, team_name: str) -> list[str]:
    aliases = {team_code, team_name}
    aliases.update(GERMAN_TEAM_ALIASES.get(team_code, []))
    normalized = {normalize_text(alias) for alias in aliases if alias}
    return sorted(alias for alias in normalized if alias)


def contains_alias(text: str, aliases: list[str]) -> bool:
    padded = f" {text} "
    return any(f" {alias} " in padded for alias in aliases)


def youtube_get(session: requests.Session, endpoint: str, api_key: str, params: dict[str, Any]) -> dict[str, Any]:
    request_params = dict(params)
    request_params["key"] = api_key
    url = f"{YOUTUBE_API}/{endpoint}"
    for attempt in range(1, 5):
        response = session.get(url, params=request_params, timeout=30)
        if response.status_code in {429, 500, 502, 503, 504} and attempt < 4:
            time.sleep(2 * attempt)
            continue
        if response.status_code == 403:
            message = response.text
            if "commentsDisabled" in message:
                raise CollectionError("commentsDisabled")
            if "quotaExceeded" in message:
                raise CollectionError("quotaExceeded")
            raise CollectionError(f"YouTube API Zugriff verweigert ({response.status_code}).")
        response.raise_for_status()
        return response.json()
    response.raise_for_status()
    return response.json()


def read_match_catalog(path: Path) -> list[MatchRecord]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        matches = [
            MatchRecord(
                match_id=int(row["match_id"]),
                kickoff=row.get("kickoff", ""),
                stage=row.get("stage", ""),
                status=row.get("status", ""),
                home_team_code=row.get("home_team_code", ""),
                home_team_name=row.get("home_team_name", ""),
                away_team_code=row.get("away_team_code", ""),
                away_team_name=row.get("away_team_name", ""),
            )
            for row in reader
            if row.get("status") == "FINISHED"
        ]
    return matches


def uploads_playlist_ids(session: requests.Session, api_key: str) -> dict[str, str]:
    response = youtube_get(
        session,
        "channels",
        api_key,
        {
            "part": "contentDetails,snippet",
            "id": ",".join(SOURCE_CHANNELS.values()),
            "maxResults": 50,
        },
    )
    by_id = {item["id"]: item for item in response.get("items", [])}
    result: dict[str, str] = {}
    for name, channel_id in SOURCE_CHANNELS.items():
        item = by_id.get(channel_id)
        if not item:
            raise CollectionError(f"Kanal nicht gefunden: {name} ({channel_id})")
        result[name] = item["contentDetails"]["relatedPlaylists"]["uploads"]
    return result


def fetch_channel_uploads(
    session: requests.Session,
    api_key: str,
    playlist_id: str,
    channel_name: str,
    earliest: datetime,
    latest: datetime,
) -> list[VideoCandidate]:
    videos: list[VideoCandidate] = []
    page_token: str | None = None
    older_pages = 0
    while True:
        params = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50,
        }
        if page_token:
            params["pageToken"] = page_token
        payload = youtube_get(session, "playlistItems", api_key, params)
        items = payload.get("items", [])
        if not items:
            break
        page_has_recent = False
        for item in items:
            snippet = item.get("snippet") or {}
            resource = snippet.get("resourceId") or {}
            video_id = resource.get("videoId")
            published_at = snippet.get("publishedAt") or ""
            if not video_id or not published_at:
                continue
            published_dt = parse_timestamp(published_at)
            if earliest <= published_dt <= latest:
                page_has_recent = True
                videos.append(
                    VideoCandidate(
                        video_id=video_id,
                        title=html.unescape(snippet.get("title") or "").strip(),
                        channel_name=channel_name,
                        channel_id=snippet.get("channelId") or "",
                        published_at=published_at,
                        description=html.unescape(snippet.get("description") or "").strip(),
                    )
                )
            elif published_dt >= earliest:
                page_has_recent = True
        if not page_has_recent:
            older_pages += 1
        if older_pages >= 2:
            break
        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    return videos


def candidate_score(match: MatchRecord, video: VideoCandidate) -> int:
    title = normalize_text(video.title)
    description = normalize_text(video.description[:500])
    haystack = f"{title} {description}"
    home_aliases = alias_variants(match.home_team_code, match.home_team_name)
    away_aliases = alias_variants(match.away_team_code, match.away_team_name)
    if not contains_alias(haystack, home_aliases) or not contains_alias(haystack, away_aliases):
        return 0

    score = 100
    title_has_home = contains_alias(title, home_aliases)
    title_has_away = contains_alias(title, away_aliases)
    if title_has_home and title_has_away:
        score += 80
    if "highlights" in title or "highlight" in title:
        score += 120
    if "livekommentar" in title:
        score += 70
    if "wm 2026" in title or "world cup 2026" in title:
        score += 10
    if "watch live" in title:
        score -= 140
    if re.search(r"\bgoal\b", title) and "highlight" not in title:
        score -= 80
    if any(word in title for word in ("shorts", "short", "interview", "pressekonferenz", "training")):
        score -= 80
    delta_hours = (video.published_dt - match.kickoff_dt).total_seconds() / 3600
    if -2 <= delta_hours <= 48:
        score += 35
    elif -12 <= delta_hours <= 96:
        score += 15
    else:
        score -= 40
    score -= CHANNEL_PRIORITY.get(video.channel_name, 9)
    return score


def select_videos_for_match(match: MatchRecord, candidates: list[VideoCandidate]) -> list[VideoCandidate]:
    scored = [
        (candidate_score(match, candidate), candidate)
        for candidate in candidates
    ]
    scored = [(score, candidate) for score, candidate in scored if score > 0]
    scored.sort(key=lambda item: (-item[0], CHANNEL_PRIORITY.get(item[1].channel_name, 9), item[1].published_at))

    selected: list[VideoCandidate] = []
    used_channels: set[str] = set()
    used_video_ids: set[str] = set()
    for _score, candidate in scored:
        if candidate.video_id in used_video_ids or candidate.channel_name in used_channels:
            continue
        selected.append(candidate)
        used_channels.add(candidate.channel_name)
        used_video_ids.add(candidate.video_id)
        if len(selected) == 3:
            return selected
    for _score, candidate in scored:
        if candidate.video_id in used_video_ids:
            continue
        selected.append(candidate)
        used_video_ids.add(candidate.video_id)
        if len(selected) == 3:
            return selected
    return selected


def read_csv_or_empty(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [column for column in columns if column not in frame.columns]
    extra = [column for column in frame.columns if column not in columns]
    if missing or extra:
        raise CollectionError(f"Ungueltige Spalten in {path}: missing={missing}, extra={extra}")
    return frame[columns]


def write_csv(path: Path, frame: pd.DataFrame, columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, columns=columns, index=False, encoding="utf-8", lineterminator="\n")


def build_video_rows(selections: dict[int, list[VideoCandidate]], matches: list[MatchRecord]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    match_by_id = {match.match_id: match for match in matches}
    for match_id in sorted(selections, key=lambda value: match_by_id[value].kickoff):
        match = match_by_id[match_id]
        for rank, video in enumerate(selections[match_id], start=1):
            rows.append({
                "video_id": video.video_id,
                "match_id": str(match.match_id),
                "video_title": video.title,
                "channel_name": video.channel_name,
                "published_at": video.published_at,
                "video_url": f"https://www.youtube.com/watch?v={video.video_id}",
                "search_query": f"{match.home_team_name} {match.away_team_name} World Cup 2026 - allowed channel uploads",
                "selection_rank": str(rank),
            })
    return pd.DataFrame(rows, columns=VIDEO_COLUMNS)


def merge_videos(videos_path: Path, new_videos: pd.DataFrame, match_ids: set[int]) -> pd.DataFrame:
    existing = read_csv_or_empty(videos_path, VIDEO_COLUMNS)
    kept = existing[~existing["match_id"].astype(str).isin({str(match_id) for match_id in match_ids})]
    merged = pd.concat([kept, new_videos.astype(str)], ignore_index=True)[VIDEO_COLUMNS]
    return merged.drop_duplicates(subset=["video_id"], keep="last")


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
            top_comment = snippet.get("topLevelComment") or {}
            top = top_comment.get("snippet") or {}
            comment_id = top_comment.get("id") or item.get("id")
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
                "like_count": str(int(top.get("likeCount") or 0)),
                "reply_count": str(int(snippet.get("totalReplyCount") or 0)),
            })
        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    return rows, None


def merge_comments(comments_path: Path, new_comments: pd.DataFrame, selected_video_ids: set[str]) -> pd.DataFrame:
    existing = read_csv_or_empty(comments_path, COMMENT_COLUMNS)
    kept = existing[~existing["video_id"].isin(selected_video_ids)]
    merged = pd.concat([kept, new_comments.astype(str)], ignore_index=True)[COMMENT_COLUMNS]
    return merged.drop_duplicates(subset=["comment_id"], keep="last")


def validate_files(videos: pd.DataFrame, comments: pd.DataFrame, matches: list[MatchRecord]) -> list[str]:
    errors: list[str] = []
    if list(videos.columns) != VIDEO_COLUMNS:
        errors.append("Video-Spalten entsprechen nicht der Vorlage.")
    if list(comments.columns) != COMMENT_COLUMNS:
        errors.append("Kommentar-Spalten entsprechen nicht der Vorlage.")
    if videos["video_id"].duplicated().any():
        errors.append("Doppelte video_id gefunden.")
    if comments["comment_id"].duplicated().any():
        errors.append("Doppelte comment_id gefunden.")
    selected_match_ids = {str(match.match_id) for match in matches}
    target_videos = videos[videos["match_id"].isin(selected_match_ids)]
    for match in matches:
        group = target_videos[target_videos["match_id"] == str(match.match_id)]
        ranks = set(pd.to_numeric(group["selection_rank"], errors="coerce").dropna().astype(int).tolist())
        if len(group) != 3 or ranks != {1, 2, 3}:
            errors.append(f"Match {match.match_id}: erwartet 3 Videos mit Ranks 1,2,3; gefunden {len(group)} / {sorted(ranks)}.")
    unknown_video_ids = set(comments["video_id"].astype(str)) - set(videos["video_id"].astype(str))
    if unknown_video_ids:
        errors.append(f"Kommentare verweisen auf unbekannte video_id(s): {sorted(unknown_video_ids)[:10]}")
    for column in ["video_id", "match_id", "video_title", "published_at", "video_url", "search_query", "selection_rank"]:
        if target_videos[column].astype(str).str.strip().eq("").any():
            errors.append(f"Leeres Video-Pflichtfeld: {column}")
    for column in ["comment_id", "video_id", "text_original", "published_at", "updated_at"]:
        if comments[column].astype(str).str.strip().eq("").any():
            errors.append(f"Leeres Kommentar-Pflichtfeld: {column}")
    for frame, column in ((target_videos, "published_at"), (comments, "published_at"), (comments, "updated_at")):
        parsed = pd.to_datetime(frame[column], utc=True, errors="coerce")
        if parsed.isna().any():
            errors.append(f"Ungueltige Zeitstempel in {column}.")
    for column in ["like_count", "reply_count"]:
        numeric = pd.to_numeric(comments[column], errors="coerce")
        if numeric.isna().any() or (numeric < 0).any() or (numeric % 1 != 0).any():
            errors.append(f"{column} ist nicht ueberall eine nichtnegative ganze Zahl.")
    return errors


def validate_import(videos_path: Path, comments_path: Path, matches: list[MatchRecord]) -> tuple[int, int, int]:
    sys.path.insert(0, str(REPO_ROOT))
    from wm_fan_core.database import initialize_database
    from wm_fan_core.youtube_import import import_youtube_files

    match_ids = {str(match.match_id) for match in matches}
    videos = read_csv_or_empty(videos_path, VIDEO_COLUMNS)
    target_videos = videos[videos["match_id"].isin(match_ids)]
    target_video_ids = set(target_videos["video_id"].astype(str))
    comments = read_csv_or_empty(comments_path, COMMENT_COLUMNS)
    target_comments = comments[comments["video_id"].isin(target_video_ids)]
    temp_dir = REPO_ROOT / "data/raw/youtube/.validation"
    temp_videos_path = temp_dir / "youtube_videos.csv"
    temp_comments_path = temp_dir / "youtube_comments.csv"
    write_csv(temp_videos_path, target_videos, VIDEO_COLUMNS)
    write_csv(temp_comments_path, target_comments, COMMENT_COLUMNS)

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    initialize_database(connection)
    team_ids: dict[str, int] = {}
    next_team_id = 1
    with connection:
        for match in matches:
            for code, name in ((match.home_team_code, match.home_team_name), (match.away_team_code, match.away_team_name)):
                if code not in team_ids:
                    team_ids[code] = next_team_id
                    next_team_id += 1
                    connection.execute(
                        "INSERT INTO teams(team_id, team_code, team_name) VALUES (?, ?, ?)",
                        (team_ids[code], code, name),
                    )
            connection.execute(
                """INSERT INTO matches(
                    match_id, competition_code, season, kickoff, stage, group_name, home_team_id, away_team_id,
                    regular_home_goals, regular_away_goals, extra_time_home_goals, extra_time_away_goals,
                    penalty_home_goals, penalty_away_goals, winner_team_id, decision_type, status
                ) VALUES (?, 'WC', 2026, ?, ?, NULL, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, ?)""",
                (match.match_id, match.kickoff, match.stage, team_ids[match.home_team_code], team_ids[match.away_team_code], match.status),
            )
    return import_youtube_files(connection, temp_videos_path, temp_comments_path, require_three_videos=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-catalog", default="data/exports/match_catalog.csv")
    parser.add_argument("--videos-out", default="data/raw/youtube/youtube_videos.csv")
    parser.add_argument("--comments-out", default="data/raw/youtube/youtube_comments.csv")
    parser.add_argument("--candidate-report", default="data/raw/youtube/youtube_video_candidates_report.csv")
    parser.add_argument(
        "--match-id",
        action="append",
        type=int,
        help="Nur bestimmte Match-IDs sammeln; mehrfach nutzbar.",
    )
    parser.add_argument("--discover-only", action="store_true")
    parser.add_argument("--skip-comments", action="store_true")
    args = parser.parse_args()

    api_key = read_api_key()
    session = requests.Session()
    match_catalog = project_path(args.match_catalog)
    videos_path = project_path(args.videos_out)
    comments_path = project_path(args.comments_out)
    report_path = project_path(args.candidate_report)

    matches = read_match_catalog(match_catalog)
    if args.match_id:
        selected_ids = set(args.match_id)
        matches = [match for match in matches if match.match_id in selected_ids]
    if not matches:
        raise CollectionError("Keine FINISHED-Spiele im Match-Katalog gefunden.")
    earliest = min(match.kickoff_dt for match in matches) - timedelta(days=2)
    latest = max(match.kickoff_dt for match in matches) + timedelta(days=4)

    upload_playlists = uploads_playlist_ids(session, api_key)
    all_candidates: list[VideoCandidate] = []
    for channel_name, playlist_id in upload_playlists.items():
        videos = fetch_channel_uploads(session, api_key, playlist_id, channel_name, earliest, latest)
        all_candidates.extend(videos)
        print(f"{channel_name}: {len(videos)} Uploads im Turnierfenster")

    selections: dict[int, list[VideoCandidate]] = {}
    report_rows: list[dict[str, Any]] = []
    for match in matches:
        selected = select_videos_for_match(match, all_candidates)
        selections[match.match_id] = selected
        report_rows.append({
            "match_id": match.match_id,
            "match": f"{match.home_team_name} vs {match.away_team_name}",
            "selected_count": len(selected),
            "video_ids": " | ".join(video.video_id for video in selected),
            "channels": " | ".join(video.channel_name for video in selected),
            "titles": " | ".join(video.title for video in selected),
        })

    report = pd.DataFrame(report_rows)
    write_csv(report_path, report, ["match_id", "match", "selected_count", "video_ids", "channels", "titles"])
    incomplete = report[report["selected_count"] != 3]
    if not incomplete.empty:
        print(f"Nicht alle Matches haben 3 Videos. Report: {report_path}", file=sys.stderr)
        print(incomplete.to_string(index=False), file=sys.stderr)
        return 2
    if args.discover_only:
        print(f"Discovery erfolgreich fuer {len(matches)} Matches. Report: {report_path}")
        return 0

    new_videos = build_video_rows(selections, matches)
    merged_videos = merge_videos(videos_path, new_videos, {match.match_id for match in matches})
    write_csv(videos_path, merged_videos, VIDEO_COLUMNS)

    selected_video_ids = set(new_videos["video_id"].astype(str))
    new_comment_rows: list[dict[str, Any]] = []
    if not args.skip_comments:
        for index, row in enumerate(new_videos.itertuples(index=False), start=1):
            rows, status = fetch_comments_for_video(session, api_key, row.video_id)
            new_comment_rows.extend(rows)
            print(f"[{index}/{len(new_videos)}] {row.video_id}: {len(rows)} Kommentare ({status or 'ok'})")
            partial_comments = merge_comments(comments_path, pd.DataFrame(new_comment_rows, columns=COMMENT_COLUMNS), selected_video_ids)
            write_csv(comments_path, partial_comments, COMMENT_COLUMNS)
            if status == "quotaExceeded":
                print("YouTube-Quota erreicht; Teilergebnisse wurden gespeichert.", file=sys.stderr)
                return 4

    if args.skip_comments:
        merged_comments = read_csv_or_empty(comments_path, COMMENT_COLUMNS)
    else:
        merged_comments = merge_comments(comments_path, pd.DataFrame(new_comment_rows, columns=COMMENT_COLUMNS), selected_video_ids)
        write_csv(comments_path, merged_comments, COMMENT_COLUMNS)

    errors = validate_files(merged_videos, merged_comments, matches)
    if errors:
        for error in errors:
            print(f"VALIDIERUNGSFEHLER: {error}", file=sys.stderr)
        return 3
    imported = validate_import(videos_path, comments_path, matches)
    print(f"Fertig: matches={len(matches)}, videos={len(new_videos)}, comments_total={len(merged_comments)}")
    print(f"Temporaerer Import erfolgreich: videos={imported[0]}, comments={imported[1]}, db_changes={imported[2]}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CollectionError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        raise SystemExit(1)
