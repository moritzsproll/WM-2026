"""Berechnet multilinguales ML-Sentiment vorab und speichert es in SQLite.

Ergaenzt reaction_sentiment um Zeilen mit sentiment_method='xlmr_twitter_v1'
(alte spacy_lexicon_v1-Zeilen bleiben unveraendert bestehen) sowie eine
lang- und is_bot_like-Spalte je Reaktion.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.sentiment_ml import (
    SENTIMENT_METHOD,
    detect_languages,
    flag_bot_like,
    score_match_texts,
)

DEFAULT_DB = PROJECT_ROOT / "data/database/wm_fan_reactions.db"


def ensure_schema(connection: sqlite3.Connection) -> None:
    columns = {row[1]: row for row in connection.execute("PRAGMA table_info(reaction_sentiment)")}
    pk_columns = [row[1] for row in columns.values() if row[5] > 0]
    if columns and pk_columns == ["reaction_id"]:
        # Altes Schema (Lexikon-Aera, PK nur reaction_id) unterstuetzt keine
        # Mehrfachmethoden pro reaction_id. Alte Tabelle wird archiviert
        # (nicht geloescht) und durch das neue Schema ersetzt.
        connection.execute(
            "ALTER TABLE reaction_sentiment RENAME TO reaction_sentiment_spacy_lexicon_v1"
        )
        connection.commit()

    connection.execute(
        """CREATE TABLE IF NOT EXISTS reaction_sentiment (
            reaction_id TEXT NOT NULL,
            sentiment_score REAL NOT NULL,
            sentiment_label TEXT NOT NULL,
            home_sentiment_score REAL NOT NULL,
            home_sentiment_label TEXT NOT NULL,
            away_sentiment_score REAL NOT NULL,
            away_sentiment_label TEXT NOT NULL,
            winner_sentiment_score REAL NOT NULL,
            winner_sentiment_label TEXT NOT NULL,
            loser_sentiment_score REAL NOT NULL,
            loser_sentiment_label TEXT NOT NULL,
            target_side TEXT NOT NULL,
            sentiment_method TEXT NOT NULL DEFAULT 'spacy_lexicon_v1',
            lang TEXT,
            is_bot_like INTEGER,
            PRIMARY KEY (reaction_id, sentiment_method),
            FOREIGN KEY (reaction_id) REFERENCES reactions(reaction_id)
        )"""
    )
    existing_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(reaction_sentiment)")
    }
    if "lang" not in existing_columns:
        connection.execute("ALTER TABLE reaction_sentiment ADD COLUMN lang TEXT")
    if "is_bot_like" not in existing_columns:
        connection.execute("ALTER TABLE reaction_sentiment ADD COLUMN is_bot_like INTEGER")
    connection.commit()


def load_reactions(connection: sqlite3.Connection, match_id: int | None) -> pd.DataFrame:
    where = "WHERE r.match_id = ?" if match_id is not None else ""
    params = (match_id,) if match_id is not None else ()
    query = f"""
    SELECT
        r.reaction_id,
        r.text,
        (
            SELECT GROUP_CONCAT(alias, '|||')
            FROM team_aliases
            WHERE team_id = m.home_team_id
        ) AS home_aliases,
        (
            SELECT GROUP_CONCAT(alias, '|||')
            FROM team_aliases
            WHERE team_id = m.away_team_id
        ) AS away_aliases,
        CASE
            WHEN m.winner_team_id = m.home_team_id THEN 'home'
            WHEN m.winner_team_id = m.away_team_id THEN 'away'
            ELSE NULL
        END AS winner_side
    FROM reactions r
    JOIN matches m ON m.match_id = r.match_id
    {where}
    ORDER BY r.match_id, r.reaction_id
    """
    return pd.read_sql_query(query, connection, params=params)


def write_scores(connection: sqlite3.Connection, rows: pd.DataFrame) -> None:
    values = [
        (
            row.reaction_id,
            row.sentiment_score,
            row.sentiment_label,
            row.home_sentiment_score,
            row.home_sentiment_label,
            row.away_sentiment_score,
            row.away_sentiment_label,
            row.winner_sentiment_score,
            row.winner_sentiment_label,
            row.loser_sentiment_score,
            row.loser_sentiment_label,
            row.target_side,
            SENTIMENT_METHOD,
            row.lang,
            int(row.is_bot_like),
        )
        for row in rows.itertuples(index=False)
    ]
    with connection:
        connection.executemany(
            """INSERT INTO reaction_sentiment (
                reaction_id, sentiment_score, sentiment_label,
                home_sentiment_score, home_sentiment_label,
                away_sentiment_score, away_sentiment_label,
                winner_sentiment_score, winner_sentiment_label,
                loser_sentiment_score, loser_sentiment_label,
                target_side, sentiment_method, lang, is_bot_like
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(reaction_id, sentiment_method) DO UPDATE SET
                sentiment_score=excluded.sentiment_score,
                sentiment_label=excluded.sentiment_label,
                home_sentiment_score=excluded.home_sentiment_score,
                home_sentiment_label=excluded.home_sentiment_label,
                away_sentiment_score=excluded.away_sentiment_score,
                away_sentiment_label=excluded.away_sentiment_label,
                winner_sentiment_score=excluded.winner_sentiment_score,
                winner_sentiment_label=excluded.winner_sentiment_label,
                loser_sentiment_score=excluded.loser_sentiment_score,
                loser_sentiment_label=excluded.loser_sentiment_label,
                target_side=excluded.target_side,
                lang=excluded.lang,
                is_bot_like=excluded.is_bot_like""",
            values,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--chunk-size", type=int, default=2000)
    parser.add_argument("--limit", type=int, help="Nur die ersten N Zeilen (zum Testen)")
    args = parser.parse_args()

    connection = sqlite3.connect(args.db)
    ensure_schema(connection)
    frame = load_reactions(connection, args.match_id)
    if args.limit:
        frame = frame.head(args.limit)
    total = len(frame)
    print(f"Sentiment rows to score: {total}", flush=True)

    start_time = time.time()
    for start in range(0, total, args.chunk_size):
        chunk = frame.iloc[start:start + args.chunk_size].copy()
        texts = chunk["text"].fillna("").astype(str).tolist()

        scored = score_match_texts(
            texts,
            chunk["home_aliases"].fillna("").astype(str).tolist(),
            chunk["away_aliases"].fillna("").astype(str).tolist(),
            chunk["winner_side"].where(chunk["winner_side"].notna(), None).tolist(),
            batch_size=32,
        )
        scored.insert(0, "reaction_id", chunk["reaction_id"].astype(str).tolist())
        scored["lang"] = detect_languages(texts)
        scored["is_bot_like"] = flag_bot_like(texts)

        write_scores(connection, scored)
        done = min(start + len(chunk), total)
        elapsed = time.time() - start_time
        rate = done / elapsed if elapsed > 0 else 0.0
        remaining = (total - done) / rate if rate > 0 else 0.0
        print(
            f"scored {done}/{total}  ({rate:.1f} texte/s, ~{remaining/60:.1f} min verbleibend)",
            flush=True,
        )

    connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
