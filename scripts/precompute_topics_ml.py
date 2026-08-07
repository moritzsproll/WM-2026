"""Trainiert BERTopic einmalig auf dem Gesamtkorpus und speichert Zuordnungen.

Anders als Sentiment/Emotion laesst sich Topic-Modeling nicht chunkweise
unabhaengig berechnen -- die Cluster ergeben sich aus dem gesamten Korpus.
Das Modell wird daher einmal auf allen Reaktionstexten trainiert.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from wm_fan_core.topics_ml import (
    DEFAULT_ZEROSHOT_TOPICS,
    TOPIC_METHOD,
    encode_texts_with_progress,
    fit_topic_model,
    guided_topic_ids,
    load_entity_terms,
    mask_entities,
    topic_labels,
    topic_sizes,
)

DEFAULT_DB = PROJECT_ROOT / "data/database/wm_fan_reactions.db"


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS reaction_topic (
            reaction_id TEXT NOT NULL,
            topic_id INTEGER NOT NULL,
            topic_method TEXT NOT NULL,
            PRIMARY KEY (reaction_id, topic_method),
            FOREIGN KEY (reaction_id) REFERENCES reactions(reaction_id)
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS topics_catalog (
            topic_id INTEGER NOT NULL,
            topic_method TEXT NOT NULL,
            label TEXT NOT NULL,
            size INTEGER NOT NULL,
            PRIMARY KEY (topic_id, topic_method)
        )"""
    )
    existing_columns = {row[1] for row in connection.execute("PRAGMA table_info(topics_catalog)")}
    if "is_guided" not in existing_columns:
        # Markiert Themen, die aus der Zero-Shot-Vorgabeliste stammen (statt
        # rein datengetrieben entdeckt) -- das Dashboard zeigt diese separat,
        # weil sie sonst in der reinen Groessen-Sortierung untergehen koennen.
        connection.execute("ALTER TABLE topics_catalog ADD COLUMN is_guided INTEGER NOT NULL DEFAULT 0")
    connection.commit()


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--min-topic-size", type=int, default=50)
    parser.add_argument("--limit", type=int, help="Nur die ersten N Zeilen (zum Testen)")
    parser.add_argument(
        "--zeroshot-min-similarity", type=float, default=0.6,
        help="Aehnlichkeitsschwelle fuer die Zuordnung zu den Vorgabe-Themen (0-1)",
    )
    parser.add_argument(
        "--no-zeroshot", action="store_true",
        help="Vorgabe-Themen deaktivieren, rein datengetriebenes Clustering wie zuvor",
    )
    parser.add_argument(
        "--no-mask", action="store_true",
        help="Team-/Spielernamen NICHT vor dem Clustering maskieren",
    )
    args = parser.parse_args()

    connection = sqlite3.connect(args.db)
    ensure_schema(connection)

    frame = pd.read_sql_query(
        "SELECT reaction_id, text FROM reactions ORDER BY match_id, reaction_id", connection
    )
    if args.limit:
        frame = frame.head(args.limit)
    texts = frame["text"].fillna("").astype(str).tolist()

    if args.no_mask:
        model_texts = texts
    else:
        team_terms, player_terms = load_entity_terms(connection)
        model_texts = mask_entities(texts, team_terms, player_terms)
        changed = sum(1 for original, masked in zip(texts, model_texts) if original != masked)
        print(
            f"Entitaeten maskiert in {changed}/{len(texts)} Texten "
            f"({len(team_terms)} Team-Begriffe, {len(player_terms)} Spieler-Begriffe).",
            flush=True,
        )

    zeroshot_topic_list = None if args.no_zeroshot else DEFAULT_ZEROSHOT_TOPICS
    print(
        f"Trainiere BERTopic auf {len(model_texts)} Texten (min_topic_size={args.min_topic_size}, "
        f"zeroshot={'aus' if zeroshot_topic_list is None else len(zeroshot_topic_list)}) ...",
        flush=True,
    )

    embeddings = encode_texts_with_progress(model_texts)
    print("Embeddings fertig, starte UMAP + HDBSCAN Clustering ...", flush=True)
    topic_model, topics = fit_topic_model(
        model_texts,
        min_topic_size=args.min_topic_size,
        embeddings=embeddings,
        zeroshot_topic_list=zeroshot_topic_list,
        zeroshot_min_similarity=args.zeroshot_min_similarity,
    )
    labels = topic_labels(topic_model, zeroshot_topic_list=zeroshot_topic_list)
    sizes = topic_sizes(topic_model)
    guided_ids = set(guided_topic_ids(topic_model))
    print(f"{len(labels)} Themen gefunden ({len(guided_ids)} davon Vorgabe-Themen).", flush=True)

    with connection:
        connection.execute("DELETE FROM reaction_topic WHERE topic_method = ?", (TOPIC_METHOD,))
        connection.execute("DELETE FROM topics_catalog WHERE topic_method = ?", (TOPIC_METHOD,))
        connection.executemany(
            "INSERT INTO reaction_topic (reaction_id, topic_id, topic_method) VALUES (?, ?, ?)",
            [(rid, int(topic), TOPIC_METHOD) for rid, topic in zip(frame["reaction_id"], topics)],
        )
        connection.executemany(
            "INSERT INTO topics_catalog (topic_id, topic_method, label, size, is_guided) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    int(row.topic_id), TOPIC_METHOD, labels.get(int(row.topic_id), str(row.topic_id)),
                    int(row.size), int(int(row.topic_id) in guided_ids),
                )
                for row in sizes.itertuples(index=False)
            ],
        )

    print("Topic-Zuordnungen gespeichert.", flush=True)
    connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
