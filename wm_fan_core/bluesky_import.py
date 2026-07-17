"""Import der gespeicherten Bluesky-Rohdaten in SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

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


def _read_csv(path: str | Path, expected: list[str], name: str) -> pd.DataFrame:
    frame = pd.read_csv(path)
    missing = [column for column in expected if column not in frame.columns]
    extra = [column for column in frame.columns if column not in expected]
    if missing or extra:
        raise ValueError(f"Ungültige {name}-Datei: missing={missing}, extra={extra}")
    return frame[expected]


def _known_match_ids(connection: sqlite3.Connection) -> set[int]:
    return {int(row[0]) for row in connection.execute("SELECT match_id FROM matches")}


def _validate_match_ids(connection: sqlite3.Connection, frame: pd.DataFrame, name: str) -> None:
    known = _known_match_ids(connection)
    match_ids = set(pd.to_numeric(frame["match_id"], errors="raise").astype(int))
    unknown = match_ids - known
    if unknown:
        raise ValueError(f"{name}: unbekannte match_id(s): {sorted(unknown)}")


def import_bluesky_raw_files(
    connection: sqlite3.Connection,
    posts_path: str | Path,
    hits_path: str | Path,
    runs_path: str | Path | None = None,
    *,
    replace_runs: bool = True,
) -> tuple[int, int, int]:
    """Importiert Bluesky-Rohposts, Suchtreffer und optionale Lauf-Checkpoints."""
    posts = _read_csv(posts_path, POST_COLUMNS, "Bluesky-Posts")
    hits = _read_csv(hits_path, HIT_COLUMNS, "Bluesky-Suchtreffer")
    runs = _read_csv(runs_path, RUN_COLUMNS, "Bluesky-Läufe") if runs_path else pd.DataFrame()

    if posts["post_uri"].duplicated().any():
        raise ValueError("Bluesky-Posts: post_uri ist doppelt.")
    if hits.duplicated(["post_uri", "match_id", "search_query"]).any():
        raise ValueError("Bluesky-Suchtreffer enthalten doppelte Schlüssel.")

    for frame, columns, name in (
        (posts, ["post_uri", "match_id", "search_query", "text_original", "collected_at"], "Bluesky-Posts"),
        (hits, ["post_uri", "match_id", "search_query", "collected_at"], "Bluesky-Suchtreffer"),
    ):
        for column in columns:
            if frame[column].isna().any() or frame[column].astype(str).str.strip().eq("").any():
                raise ValueError(f"{name}: Pflichtfeld {column} enthält leere Werte.")

    for frame, name in ((posts, "Bluesky-Posts"), (hits, "Bluesky-Suchtreffer")):
        _validate_match_ids(connection, frame, name)

    unknown_posts = set(hits["post_uri"].astype(str)) - set(posts["post_uri"].astype(str))
    if unknown_posts:
        raise ValueError(f"Bluesky-Suchtreffer verweisen auf unbekannte post_uri(s): {len(unknown_posts)}")

    for frame, columns, name in (
        (posts, ["like_count", "reply_count", "repost_count", "quote_count"], "Bluesky-Posts"),
        (runs, ["queries_planned", "requests_made", "api_posts", "unique_posts_for_match"], "Bluesky-Läufe"),
    ):
        if frame.empty:
            continue
        for column in columns:
            frame[column] = pd.to_numeric(frame[column], errors="raise").fillna(0).astype(int)
            if (frame[column] < 0).any():
                raise ValueError(f"{name}: {column} darf nicht negativ sein.")

    posts["match_id"] = pd.to_numeric(posts["match_id"], errors="raise").astype(int)
    hits["match_id"] = pd.to_numeric(hits["match_id"], errors="raise").astype(int)
    if not runs.empty:
        runs["match_id"] = pd.to_numeric(runs["match_id"], errors="raise").astype(int)
        _validate_match_ids(connection, runs, "Bluesky-Läufe")

    post_rows = posts.where(pd.notna(posts), None)[
        [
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
    ].itertuples(index=False, name=None)
    hit_rows = hits.where(pd.notna(hits), None).itertuples(index=False, name=None)

    with connection:
        connection.executemany(
            """INSERT INTO bluesky_posts_raw
            (post_uri, post_cid, candidate_match_id, search_query, text_original, created_at,
            indexed_at, author_did, author_handle, like_count, reply_count, repost_count,
            quote_count, collected_at, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(post_uri) DO UPDATE SET
            post_cid=excluded.post_cid,
            candidate_match_id=excluded.candidate_match_id,
            search_query=excluded.search_query,
            text_original=excluded.text_original,
            created_at=excluded.created_at,
            indexed_at=excluded.indexed_at,
            author_did=excluded.author_did,
            author_handle=excluded.author_handle,
            like_count=excluded.like_count,
            reply_count=excluded.reply_count,
            repost_count=excluded.repost_count,
            quote_count=excluded.quote_count,
            collected_at=excluded.collected_at,
            raw_json=excluded.raw_json""",
            post_rows,
        )
        connection.executemany(
            """INSERT OR IGNORE INTO bluesky_search_hits
            (post_uri, match_id, search_query, collected_at)
            VALUES (?, ?, ?, ?)""",
            hit_rows,
        )
        if not runs.empty:
            if replace_runs:
                connection.execute("DELETE FROM collection_runs WHERE platform='bluesky'")
            run_rows = [
                (
                    int(row.match_id),
                    row.started_at,
                    row.finished_at if pd.notna(row.finished_at) else None,
                    row.status,
                    int(row.queries_planned),
                    int(row.requests_made),
                    int(row.api_posts),
                    int(row.unique_posts_for_match),
                    row.error_message if pd.notna(row.error_message) else None,
                )
                for row in runs.itertuples(index=False)
            ]
            connection.executemany(
                """INSERT INTO collection_runs
                (platform, match_id, started_at, finished_at, status, queries_planned,
                requests_made, api_posts, raw_posts, error_message)
                VALUES ('bluesky', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                run_rows,
            )
    return len(posts), len(hits), len(runs)


def promote_bluesky_matches(
    connection: sqlite3.Connection,
    match_ids: list[int] | None = None,
) -> tuple[int, int]:
    """Validiert importierte Bluesky-Posts je Match und übernimmt gültige Reactions."""
    from .bluesky import promote_valid_posts

    if match_ids is None:
        rows = connection.execute(
            "SELECT DISTINCT match_id FROM bluesky_search_hits ORDER BY match_id"
        ).fetchall()
        match_ids = [int(row[0]) for row in rows]

    total_accepted = 0
    total_rejected = 0
    for match_id in match_ids:
        accepted, rejected = promote_valid_posts(connection, match_id)
        total_accepted += accepted
        total_rejected += len(rejected)
        with connection:
            connection.execute(
                """UPDATE collection_runs
                SET accepted=?, rejected=?
                WHERE platform='bluesky' AND match_id=?""",
                (accepted, len(rejected), match_id),
            )
    return total_accepted, total_rejected
