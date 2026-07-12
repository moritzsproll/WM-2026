"""Validierter CSV-Import der vom YouTube-Team gelieferten Daten."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

VIDEO_COLUMNS = ["video_id", "match_id", "video_title", "channel_name", "published_at",
                 "video_url", "search_query", "selection_rank"]
COMMENT_COLUMNS = ["comment_id", "video_id", "text_original", "published_at", "updated_at",
                   "author_name", "like_count", "reply_count"]


def _read_contract(path: str | Path, expected: list[str], name: str) -> pd.DataFrame:
    frame = pd.read_csv(path)
    missing = [column for column in expected if column not in frame.columns]
    extra = [column for column in frame.columns if column not in expected]
    if missing or extra:
        raise ValueError(f"Ungültige {name}-Datei: missing={missing}, extra={extra}")
    return frame[expected]


def import_youtube_files(connection: sqlite3.Connection, videos_path: str | Path,
                         comments_path: str | Path,
                         require_three_videos: bool = True) -> tuple[int, int, int]:
    videos = _read_contract(videos_path, VIDEO_COLUMNS, "Videos")
    comments = _read_contract(comments_path, COMMENT_COLUMNS, "Kommentare")
    if videos["video_id"].duplicated().any() or comments["comment_id"].duplicated().any():
        raise ValueError("Video- oder Kommentar-IDs sind in der Importdatei doppelt.")
    for frame, columns, name in (
        (videos, ["video_id", "match_id", "video_title", "selection_rank"], "Videos"),
        (comments, ["comment_id", "video_id", "text_original"], "Kommentare"),
    ):
        for column in columns:
            if frame[column].isna().any() or frame[column].astype(str).str.strip().eq("").any():
                raise ValueError(f"{name}: Pflichtfeld {column} enthält leere Werte.")

    videos["match_id"] = pd.to_numeric(videos["match_id"], errors="raise").astype(int)
    videos["selection_rank"] = pd.to_numeric(videos["selection_rank"], errors="raise").astype(int)
    for column in ("like_count", "reply_count"):
        comments[column] = pd.to_numeric(comments[column], errors="raise").fillna(0).astype(int)
        if (comments[column] < 0).any():
            raise ValueError(f"Kommentare: {column} darf nicht negativ sein.")
    for frame, column in ((videos, "published_at"), (comments, "published_at"), (comments, "updated_at")):
        nonempty = frame[column].dropna()
        if not nonempty.empty and pd.to_datetime(nonempty, utc=True, errors="coerce").isna().any():
            raise ValueError(f"Ungültige Zeitstempel in {column}.")

    if require_three_videos:
        for match_id, group in videos.groupby("match_id"):
            ranks = set(group["selection_rank"].tolist())
            if len(group) != 3 or ranks != {1, 2, 3}:
                raise ValueError(
                    f"Match {match_id} benötigt genau drei Videos mit selection_rank 1, 2 und 3."
                )
    valid_matches = {row[0] for row in connection.execute("SELECT match_id FROM matches")}
    unknown_matches = set(videos["match_id"].dropna().astype(int)) - valid_matches
    if unknown_matches:
        raise ValueError(f"Unbekannte match_id(s): {sorted(unknown_matches)}")
    known_video_ids = set(videos["video_id"].astype(str))
    unknown_videos = set(comments["video_id"].astype(str)) - known_video_ids
    if unknown_videos:
        raise ValueError(f"Kommentare verweisen auf unbekannte video_id(s): {sorted(unknown_videos)}")

    collected_at = datetime.now(timezone.utc).isoformat()
    before = connection.total_changes
    with connection:
        connection.executemany(
            "INSERT INTO youtube_videos VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(video_id) DO UPDATE SET match_id=excluded.match_id, video_title=excluded.video_title",
            videos.where(pd.notna(videos), None).itertuples(index=False, name=None),
        )
        comment_rows = [tuple(row) + (collected_at, None) for row in
                        comments.where(pd.notna(comments), None).itertuples(index=False, name=None)]
        connection.executemany(
            "INSERT INTO youtube_comments_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(comment_id) DO UPDATE SET text_original=excluded.text_original, "
            "like_count=excluded.like_count, reply_count=excluded.reply_count, updated_at=excluded.updated_at",
            comment_rows,
        )
        connection.execute(
            """INSERT INTO reactions
            SELECT 'youtube:' || c.comment_id, 'youtube', c.comment_id, c.video_id, v.match_id,
            c.text_original, c.published_at, c.author_name, c.like_count, c.reply_count, 0,
            v.search_query, c.collected_at
            FROM youtube_comments_raw c JOIN youtube_videos v ON v.video_id=c.video_id
            ON CONFLICT(platform, content_id) DO UPDATE SET
            text=excluded.text, like_count=excluded.like_count, reply_count=excluded.reply_count"""
        )
        connection.execute(
            """INSERT OR IGNORE INTO reaction_matches(reaction_id, match_id)
            SELECT 'youtube:' || c.comment_id, v.match_id
            FROM youtube_comments_raw c JOIN youtube_videos v ON v.video_id=c.video_id"""
        )
    changes = connection.total_changes - before
    return len(videos), len(comments), changes
