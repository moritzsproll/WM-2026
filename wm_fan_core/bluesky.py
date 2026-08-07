"""Historische Bluesky-Suche, Staging und Übernahme in reactions."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .aliases import match_queries

SEARCH_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
SESSION_URL = "https://bsky.social/xrpc/com.atproto.server.createSession"
AUTHENTICATED_SEARCH_URL = "https://bsky.social/xrpc/app.bsky.feed.searchPosts"


def _env_value(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    project_root = Path(__file__).resolve().parent.parent
    env_path = project_root / ".env"
    if not env_path.exists():
        return ""
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, raw_value = line.partition("=")
        if separator and key.strip() == name:
            return raw_value.strip().strip('"').strip("'")
    return ""


def create_bluesky_session(
    handle: str | None = None,
    app_password: str | None = None,
) -> str:
    """Meldet sich mit App-Passwort an und liefert das kurzlebige Zugriffstoken."""
    identifier = handle or _env_value("BLUESKY_HANDLE")
    password = app_password or _env_value("BLUESKY_APP_PASSWORD")
    if not identifier or not password:
        raise RuntimeError(
            "BLUESKY_HANDLE oder BLUESKY_APP_PASSWORD fehlt. Siehe README.md."
        )
    response = requests.post(
        SESSION_URL,
        json={"identifier": identifier, "password": password},
        timeout=30,
    )
    if response.status_code in (400, 401):
        raise RuntimeError("Bluesky-Anmeldung fehlgeschlagen. Handle und App-Passwort prüfen.")
    response.raise_for_status()
    token = response.json().get("accessJwt")
    if not token:
        raise RuntimeError("Bluesky-Anmeldung lieferte kein Zugriffstoken.")
    return token


def search_posts(
    query: str,
    limit: int = 100,
    cursor: str | None = None,
    since: str | None = None,
    until: str | None = None,
    access_token: str | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    params: dict[str, Any] = {"q": query, "limit": min(limit, 100), "sort": "latest"}
    if cursor:
        params["cursor"] = cursor
    if since:
        params["since"] = since
    if until:
        params["until"] = until
    url = AUTHENTICATED_SEARCH_URL if access_token else SEARCH_URL
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else None
    for attempt in range(max_attempts):
        response = requests.get(url, params=params, headers=headers, timeout=30)
        if response.status_code not in (429, 500, 502, 503, 504):
            response.raise_for_status()
            return response.json()
        if attempt < max_attempts - 1:
            retry_after = response.headers.get("Retry-After")
            wait = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt
            time.sleep(wait)
    response.raise_for_status()
    return {}


def collect_match_posts(
    connection: sqlite3.Connection,
    match_id: int,
    query: str,
    max_pages: int = 10,
    hours_before: int = 24,
    hours_after: int = 24,
    pause_seconds: float = 0.5,
    authenticated: bool = False,
    access_token: str | None = None,
) -> dict[str, int | str]:
    """Sucht paginiert im Matchfenster und speichert Treffer in der Raw-Tabelle."""
    match = connection.execute(
        "SELECT kickoff FROM matches WHERE match_id=?", (match_id,)
    ).fetchone()
    if match is None:
        raise ValueError(f"Unbekannte match_id: {match_id}")
    kickoff = _parse_timestamp(match["kickoff"])
    if kickoff is None:
        raise ValueError(f"Match {match_id} besitzt keinen gültigen Anpfiff.")

    since = (kickoff - timedelta(hours=hours_before)).isoformat().replace("+00:00", "Z")
    until = (kickoff + timedelta(hours=hours_after)).isoformat().replace("+00:00", "Z")
    cursor = None
    previous_cursor = None
    last_payload_had_cursor = False
    pages = 0
    api_posts = 0
    stopped_http_status: int | None = None
    effective_token = access_token or (create_bluesky_session() if authenticated else None)

    for _ in range(max_pages):
        try:
            payload = search_posts(
                query,
                limit=100,
                cursor=cursor,
                since=since,
                until=until,
                access_token=effective_token,
            )
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            # Manche öffentlichen Bluesky-Endpunkte erlauben die erste Suche,
            # blockieren aber Folgeseiten. Bereits gespeicherte Seiten bleiben
            # verwendbar; nur ein Fehler auf Seite 1 wird weitergereicht.
            if pages == 0 or status == 401:
                raise
            stopped_http_status = status
            break
        pages += 1
        api_posts += len(payload.get("posts", []))
        store_search_result(connection, match_id, query, payload)
        cursor = payload.get("cursor")
        last_payload_had_cursor = bool(cursor)
        if not cursor or cursor == previous_cursor or not payload.get("posts"):
            break
        previous_cursor = cursor
        time.sleep(pause_seconds)

    raw_posts = connection.execute(
        "SELECT COUNT(DISTINCT post_uri) FROM bluesky_search_hits WHERE match_id=?",
        (match_id,),
    ).fetchone()[0]
    return {
        "pages": pages,
        "api_posts": api_posts,
        "raw_posts_for_match": raw_posts,
        "since": since,
        "until": until,
        "stopped_http_status": stopped_http_status or "",
        "authenticated": authenticated,
        "truncated_by_max_pages": bool(
            last_payload_had_cursor and pages >= max_pages and not stopped_http_status
        ),
    }


def store_search_result(connection: sqlite3.Connection, match_id: int, query: str, payload: dict[str, Any]) -> int:
    collected_at = datetime.now(timezone.utc).isoformat()
    rows = []
    for post in payload.get("posts", []):
        record = post.get("record") or {}
        author = post.get("author") or {}
        uri = post.get("uri")
        text = record.get("text")
        if not uri or not text:
            continue
        rows.append((uri, post.get("cid"), match_id, query, text, record.get("createdAt"),
                     post.get("indexedAt"), author.get("did"), author.get("handle"),
                     post.get("likeCount", 0), post.get("replyCount", 0),
                     post.get("repostCount", 0), post.get("quoteCount", 0), collected_at,
                     json.dumps(post, ensure_ascii=False)))
    before = connection.total_changes
    with connection:
        connection.executemany(
            """INSERT INTO bluesky_posts_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(post_uri) DO UPDATE SET
            post_cid=excluded.post_cid, text_original=excluded.text_original,
            created_at=excluded.created_at, author_did=excluded.author_did,
            author_handle=excluded.author_handle, like_count=excluded.like_count,
            reply_count=excluded.reply_count, repost_count=excluded.repost_count,
            quote_count=excluded.quote_count, indexed_at=excluded.indexed_at,
            collected_at=excluded.collected_at, raw_json=excluded.raw_json""",
            rows,
        )
        connection.executemany(
            """INSERT OR IGNORE INTO bluesky_search_hits
            (post_uri, match_id, search_query, collected_at) VALUES (?, ?, ?, ?)""",
            [(row[0], match_id, query, collected_at) for row in rows],
        )
    return connection.total_changes - before


def _normalized(text: str) -> str:
    value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()
    return re.sub(r"\s+", " ", value)


def _contains_alias(text: str, aliases: list[str]) -> bool:
    normalized = _normalized(text)
    return any(re.search(rf"(?<!\w){re.escape(_normalized(alias))}(?!\w)", normalized) for alias in aliases)


def _content_type(post: sqlite3.Row) -> str:
    """Markiert verdächtige News-/Botquellen, ohne sie automatisch auszuschließen."""
    handle = (post["author_handle"] or "").casefold()
    news_tokens = ("news", "media", "press", "report", "sportsdesk", "scores", "updates", "bot")
    if any(token in handle for token in news_tokens):
        return "possible_bot" if "bot" in handle else "possible_news"
    try:
        raw = json.loads(post["raw_json"] or "{}")
    except json.JSONDecodeError:
        raw = {}
    embed = raw.get("embed") or {}
    external = embed.get("external") or {}
    if external.get("uri"):
        return "possible_news"
    return "unknown"


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def promote_valid_posts(
    connection: sqlite3.Connection,
    match_id: int,
    hours_before: int = 24,
    hours_after: int = 24,
) -> tuple[int, list[str]]:
    """Übernimmt nur Posts mit beiden Teams und passendem Match-Zeitfenster."""
    match = connection.execute(
        "SELECT home_team_id, away_team_id, kickoff FROM matches WHERE match_id=?", (match_id,)
    ).fetchone()
    if match is None:
        raise ValueError(f"Unbekannte match_id: {match_id}")
    aliases = {}
    for key in ("home_team_id", "away_team_id"):
        rows = connection.execute("SELECT alias FROM team_aliases WHERE team_id=?", (match[key],)).fetchall()
        aliases[key] = [row["alias"] for row in rows]
        if not aliases[key]:
            raise ValueError(f"Für Team {match[key]} fehlen Aliase.")

    kickoff = _parse_timestamp(match["kickoff"])
    if kickoff is None:
        raise ValueError(f"Match {match_id} besitzt keinen gültigen Anpfiff.")
    window_start = kickoff - timedelta(hours=hours_before)
    window_end = kickoff + timedelta(hours=hours_after)

    posts = connection.execute(
        """SELECT p.*, MIN(h.search_query) AS matched_query
        FROM bluesky_posts_raw p
        JOIN bluesky_search_hits h ON h.post_uri=p.post_uri
        WHERE h.match_id=? GROUP BY p.post_uri""",
        (match_id,),
    ).fetchall()
    accepted = 0
    rejected: list[str] = []
    with connection:
        # Bei erneutem Validieren werden frühere Bluesky-Ergebnisse dieses
        # Matches ersetzt, damit geänderte Filterregeln sauber greifen.
        connection.execute(
            """DELETE FROM reaction_matches WHERE match_id=? AND reaction_id IN
            (SELECT reaction_id FROM reactions WHERE platform='bluesky')""",
            (match_id,),
        )
        connection.execute("DELETE FROM bluesky_post_validation WHERE match_id=?", (match_id,))
        for post in posts:
            reason = None
            if not (_contains_alias(post["text_original"], aliases["home_team_id"])
                    and _contains_alias(post["text_original"], aliases["away_team_id"])):
                reason = "missing_team_alias"
            created_at = _parse_timestamp(post["created_at"])
            if reason is None and created_at is None:
                reason = "invalid_created_at"
            if reason is None and not (window_start <= created_at <= window_end):
                reason = "outside_time_window"
            content_type = _content_type(post)
            validated_at = datetime.now(timezone.utc).isoformat()
            if reason is not None:
                connection.execute(
                    """INSERT INTO bluesky_post_validation VALUES (?, ?, 'rejected', ?, ?, ?)
                    ON CONFLICT(post_uri, match_id) DO UPDATE SET
                    validation_status='rejected', rejection_reason=excluded.rejection_reason,
                    content_type=excluded.content_type, validated_at=excluded.validated_at""",
                    (post["post_uri"], match_id, reason, content_type, validated_at),
                )
                rejected.append(post["post_uri"])
                continue
            connection.execute(
                """INSERT INTO reactions VALUES (?, 'bluesky', ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, content_id) DO UPDATE SET
                like_count=excluded.like_count, reply_count=excluded.reply_count,
                repost_count=excluded.repost_count""",
                (f"bluesky:{post['post_uri']}", post["post_uri"], match_id,
                 post["text_original"], post["created_at"], post["author_handle"],
                 # Bluesky liefert vereinzelt negative Zaehler (beobachtet: reply_count -1) --
                 # die reactions-Tabelle verlangt >= 0, daher hier an der Grenze normalisiert.
                 max(0, post["like_count"]), max(0, post["reply_count"]), max(0, post["repost_count"]),
                 post["matched_query"], post["collected_at"]),
            )
            reaction_id = f"bluesky:{post['post_uri']}"
            connection.execute(
                "INSERT OR IGNORE INTO reaction_matches(reaction_id, match_id) VALUES (?, ?)",
                (reaction_id, match_id),
            )
            connection.execute(
                """INSERT INTO bluesky_post_validation VALUES (?, ?, 'accepted', NULL, ?, ?)
                ON CONFLICT(post_uri, match_id) DO UPDATE SET
                validation_status='accepted', rejection_reason=NULL,
                content_type=excluded.content_type, validated_at=excluded.validated_at""",
                (post["post_uri"], match_id, content_type, validated_at),
            )
            accepted += 1
        connection.execute(
            """DELETE FROM reactions WHERE platform='bluesky' AND NOT EXISTS
            (SELECT 1 FROM reaction_matches rm WHERE rm.reaction_id=reactions.reaction_id)"""
        )
    return accepted, rejected


def collect_match_query_set(
    connection: sqlite3.Connection,
    match_id: int,
    queries: list[str] | None = None,
    *,
    access_token: str | None = None,
    max_pages_per_query: int = 10,
    hours_before: int = 24,
    hours_after: int = 24,
) -> dict[str, Any]:
    """Sammelt mehrere Suchvarianten für ein Match und validiert gemeinsam."""
    selected_queries = queries or match_queries(connection, match_id)
    effective_token = access_token or create_bluesky_session()
    summaries = []
    for query in selected_queries:
        summaries.append(
            collect_match_posts(
                connection,
                match_id,
                query,
                max_pages=max_pages_per_query,
                hours_before=hours_before,
                hours_after=hours_after,
                authenticated=True,
                access_token=effective_token,
            )
        )
    accepted, rejected = promote_valid_posts(
        connection, match_id, hours_before=hours_before, hours_after=hours_after
    )
    return {
        "match_id": match_id,
        "queries": selected_queries,
        "requests_made": sum(int(item["pages"]) for item in summaries),
        "api_posts": sum(int(item["api_posts"]) for item in summaries),
        "raw_posts": connection.execute(
            "SELECT COUNT(DISTINCT post_uri) FROM bluesky_search_hits WHERE match_id=?",
            (match_id,),
        ).fetchone()[0],
        "accepted": accepted,
        "rejected": len(rejected),
        "partial": any(
            bool(item["stopped_http_status"]) or bool(item["truncated_by_max_pages"])
            for item in summaries
        ),
    }


def collect_finished_matches_batch(
    connection: sqlite3.Connection,
    *,
    match_ids: list[int] | None = None,
    max_matches: int | None = None,
    max_pages_per_query: int = 10,
    force: bool = False,
    pause_between_matches: float = 1.0,
) -> list[dict[str, Any]]:
    """Sammelt beendete Matches mit Checkpoints; abgeschlossene Läufe werden übersprungen."""
    if match_ids:
        placeholders = ",".join("?" for _ in match_ids)
        rows = connection.execute(
            f"""SELECT match_id FROM matches WHERE status='FINISHED'
            AND match_id IN ({placeholders}) ORDER BY kickoff""",
            match_ids,
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT match_id FROM matches WHERE status='FINISHED' ORDER BY kickoff"
        ).fetchall()
    ids = [row[0] for row in rows]
    if max_matches is not None:
        ids = ids[:max_matches]

    token = create_bluesky_session()
    results: list[dict[str, Any]] = []
    for position, match_id in enumerate(ids, start=1):
        if not force:
            completed = connection.execute(
                """SELECT 1 FROM collection_runs WHERE platform='bluesky'
                AND match_id=? AND status='completed' LIMIT 1""",
                (match_id,),
            ).fetchone()
            if completed:
                results.append({"match_id": match_id, "status": "skipped_completed"})
                continue

        queries = match_queries(connection, match_id)
        started_at = datetime.now(timezone.utc).isoformat()
        with connection:
            cursor = connection.execute(
                """INSERT INTO collection_runs
                (platform, match_id, started_at, status, queries_planned)
                VALUES ('bluesky', ?, ?, 'running', ?)""",
                (match_id, started_at, len(queries)),
            )
        run_id = cursor.lastrowid
        try:
            try:
                summary = collect_match_query_set(
                    connection,
                    match_id,
                    queries,
                    access_token=token,
                    max_pages_per_query=max_pages_per_query,
                )
            except requests.HTTPError as error:
                if error.response is None or error.response.status_code != 401:
                    raise
                token = create_bluesky_session()
                summary = collect_match_query_set(
                    connection,
                    match_id,
                    queries,
                    access_token=token,
                    max_pages_per_query=max_pages_per_query,
                )
            status = "partial" if summary["partial"] else "completed"
            with connection:
                connection.execute(
                    """UPDATE collection_runs SET finished_at=?, status=?, requests_made=?,
                    api_posts=?, raw_posts=?, accepted=?, rejected=? WHERE run_id=?""",
                    (datetime.now(timezone.utc).isoformat(), status, summary["requests_made"],
                     summary["api_posts"], summary["raw_posts"], summary["accepted"],
                     summary["rejected"], run_id),
                )
            summary.update({"status": status, "position": position, "total": len(ids)})
            results.append(summary)
        except Exception as error:
            with connection:
                connection.execute(
                    """UPDATE collection_runs SET finished_at=?, status='failed', error_message=?
                    WHERE run_id=?""",
                    (datetime.now(timezone.utc).isoformat(), str(error)[:1000], run_id),
                )
            results.append({"match_id": match_id, "status": "failed", "error": str(error)})
        time.sleep(pause_between_matches)
    return results
