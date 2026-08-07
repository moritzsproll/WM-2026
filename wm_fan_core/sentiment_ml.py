"""Multilinguale Sentiment-Analyse fuer Fanreaktionen.

Ersetzt das Lexikon-Verfahren (`wm_fan_core.sentiment`) durch ein
vortrainiertes Transformer-Modell (XLM-R, auf Social-Media-Text in ~8
Sprachen trainiert), plus Sprach-Erkennung (fastText) und eine grobe
Bot-/News-Heuristik. Die Team-Zuordnung (Home/Away/Gewinner/Verlierer)
folgt derselben Architektur wie im Lexikon-Verfahren: Bei Texten, die nur
ein Team erwaehnen, uebernimmt dieses Team den Gesamt-Score; werden beide
Teams erwaehnt, wird satzweise nachgeschaerft.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from .sentiment import _normalized_text, _split_aliases

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FASTTEXT_MODEL_PATH = PROJECT_ROOT / "models/lid.176.ftz"

SENTIMENT_MODEL_NAME = "cardiffnlp/twitter-xlm-roberta-base-sentiment-multilingual"
SENTIMENT_METHOD = "xlmr_twitter_v1"

LABEL_THRESHOLD = 0.35

URL_RE = re.compile(r"https?://\S+")
MENTION_RE = re.compile(r"@\w+")
NEWS_SOURCE_RE = re.compile(r"[-–—]\s*[A-Z][A-Za-z0-9&' ]{3,40}$")
SCORE_UPDATE_RE = re.compile(r"SUBSTITUTION|\U0001F504|\bGOAL\b|\bRED CARD\b|\bYELLOW CARD\b")
CLAUSE_SPLIT_RE = re.compile(
    r"(?<=[.!?\n,;])\s+"
    r"|\s+(?:but|however|while|although|aber|jedoch|sondern|während|"
    r"pero|però|mais|mas|cependant|toutefois)\s+",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _load_sentiment_model() -> Any:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(SENTIMENT_MODEL_NAME)
    model = AutoModelForSequenceClassification.from_pretrained(SENTIMENT_MODEL_NAME)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model.to(device)
    model.eval()
    return tokenizer, model, device


@lru_cache(maxsize=1)
def _load_lang_model() -> Any:
    import fasttext
    import fasttext.FastText
    import numpy as np

    if not FASTTEXT_MODEL_PATH.exists():
        raise RuntimeError(
            f"fastText-Sprachmodell fehlt unter {FASTTEXT_MODEL_PATH}. "
            "Herunterladen: https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.ftz"
        )
    # fasttext.FastText.predict() ruft intern np.array(probs, copy=False) auf --
    # bricht seit NumPy 2.x mit "Unable to avoid copy", weil das Array dafuer
    # kopiert werden muss. Nur innerhalb dieses Moduls gepatcht, nicht global.
    fasttext.FastText.np.array = lambda obj, *a, **kw: np.asarray(obj)
    return fasttext.load_model(str(FASTTEXT_MODEL_PATH))


def _preprocess(text: str) -> str:
    text = URL_RE.sub("http", text)
    text = MENTION_RE.sub("@user", text)
    return text


def _label_from_score(score: float) -> str:
    if score > LABEL_THRESHOLD:
        return "positive"
    if score < -LABEL_THRESHOLD:
        return "negative"
    return "neutral"


def _predict_batch(texts: list[str], batch_size: int = 64) -> list[tuple[str, float, float]]:
    """Liefert je Text (label, confidence, signed_score) mit signed_score in [-1, 1]."""
    import torch

    if not texts:
        return []

    tokenizer, model, device = _load_sentiment_model()
    id2label = {int(key): str(value).lower() for key, value in model.config.id2label.items()}
    results: list[tuple[str, float, float]] = []

    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch = [_preprocess(text or "") for text in texts[start:start + batch_size]]
            encoded = tokenizer(
                batch, return_tensors="pt", padding=True, truncation=True, max_length=128
            ).to(device)
            logits = model(**encoded).logits
            probs = torch.softmax(logits, dim=-1).cpu().numpy()
            for row in probs:
                index = int(row.argmax())
                label = id2label[index]
                confidence = float(row[index])
                if label == "positive":
                    signed = confidence
                elif label == "negative":
                    signed = -confidence
                else:
                    signed = 0.0
                results.append((label, confidence, signed))
    return results


def detect_languages(texts: Iterable[str]) -> list[str | None]:
    """Erkennt die dominante Sprache je Text via fastText lid.176."""
    model = _load_lang_model()
    languages: list[str | None] = []
    for text in texts:
        cleaned = (text or "").replace("\n", " ").strip()
        if not cleaned:
            languages.append(None)
            continue
        labels, _probs = model.predict(cleaned, k=1)
        languages.append(labels[0].replace("__label__", "") if labels else None)
    return languages


def is_bot_like(text: str | None) -> bool:
    """Grobe Heuristik fuer automatisierte News-/Score-Reposts statt echter Fan-Reaktionen."""
    if not text:
        return False
    if not URL_RE.search(text):
        return False
    if text.count("#") >= 2:
        return True
    if SCORE_UPDATE_RE.search(text):
        return True
    if NEWS_SOURCE_RE.search(text.strip()):
        return True
    return False


def flag_bot_like(texts: Iterable[str]) -> list[bool]:
    return [is_bot_like(text) for text in texts]


def score_texts(texts: Iterable[str], batch_size: int = 64) -> pd.DataFrame:
    """Berechnet Sentiment-Score und Label fuer eine Textserie (ohne Team-Zuordnung)."""
    texts = list(texts)
    predictions = _predict_batch(texts, batch_size=batch_size)
    rows = [
        {"sentiment_score": signed, "sentiment_label": label}
        for label, _confidence, signed in predictions
    ]
    return pd.DataFrame(rows)


def _split_clauses(text: str) -> list[str]:
    parts = CLAUSE_SPLIT_RE.split(text.strip())
    return [part for part in parts if part.strip()]


def _alias_hit(text_normalized: str, aliases: list[str]) -> bool:
    for alias in aliases:
        if re.search(r"\b" + re.escape(alias) + r"\b", text_normalized):
            return True
    return False


def _target_side(
    home_score: float, away_score: float, home_mentioned: bool, away_mentioned: bool
) -> str:
    home_active = abs(home_score) >= LABEL_THRESHOLD
    away_active = abs(away_score) >= LABEL_THRESHOLD
    if home_active and away_active:
        return "both"
    if home_active:
        return "home"
    if away_active:
        return "away"
    if home_mentioned and away_mentioned:
        return "both_neutral"
    if home_mentioned:
        return "home_neutral"
    if away_mentioned:
        return "away_neutral"
    return "unclear"


def score_match_texts(
    texts: Iterable[str],
    home_aliases: Iterable[str | Iterable[str] | None],
    away_aliases: Iterable[str | Iterable[str] | None],
    winner_sides: Iterable[str | None],
    batch_size: int = 64,
) -> pd.DataFrame:
    """Berechnet allgemeines und teambezogenes Sentiment fuer Matchtexte."""
    texts = [text or "" for text in texts]
    home_alias_lists = [_split_aliases(value) for value in home_aliases]
    away_alias_lists = [_split_aliases(value) for value in away_aliases]
    winner_side_list = list(winner_sides)

    overall_predictions = _predict_batch(texts, batch_size=batch_size)

    home_mentions: list[bool] = []
    away_mentions: list[bool] = []
    for text, home_al, away_al in zip(texts, home_alias_lists, away_alias_lists):
        normalized = _normalized_text(text)
        home_mentions.append(_alias_hit(normalized, home_al))
        away_mentions.append(_alias_hit(normalized, away_al))

    both_idx = [i for i in range(len(texts)) if home_mentions[i] and away_mentions[i]]
    sentence_texts: list[str] = []
    sentence_owner: list[tuple[int, str]] = []
    for i in both_idx:
        for clause in _split_clauses(texts[i]):
            normalized_clause = _normalized_text(clause)
            hits_home = _alias_hit(normalized_clause, home_alias_lists[i])
            hits_away = _alias_hit(normalized_clause, away_alias_lists[i])
            if hits_home and not hits_away:
                sentence_texts.append(clause)
                sentence_owner.append((i, "home"))
            elif hits_away and not hits_home:
                sentence_texts.append(clause)
                sentence_owner.append((i, "away"))

    sentence_predictions = _predict_batch(sentence_texts, batch_size=batch_size)
    side_scores: dict[int, dict[str, list[float]]] = {i: {"home": [], "away": []} for i in both_idx}
    for (i, side), (_label, _confidence, signed) in zip(sentence_owner, sentence_predictions):
        side_scores[i][side].append(signed)

    rows = []
    for i, text in enumerate(texts):
        overall_label, _confidence, overall_signed = overall_predictions[i]

        home_score = 0.0
        away_score = 0.0
        if home_mentions[i] and not away_mentions[i]:
            home_score = overall_signed
        elif away_mentions[i] and not home_mentions[i]:
            away_score = overall_signed
        elif home_mentions[i] and away_mentions[i]:
            home_values = side_scores[i]["home"]
            away_values = side_scores[i]["away"]
            home_score = sum(home_values) / len(home_values) if home_values else overall_signed * 0.5
            away_score = sum(away_values) / len(away_values) if away_values else overall_signed * 0.5

        target_side = _target_side(home_score, away_score, home_mentions[i], away_mentions[i])

        winner_side = winner_side_list[i] if i < len(winner_side_list) else None
        winner_score = 0.0
        loser_score = 0.0
        if winner_side == "home":
            winner_score, loser_score = home_score, away_score
        elif winner_side == "away":
            winner_score, loser_score = away_score, home_score

        rows.append(
            {
                "sentiment_score": overall_signed,
                "sentiment_label": overall_label,
                "home_sentiment_score": home_score,
                "home_sentiment_label": _label_from_score(home_score),
                "away_sentiment_score": away_score,
                "away_sentiment_label": _label_from_score(away_score),
                "winner_sentiment_score": winner_score,
                "winner_sentiment_label": _label_from_score(winner_score),
                "loser_sentiment_score": loser_score,
                "loser_sentiment_label": _label_from_score(loser_score),
                "target_side": target_side,
            }
        )
    return pd.DataFrame(rows)
