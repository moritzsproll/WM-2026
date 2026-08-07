"""Berechnet spaCy-Sentiment vorab und speichert es in SQLite."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.sentiment import score_match_texts


DEFAULT_DB = PROJECT_ROOT / "data/database/wm_fan_reactions.db"


def ensure_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS reaction_sentiment (
            reaction_id TEXT PRIMARY KEY,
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
            FOREIGN KEY (reaction_id) REFERENCES reactions(reaction_id)
        )"""
    )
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
            "spacy_lexicon_v1",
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
                target_side, sentiment_method
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(reaction_id) DO UPDATE SET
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
                sentiment_method=excluded.sentiment_method""",
            values,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--chunk-size", type=int, default=5000)
    args = parser.parse_args()

    connection = sqlite3.connect(args.db)
    ensure_table(connection)
    frame = load_reactions(connection, args.match_id)
    total = len(frame)
    print(f"Sentiment rows to score: {total}")

    for start in range(0, total, args.chunk_size):
        chunk = frame.iloc[start:start + args.chunk_size].copy()
        scored = score_match_texts(
            chunk["text"].fillna("").astype(str).tolist(),
            chunk["home_aliases"].fillna("").astype(str).tolist(),
            chunk["away_aliases"].fillna("").astype(str).tolist(),
            chunk["winner_side"].where(chunk["winner_side"].notna(), None).tolist(),
        )
        scored.insert(0, "reaction_id", chunk["reaction_id"].astype(str).tolist())
        write_scores(connection, scored)
        print(f"scored {min(start + len(chunk), total)}/{total}", flush=True)

    connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
