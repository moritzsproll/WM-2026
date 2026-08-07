"""Berechnet multilinguale Emotionslabels vorab und speichert sie in SQLite."""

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

from wm_fan_core.emotion_ml import EMOTION_METHOD, score_texts

DEFAULT_DB = PROJECT_ROOT / "data/database/wm_fan_reactions.db"


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS reaction_emotion (
            reaction_id TEXT NOT NULL,
            emotion_label TEXT NOT NULL,
            emotion_confidence REAL NOT NULL,
            emotion_method TEXT NOT NULL,
            PRIMARY KEY (reaction_id, emotion_method),
            FOREIGN KEY (reaction_id) REFERENCES reactions(reaction_id)
        )"""
    )
    connection.commit()


def load_reactions(
    connection: sqlite3.Connection, match_id: int | None, skip_scored: bool = False
) -> pd.DataFrame:
    clauses = []
    params: list[object] = []
    if match_id is not None:
        clauses.append("r.match_id = ?")
        params.append(match_id)
    if skip_scored:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM reaction_emotion re "
            "WHERE re.reaction_id = r.reaction_id AND re.emotion_method = ?)"
        )
        params.append(EMOTION_METHOD)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"SELECT r.reaction_id, r.text FROM reactions r {where} ORDER BY r.match_id, r.reaction_id"
    return pd.read_sql_query(query, connection, params=params)


def write_scores(connection: sqlite3.Connection, rows: pd.DataFrame) -> None:
    values = [
        (row.reaction_id, row.emotion_label, row.emotion_confidence, EMOTION_METHOD)
        for row in rows.itertuples(index=False)
    ]
    with connection:
        connection.executemany(
            """INSERT INTO reaction_emotion (reaction_id, emotion_label, emotion_confidence, emotion_method)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(reaction_id, emotion_method) DO UPDATE SET
                emotion_label=excluded.emotion_label,
                emotion_confidence=excluded.emotion_confidence""",
            values,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--chunk-size", type=int, default=3000)
    parser.add_argument("--limit", type=int, help="Nur die ersten N Zeilen (zum Testen)")
    parser.add_argument(
        "--skip-scored", action="store_true",
        help="Reaktionen ueberspringen, die fuer diese Methode schon eine Zeile in reaction_emotion haben",
    )
    args = parser.parse_args()

    connection = sqlite3.connect(args.db)
    ensure_schema(connection)
    frame = load_reactions(connection, args.match_id, skip_scored=args.skip_scored)
    if args.limit:
        frame = frame.head(args.limit)
    total = len(frame)
    print(f"Emotion rows to score: {total}", flush=True)

    start_time = time.time()
    for start in range(0, total, args.chunk_size):
        chunk = frame.iloc[start:start + args.chunk_size].copy()
        texts = chunk["text"].fillna("").astype(str).tolist()
        scored = score_texts(texts, batch_size=32)
        scored.insert(0, "reaction_id", chunk["reaction_id"].astype(str).tolist())
        write_scores(connection, scored)
        done = min(start + len(chunk), total)
        elapsed = time.time() - start_time
        rate = done / elapsed if elapsed > 0 else 0.0
        remaining = (total - done) / rate if rate > 0 else 0.0
        print(f"scored {done}/{total}  ({rate:.1f} texte/s, ~{remaining/60:.1f} min verbleibend)", flush=True)

    connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
