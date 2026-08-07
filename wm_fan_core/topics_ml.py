"""Mehrsprachiges Topic-Modeling fuer Fanreaktionen (BERTopic).

Modellwahl: BERTopic auf Basis mehrsprachiger Satz-Embeddings
(sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2). Klassisches
TF-IDF-Clustering wuerde Sprachen nicht gemeinsam behandeln -- ein
franzoesischer und ein portugiesischer Kommentar zum selben Thema haetten
keine gemeinsamen Tokens und wuerden nie im selben Cluster landen. Mit
semantischen Embeddings ist das kein Problem, weil aehnliche Bedeutung
unabhaengig von der Sprache nahe beieinander liegt.

Bot-/News-Reposts (reaction_sentiment.is_bot_like) werden hier NICHT
herausgefiltert, obwohl das die Cluster-Qualitaet vermutlich verbessern
wuerde -- die Spec sieht fuer die Themenanalyse keinen Bot-Filter vor, und
um nicht ueber den Scope hinauszugehen, laeuft das Modell einheitlich ueber
alle Reaktionen.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from functools import lru_cache
from typing import Any

import pandas as pd

EMBEDDING_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
TOPIC_METHOD = "bertopic_multilingual_v1"
OUTLIER_TOPIC_ID = -1

TEAM_PLACEHOLDER = "team"
PLAYER_PLACEHOLDER = "spieler"

# Vorgabe-Themen fuer Zero-Shot-Clustering: Ohne das dominieren Laender- und
# Spielernamen die Cluster (staerkstes semantisches Signal in kurzen
# Social-Media-Texten), waehrend inhaltliche Diskursthemen wie Schiedsrichter-
# kritik untergehen. Diese Liste gibt BERTopic feste Zielthemen vor, denen
# Texte oberhalb der Aehnlichkeitsschwelle direkt zugeordnet werden.
DEFAULT_ZEROSHOT_TOPICS = [
    "Schiedsrichter, VAR, Foulspiel, umstrittene Entscheidung",
    "Elfmeter, Elfmeterschießen, Strafstoß",
    "Trainer, Nationaltrainer, Taktik, Aufstellung",
    "Niederlage, Ausscheiden, enttäuschendes Aus",
    "Kritik oder Respekt für die gegnerische Mannschaft",
    "Lob oder Kritik für einen einzelnen Spieler",
    "Tor, Torschuss, Spielhighlight",
    "Fangesänge, Stimmung im Stadion, Jubel",
    "Verletzung, verletzter Spieler",
]


@lru_cache(maxsize=1)
def _load_embedding_model() -> Any:
    import torch
    from sentence_transformers import SentenceTransformer

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    return SentenceTransformer(EMBEDDING_MODEL_NAME, device=device)


def _multilingual_stopwords() -> list[str]:
    """Sammelt Stopwoerter ueber die im Korpus haeufigsten Sprachen.

    Ohne das landen Fuellwoerter wie 'die/das/und' als eigene, inhaltsleere
    Themen-Cluster in der c-TF-IDF-Repraesentation (beobachtet im Testlauf).
    Die Embeddings selbst (fuer das Clustering) sind davon nicht betroffen,
    nur die Woerter, die als Themen-Label angezeigt werden.
    """
    import stopwordsiso

    languages = ["en", "de", "es", "pt", "fr", "it", "nl", "ko", "ja", "id", "tr", "pl"]
    words: set[str] = set()
    for language in languages:
        words |= stopwordsiso.stopwords(language)
    # Platzhalter aus der Entitaeten-Maskierung sind kein Themen-Inhalt.
    words |= {TEAM_PLACEHOLDER, PLAYER_PLACEHOLDER}
    return sorted(words)


def _ascii_fold(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()


def _expand_terms(terms: list[str]) -> set[str]:
    """Ergaenzt Akzent-freie Varianten, weil Social-Media-Text Akzente oft weglaesst."""
    expanded: set[str] = set()
    for term in terms:
        term = term.strip()
        if len(term) < 3:
            continue
        expanded.add(term)
        folded = _ascii_fold(term)
        if folded and folded != term:
            expanded.add(folded)
    return expanded


def load_entity_terms(connection: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Laedt Team- und (die wenigen bekannten) Spielernamen zum Maskieren vor dem Clustering.

    Team-Alias-Abdeckung ist vollstaendig (`team_aliases`); Spieler-Abdeckung
    beschraenkt sich auf `top_scorers` (nur Torschuetzenkoenig-Rangliste,
    keine vollstaendigen Kader) -- reicht aber, um die auffaelligsten
    Einzelspieler-Cluster (z.B. Messi, Mbappe) zu entschaerfen.
    """
    team_terms: set[str] = set()
    for row in connection.execute("SELECT team_name, team_code FROM teams"):
        team_terms |= _expand_terms([value for value in row if value])
    for row in connection.execute("SELECT alias FROM team_aliases"):
        team_terms |= _expand_terms([row[0]])

    player_terms: set[str] = set()
    try:
        for (player_name,) in connection.execute(
            "SELECT DISTINCT player_name FROM top_scorers WHERE player_name IS NOT NULL"
        ):
            player_terms |= _expand_terms([player_name])
            player_terms |= _expand_terms([player_name.split()[-1]])
    except sqlite3.OperationalError:
        pass  # Tabelle existiert noch nicht (Torschuetzen-Update lief noch nicht).

    return sorted(team_terms, key=len, reverse=True), sorted(player_terms, key=len, reverse=True)


def _build_pattern(terms: list[str]) -> "re.Pattern[str] | None":
    if not terms:
        return None
    alternation = "|".join(re.escape(term) for term in terms)
    return re.compile(rf"\b(?:{alternation})\b", flags=re.IGNORECASE)


def mask_entities(texts: list[str], team_terms: list[str], player_terms: list[str]) -> list[str]:
    """Ersetzt Team-/Spielernamen durch neutrale Platzhalter vor Embedding/Clustering.

    Ziel: Cluster sollen sich nach Gespraechsinhalt bilden (Schiedsrichter,
    Taktik, Elfmeter, ...) statt nach 'wer erwaehnt wird' -- Laender- und
    Spielernamen sind sonst das staerkste semantische Signal und ueberdecken
    inhaltliche Themen komplett (beobachtet im ersten Lauf ohne Maskierung).
    """
    team_pattern = _build_pattern(team_terms)
    player_pattern = _build_pattern(player_terms)
    masked = []
    for text in texts:
        result = text
        if team_pattern is not None:
            result = team_pattern.sub(TEAM_PLACEHOLDER, result)
        if player_pattern is not None:
            result = player_pattern.sub(PLAYER_PLACEHOLDER, result)
        masked.append(result)
    return masked


def encode_texts_with_progress(texts: list[str], batch_size: int = 64, chunk_size: int = 5000):
    """Berechnet Embeddings in Chunks mit Fortschrittsausgabe (fuer lange Laeufe im Hintergrund).

    BERTopic/SentenceTransformer geben bei grossen Korpora sonst ueber lange
    Zeit keinerlei Lebenszeichen aus -- ohne das laesst sich ein haengender
    Prozess nicht von einem nur langsamen unterscheiden.
    """
    import time

    import numpy as np

    embedding_model = _load_embedding_model()
    total = len(texts)
    chunks = []
    start_time = time.time()
    for start in range(0, total, chunk_size):
        chunk = texts[start:start + chunk_size]
        chunks.append(embedding_model.encode(chunk, batch_size=batch_size, show_progress_bar=False))
        done = min(start + chunk_size, total)
        elapsed = time.time() - start_time
        rate = done / elapsed if elapsed > 0 else 0.0
        remaining = (total - done) / rate if rate > 0 else 0.0
        print(f"embedded {done}/{total}  ({rate:.1f} texte/s, ~{remaining/60:.1f} min verbleibend)", flush=True)
    return np.concatenate(chunks, axis=0)


def fit_topic_model(
    texts: list[str],
    min_topic_size: int = 50,
    embeddings: Any = None,
    zeroshot_topic_list: list[str] | None = None,
    zeroshot_min_similarity: float = 0.6,
) -> tuple[Any, list[int]]:
    """Trainiert BERTopic auf dem gesamten Korpus und liefert (Modell, Topic-IDs).

    `embeddings` kann vorab (z.B. mit Fortschrittsausgabe via
    encode_texts_with_progress) berechnet werden; sonst wird ohne Fortschrittslog
    intern encodiert.

    `zeroshot_topic_list` gibt feste Zielthemen vor (z.B. "Schiedsrichter und
    VAR"): Texte mit ausreichender Aehnlichkeit werden direkt zugeordnet,
    der Rest wird wie gewohnt frei geclustert. Ohne Vorgabe verhaelt sich die
    Funktion wie zuvor (rein datengetriebene Cluster).
    """
    from bertopic import BERTopic
    from sklearn.feature_extraction.text import CountVectorizer
    from umap import UMAP

    embedding_model = _load_embedding_model()
    if embeddings is None:
        embeddings = embedding_model.encode(texts, batch_size=64, show_progress_bar=False)
    vectorizer_model = CountVectorizer(stop_words=_multilingual_stopwords(), min_df=2)
    # UMAP ist ohne festen random_state nicht deterministisch -- zwei Laeufe mit
    # identischen Daten koennen sonst unterschiedliche Cluster-Anzahlen liefern
    # (beobachtet im Testlauf). Fuer reproduzierbare Themen wird der Seed fixiert.
    umap_model = UMAP(n_neighbors=15, n_components=5, min_dist=0.0, metric="cosine", random_state=42)

    topic_model = BERTopic(
        embedding_model=embedding_model,
        vectorizer_model=vectorizer_model,
        umap_model=umap_model,
        min_topic_size=min_topic_size,
        zeroshot_topic_list=zeroshot_topic_list,
        zeroshot_min_similarity=zeroshot_min_similarity,
        calculate_probabilities=False,
        verbose=True,
    )
    topics, _probs = topic_model.fit_transform(texts, embeddings)
    return topic_model, topics


def topic_labels(
    topic_model: Any, top_n_words: int = 3, zeroshot_topic_list: list[str] | None = None
) -> dict[int, str]:
    """Menschenlesbares Label je Topic.

    Fuer Themen, die aus `zeroshot_topic_list` vorgegeben wurden, wird die
    vorgegebene Beschreibung selbst als Label verwendet (lesbarer als die
    c-TF-IDF-Schluesselwoerter); alle uebrigen Themen bekommen weiterhin ein
    Label aus ihren staerksten Schluesselwoertern.
    """
    zeroshot_topic_ids = guided_topic_ids(topic_model)
    labels: dict[int, str] = {}
    for topic_id in topic_model.get_topics():
        if topic_id == OUTLIER_TOPIC_ID:
            labels[topic_id] = "Sonstiges / kein klares Thema"
            continue
        if zeroshot_topic_list is not None and topic_id in zeroshot_topic_ids:
            labels[topic_id] = zeroshot_topic_list[zeroshot_topic_ids[topic_id]]
            continue
        words = [word for word, _weight in topic_model.get_topic(topic_id)[:top_n_words]]
        labels[topic_id] = ", ".join(words) if words else f"Thema {topic_id}"
    return labels


def guided_topic_ids(topic_model: Any) -> dict[int, int]:
    """Bildet finale Topic-IDs auf ihren Index in `zeroshot_topic_list` ab.

    Leer, wenn kein Zero-Shot-Clustering verwendet wurde. BERTopic haengt
    diese Zuordnung intern an `_topic_id_to_zeroshot_topic_idx` (siehe
    `_combine_zeroshot_topics` in der bertopic-Quelle).
    """
    return dict(getattr(topic_model, "_topic_id_to_zeroshot_topic_idx", {}) or {})


def topic_sizes(topic_model: Any) -> pd.DataFrame:
    info = topic_model.get_topic_info()
    return info.rename(columns={"Topic": "topic_id", "Count": "size", "Name": "raw_name"})
