#!/usr/bin/env python3
"""Collect raw Bluesky search results for all finished World Cup matches.

This script intentionally does not create or modify the project SQLite database.
It writes raw, reproducible collection outputs under data/raw/bluesky/.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests


REPO_ROOT = Path(__file__).resolve().parent.parent
SESSION_URL = "https://bsky.social/xrpc/com.atproto.server.createSession"
AUTHENTICATED_SEARCH_URL = "https://bsky.social/xrpc/app.bsky.feed.searchPosts"
PUBLIC_SEARCH_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"

POST_COLUMNS = [
    "post_uri",
    "post_cid",
    "match_id",
    "search_query",
    "text_original",
    "created_at",
    "indexed_at",
    "author_did",
    "author_handle",
    "like_count",
    "reply_count",
    "repost_count",
    "quote_count",
    "collected_at",
    "raw_json",
]
HIT_COLUMNS = ["post_uri", "match_id", "search_query", "collected_at"]
RUN_COLUMNS = [
    "match_id",
    "match",
    "status",
    "queries_planned",
    "requests_made",
    "api_posts",
    "unique_posts_for_match",
    "started_at",
    "finished_at",
    "error_message",
]

CURATED_ALIASES = {
    "GER": ["Germany", "Deutschland", "DFB"],
    "CUW": ["Curaçao", "Curacao"],
    "CIV": ["Ivory Coast", "Côte d'Ivoire", "Cote d'Ivoire", "Elfenbeinküste"],
    "CPV": ["Cape Verde", "Cabo Verde", "Kap Verde"],
    "COD": ["Congo DR", "DR Congo", "RD Congo"],
    "KOR": ["South Korea", "Korea Republic", "Südkorea"],
    "KSA": ["Saudi Arabia", "Saudi", "Saudi-Arabien"],
    "RSA": ["South Africa", "Bafana Bafana", "Südafrika"],
    "USA": ["United States", "USA", "USMNT"],
    "NED": ["Netherlands", "Nederland", "Holland", "Niederlande"],
    "POR": ["Portugal", "Seleção Portuguesa"],
    "ESP": ["Spain", "España", "Spanien"],
    "FRA": ["France", "Frankreich", "Les Bleus"],
    "ARG": ["Argentina", "Argentinien", "Albiceleste"],
    "BRA": ["Brazil", "Brasil", "Brasilien", "Selecao"],
    "ENG": ["England", "Three Lions"],
    "SUI": ["Switzerland", "Schweiz", "Suisse"],
    "AUT": ["Austria", "Österreich", "Oesterreich"],
    "BEL": ["Belgium", "Belgien", "Belgique"],
    "CRO": ["Croatia", "Kroatien", "Hrvatska"],
    "CZE": ["Czechia", "Czech Republic", "Tschechien"],
    "BIH": ["Bosnia-Herzegovina", "Bosnia", "Bosnien"],
    "MAR": ["Morocco", "Marokko", "Maroc", "Atlas Lions"],
    "TUR": ["Turkey", "Türkiye", "Turkiye", "Türkei"],
    "IRN": ["Iran", "Team Melli"],
    "JPN": ["Japan", "Nippon", "Samurai Blue"],
    "SWE": ["Sweden", "Schweden"],
    "UZB": ["Uzbekistan", "Usbekistan"],
}


@dataclass(frozen=True)
class MatchRecord:
    match_id: str
    kickoff: str
    stage: str
    status: str
    home_team_code: str
    home_team_name: str
    away_team_code: str
    away_team_name: str

    @property
    def label(self) -> str:
        return f"{self.home_team_name} vs {self.away_team_name}"

    @property
    def kickoff_dt(self) -> datetime:
        return datetime.fromisoformat(self.kickoff.replace("Z", "+00:00"))


def project_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else REPO_ROOT / path


def env_value(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return ""
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, raw_value = line.partition("=")
        if separator and key.strip() == name:
            return raw_value.strip().strip('"').strip("'")
    return ""


def create_bluesky_session() -> str:
    handle = env_value("BLUESKY_HANDLE")
    password = env_value("BLUESKY_APP_PASSWORD")
    if not handle or not password:
        raise RuntimeError("BLUESKY_HANDLE oder BLUESKY_APP_PASSWORD fehlt.")
    response = requests.post(
        SESSION_URL,
        json={"identifier": handle, "password": password},
        timeout=30,
    )
    if response.status_code in {400, 401}:
        raise RuntimeError("Bluesky-Anmeldung fehlgeschlagen. Handle und App-Passwort prüfen.")
    response.raise_for_status()
    token = response.json().get("accessJwt")
    if not token:
        raise RuntimeError("Bluesky-Anmeldung lieferte kein Zugriffstoken.")
    return token


def search_posts(
    session: requests.Session,
    query: str,
    *,
    since: str,
    until: str,
    access_token: str | None,
    cursor: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "q": query,
        "limit": min(limit, 100),
        "sort": "latest",
        "since": since,
        "until": until,
    }
    if cursor:
        params["cursor"] = cursor
    url = AUTHENTICATED_SEARCH_URL if access_token else PUBLIC_SEARCH_URL
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else None
    for attempt in range(4):
        response = session.get(url, params=params, headers=headers, timeout=30)
        if response.status_code not in {429, 500, 502, 503, 504}:
            response.raise_for_status()
            return response.json()
        retry_after = response.headers.get("Retry-After", "")
        wait = float(retry_after) if retry_after.isdigit() else 2 ** attempt
        time.sleep(wait)
    response.raise_for_status()
    return {}


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.casefold()
    value = re.sub(r"\s+", " ", value).strip()
    return value


def unique_preserve_order(values: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = re.sub(r"\s+", " ", value.strip())
        key = normalize(cleaned)
        if not cleaned or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def aliases(team_code: str, team_name: str) -> list[str]:
    values = [team_name, team_code]
    values.extend(CURATED_ALIASES.get(team_code, []))
    ascii_name = unicodedata.normalize("NFKD", team_name).encode("ascii", "ignore").decode()
    if ascii_name and ascii_name != team_name:
        values.append(ascii_name)
    return unique_preserve_order(values, 8)


def match_queries(match: MatchRecord, max_queries: int = 8) -> list[str]:
    home_aliases = aliases(match.home_team_code, match.home_team_name)
    away_aliases = aliases(match.away_team_code, match.away_team_name)
    candidates = [
        f"{match.home_team_name} {match.away_team_name}",
        f"{match.home_team_code} {match.away_team_code}",
        f"{match.home_team_name} vs {match.away_team_name}",
        f"{match.home_team_name} {match.away_team_name} World Cup",
    ]
    candidates.extend(f"{home_alias} {match.away_team_name}" for home_alias in home_aliases[2:])
    candidates.extend(f"{match.home_team_name} {away_alias}" for away_alias in away_aliases[2:])
    return unique_preserve_order(candidates, max_queries)


def read_finished_matches(catalog_path: Path) -> list[MatchRecord]:
    with catalog_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = csv.DictReader(handle)
        matches = [
            MatchRecord(
                match_id=row["match_id"],
                kickoff=row["kickoff"],
                stage=row["stage"],
                status=row["status"],
                home_team_code=row["home_team_code"],
                home_team_name=row["home_team_name"],
                away_team_code=row["away_team_code"],
                away_team_name=row["away_team_name"],
            )
            for row in rows
            if row.get("status") == "FINISHED"
        ]
    return sorted(matches, key=lambda item: (item.kickoff, item.match_id))


def read_frame_or_empty(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{path} missing columns: {missing}")
    return frame[columns]


def write_frame(path: Path, frame: pd.DataFrame, columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, columns=columns, index=False, encoding="utf-8", lineterminator="\n")


def append_jsonl(path: Path, posts: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for post in posts:
            handle.write(json.dumps(post, ensure_ascii=False) + "\n")


def payload_to_rows(match: MatchRecord, query: str, payload: dict[str, Any], collected_at: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    post_rows: list[dict[str, Any]] = []
    hit_rows: list[dict[str, Any]] = []
    for post in payload.get("posts", []):
        record = post.get("record") or {}
        author = post.get("author") or {}
        post_uri = post.get("uri") or ""
        text = record.get("text") or ""
        if not post_uri or not text:
            continue
        post_rows.append({
            "post_uri": post_uri,
            "post_cid": post.get("cid") or "",
            "match_id": match.match_id,
            "search_query": query,
            "text_original": text,
            "created_at": record.get("createdAt") or "",
            "indexed_at": post.get("indexedAt") or "",
            "author_did": author.get("did") or "",
            "author_handle": author.get("handle") or "",
            "like_count": str(max(0, int(post.get("likeCount") or 0))),
            "reply_count": str(max(0, int(post.get("replyCount") or 0))),
            "repost_count": str(max(0, int(post.get("repostCount") or 0))),
            "quote_count": str(max(0, int(post.get("quoteCount") or 0))),
            "collected_at": collected_at,
            "raw_json": json.dumps(post, ensure_ascii=False),
        })
        hit_rows.append({
            "post_uri": post_uri,
            "match_id": match.match_id,
            "search_query": query,
            "collected_at": collected_at,
        })
    return post_rows, hit_rows


def completed_match_ids(runs: pd.DataFrame) -> set[str]:
    if runs.empty:
        return set()
    return set(runs.loc[runs["status"] == "completed", "match_id"].astype(str))


def collect_match(
    session: requests.Session,
    match: MatchRecord,
    *,
    access_token: str | None,
    max_pages_per_query: int,
    hours_before: int,
    hours_after: int,
    pause_seconds: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    started_at = datetime.now(timezone.utc).isoformat()
    since = (match.kickoff_dt - timedelta(hours=hours_before)).isoformat().replace("+00:00", "Z")
    until = (match.kickoff_dt + timedelta(hours=hours_after)).isoformat().replace("+00:00", "Z")
    post_rows: list[dict[str, Any]] = []
    hit_rows: list[dict[str, Any]] = []
    raw_payloads: list[dict[str, Any]] = []
    requests_made = 0
    api_posts = 0
    status = "completed"
    error_message = ""
    queries = match_queries(match)

    try:
        for query in queries:
            cursor = None
            previous_cursor = None
            for _ in range(max_pages_per_query):
                payload = search_posts(
                    session,
                    query,
                    since=since,
                    until=until,
                    access_token=access_token,
                    cursor=cursor,
                )
                requests_made += 1
                api_posts += len(payload.get("posts", []))
                collected_at = datetime.now(timezone.utc).isoformat()
                rows, hits = payload_to_rows(match, query, payload, collected_at)
                post_rows.extend(rows)
                hit_rows.extend(hits)
                raw_payloads.append({
                    "match_id": match.match_id,
                    "match": match.label,
                    "query": query,
                    "since": since,
                    "until": until,
                    "collected_at": collected_at,
                    "payload": payload,
                })
                cursor = payload.get("cursor")
                if not cursor or cursor == previous_cursor or not payload.get("posts"):
                    break
                previous_cursor = cursor
                time.sleep(pause_seconds)
    except Exception as exc:
        status = "failed"
        error_message = str(exc)[:1000]

    unique_posts_for_match = len({row["post_uri"] for row in post_rows})
    run_row = {
        "match_id": match.match_id,
        "match": match.label,
        "status": status,
        "queries_planned": str(len(queries)),
        "requests_made": str(requests_made),
        "api_posts": str(api_posts),
        "unique_posts_for_match": str(unique_posts_for_match),
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "error_message": error_message,
    }
    return post_rows, hit_rows, run_row, raw_payloads


def merge_outputs(
    posts_path: Path,
    hits_path: Path,
    runs_path: Path,
    new_posts: list[dict[str, Any]],
    new_hits: list[dict[str, Any]],
    run_row: dict[str, Any],
) -> None:
    posts = read_frame_or_empty(posts_path, POST_COLUMNS)
    hits = read_frame_or_empty(hits_path, HIT_COLUMNS)
    runs = read_frame_or_empty(runs_path, RUN_COLUMNS)
    if new_posts:
        posts = pd.concat([posts, pd.DataFrame(new_posts, columns=POST_COLUMNS)], ignore_index=True)
        posts = posts.drop_duplicates(subset=["post_uri"], keep="last")
    if new_hits:
        hits = pd.concat([hits, pd.DataFrame(new_hits, columns=HIT_COLUMNS)], ignore_index=True)
        hits = hits.drop_duplicates(subset=["post_uri", "match_id", "search_query"], keep="last")
    runs = runs[runs["match_id"].astype(str) != str(run_row["match_id"])]
    runs = pd.concat([runs, pd.DataFrame([run_row], columns=RUN_COLUMNS)], ignore_index=True)
    write_frame(posts_path, posts, POST_COLUMNS)
    write_frame(hits_path, hits, HIT_COLUMNS)
    write_frame(runs_path, runs, RUN_COLUMNS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-catalog", default="data/exports/match_catalog.csv")
    parser.add_argument("--output-dir", default="data/raw/bluesky")
    parser.add_argument(
        "--match-id",
        action="append",
        help="Nur bestimmte Match-IDs sammeln; mehrfach nutzbar.",
    )
    parser.add_argument("--max-pages-per-query", type=int, default=10)
    parser.add_argument("--max-matches", type=int)
    parser.add_argument("--hours-before", type=int, default=24)
    parser.add_argument("--hours-after", type=int, default=24)
    parser.add_argument("--pause-seconds", type=float, default=0.5)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--public", action="store_true", help="Use the public unauthenticated endpoint.")
    args = parser.parse_args()

    catalog_path = project_path(args.match_catalog)
    output_dir = project_path(args.output_dir)
    posts_path = output_dir / "bluesky_posts_raw.csv"
    hits_path = output_dir / "bluesky_search_hits.csv"
    runs_path = output_dir / "bluesky_collection_runs.csv"
    jsonl_path = output_dir / "bluesky_payloads.jsonl"

    matches = read_finished_matches(catalog_path)
    if args.match_id:
        selected_ids = {str(match_id) for match_id in args.match_id}
        matches = [match for match in matches if match.match_id in selected_ids]
    if args.max_matches is not None:
        matches = matches[:args.max_matches]
    runs = read_frame_or_empty(runs_path, RUN_COLUMNS)
    completed = completed_match_ids(runs)

    session = requests.Session()
    access_token = None if args.public else create_bluesky_session()

    for position, match in enumerate(matches, start=1):
        if not args.force and match.match_id in completed:
            print(f"[{position}/{len(matches)}] {match.match_id} {match.label}: skipped")
            continue
        print(f"[{position}/{len(matches)}] {match.match_id} {match.label}: collecting")
        post_rows, hit_rows, run_row, raw_payloads = collect_match(
            session,
            match,
            access_token=access_token,
            max_pages_per_query=args.max_pages_per_query,
            hours_before=args.hours_before,
            hours_after=args.hours_after,
            pause_seconds=args.pause_seconds,
        )
        merge_outputs(posts_path, hits_path, runs_path, post_rows, hit_rows, run_row)
        append_jsonl(jsonl_path, raw_payloads)
        print(
            f"  {run_row['status']}: requests={run_row['requests_made']}, "
            f"api_posts={run_row['api_posts']}, unique={run_row['unique_posts_for_match']}"
        )
        if run_row["status"] == "failed":
            return 1
        time.sleep(args.pause_seconds)
    print(f"Done. Outputs: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
