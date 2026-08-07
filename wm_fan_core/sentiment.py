"""spaCy-basierte, lexikongetriebene Sentiment-Scores fuer Fanreaktionen.

Die Scores sind bewusst transparent gehalten: spaCy tokenisiert die
Originaltexte, danach werden Fussball- und Wertungsbegriffe pro Text und pro
Team-Perspektive verrechnet. Es wird kein Uebersetzungsschritt verwendet.
"""

from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache
from typing import Any, Iterable

import pandas as pd


POSITIVE_TERMS = {
    "amazing", "awesome", "beautiful", "best", "brilliant", "class", "clean",
    "clutch", "comeback", "cooked", "dominant", "electric", "elite",
    "excellent", "fantastic", "favorite", "fire", "fun", "genius", "goat",
    "goal", "goals", "good", "great", "happy", "hero", "hype",
    "incredible", "joy", "legend", "love", "masterclass", "perfect",
    "proud", "respect", "strong", "super", "top", "unreal", "vamos",
    "victory", "win", "winner", "won", "wow",
    "assist", "belter", "banger", "brace", "clean-sheet", "clean-sheet",
    "deserved", "deserve", "deservedly", "fight", "fought", "save",
    "saves", "worldie",
    "geil", "gut", "hammer", "krass", "liebe", "sieg", "stark", "super",
    "tor", "tore", "verdient", "weltklasse", "wahnsinn", "weiter",
    "bien", "bueno", "grande", "bravo", "merci", "magnifique",
}

NEGATIVE_TERMS = {
    "awful", "bad", "boring", "bottle", "clown", "disaster", "dive",
    "embarrassing", "fraud", "hate", "horrible", "injury", "joke", "loss",
    "lost", "miss", "missed", "mistake", "offside", "poor", "red-card",
    "robbed", "sad", "shame", "shocking", "terrible", "trash", "ugly",
    "weak", "worst",
    "choke", "choked", "collapse", "diving", "eliminated", "frauds",
    "overrated", "rigged", "shambles", "washed",
    "schlecht", "peinlich", "langweilig", "niederlage", "schwach",
    "traurig", "scheisse", "verloren", "schiri", "malo", "mal", "nul",
}

TEAM_POSITIVE_ACTIONS = {
    "beat", "beats", "beating", "defeat", "defeated", "defeats", "destroy",
    "destroyed", "dominates", "dominated", "edge", "edged", "eliminate",
    "eliminated", "hammer", "hammered", "outclass", "outclassed", "smash",
    "smashed", "thrash", "thrashed", "win", "wins", "won",
}

TEAM_NEGATIVE_ACTIONS = {
    "lose", "loses", "lost", "bottle", "bottled", "collapse", "collapsed",
    "choke", "choked", "fall", "fell",
}

NEGATIONS = {
    "no", "not", "never", "none", "without", "kein", "keine", "nicht",
    "nie", "nunca", "pas", "non",
}

INTENSIFIERS = {
    "very", "really", "so", "too", "absolutely", "fucking", "extremely",
    "sehr", "richtig", "mega", "total", "absolut", "muy", "tres",
}

ALIAS_SEPARATOR = "|||"


@lru_cache(maxsize=1)
def load_spacy_pipeline() -> Any:
    """Laedt eine schlanke spaCy-Pipeline ohne externes Sprachmodell."""
    try:
        import spacy
    except ImportError as error:  # pragma: no cover - covered by dashboard error path.
        raise RuntimeError("spaCy ist nicht installiert. Fuehre `pip install spacy` aus.") from error
    return spacy.blank("xx")


def _label(score: float) -> str:
    if score >= 0.35:
        return "positive"
    if score <= -0.35:
        return "negative"
    return "neutral"


def _normalized_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = normalized.casefold()
    normalized = re.sub(r"[^a-z0-9#@]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _split_aliases(value: str | Iterable[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        values = value.split(ALIAS_SEPARATOR)
    else:
        values = list(value)
    aliases = []
    seen = set()
    for alias in values:
        cleaned = _normalized_text(str(alias))
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        aliases.append(cleaned)
    return sorted(aliases, key=len, reverse=True)


def _tokens(doc: object) -> list[str]:
    result = []
    for token in doc:  # type: ignore[operator]
        if getattr(token, "is_space", False) or getattr(token, "is_punct", False):
            continue
        value = _normalized_text(str(getattr(token, "lemma_", "") or getattr(token, "text", "")))
        if value:
            result.append(value)
    return result


def _token_spans(tokens: list[str], aliases: list[str]) -> list[tuple[int, int]]:
    spans = []
    if not tokens or not aliases:
        return spans
    for alias in aliases:
        parts = alias.split()
        if not parts:
            continue
        width = len(parts)
        for index in range(0, len(tokens) - width + 1):
            if tokens[index:index + width] == parts:
                spans.append((index, index + width - 1))
    return spans


def _term_value(value: str) -> float:
    if value in POSITIVE_TERMS:
        return 1.0
    if value in NEGATIVE_TERMS:
        return -1.0
    return 0.0


def _adjusted_term_score(tokens: list[str], index: int) -> float:
    term_score = _term_value(tokens[index])
    if not term_score:
        return 0.0
    window = tokens[max(0, index - 3):index]
    if any(item in NEGATIONS for item in window):
        term_score *= -1
    if any(item in INTENSIFIERS for item in window):
        term_score *= 1.35
    return term_score


def _score_tokens(tokens: list[str]) -> tuple[float, str]:
    score = 0.0
    scored_terms = 0
    for index in range(len(tokens)):
        term_score = _adjusted_term_score(tokens, index)
        if not term_score:
            continue
        score += term_score
        scored_terms += 1

    if scored_terms == 0:
        return 0.0, "neutral"
    normalized = score / math.sqrt(scored_terms)
    return normalized, _label(normalized)


def _nearest_side(index: int, home_spans: list[tuple[int, int]], away_spans: list[tuple[int, int]]) -> str | None:
    def distance(spans: list[tuple[int, int]]) -> int | None:
        if not spans:
            return None
        return min(min(abs(index - start), abs(index - end)) for start, end in spans)

    home_distance = distance(home_spans)
    away_distance = distance(away_spans)
    if home_distance is None and away_distance is None:
        return None
    if home_distance is None:
        return "away"
    if away_distance is None:
        return "home"
    if home_distance == away_distance:
        return None
    return "home" if home_distance < away_distance else "away"


def _action_scores(tokens: list[str], home_spans: list[tuple[int, int]], away_spans: list[tuple[int, int]]) -> tuple[float, float]:
    home_score = 0.0
    away_score = 0.0
    for index, value in enumerate(tokens):
        if value in TEAM_POSITIVE_ACTIONS:
            before = _nearest_side(index - 1, home_spans, away_spans)
            after = _nearest_side(index + 1, home_spans, away_spans)
            if before and after and before != after:
                if before == "home":
                    home_score += 1.25
                    away_score -= 0.75
                else:
                    away_score += 1.25
                    home_score -= 0.75
        elif value in TEAM_NEGATIVE_ACTIONS:
            side = _nearest_side(index, home_spans, away_spans)
            if side == "home":
                home_score -= 1.0
            elif side == "away":
                away_score -= 1.0
    return home_score, away_score


def _side_scores(tokens: list[str], home_aliases: list[str], away_aliases: list[str], overall_score: float) -> tuple[float, float, str]:
    home_spans = _token_spans(tokens, home_aliases)
    away_spans = _token_spans(tokens, away_aliases)
    home_score, away_score = _action_scores(tokens, home_spans, away_spans)
    home_mentions = bool(home_spans)
    away_mentions = bool(away_spans)

    for index in range(len(tokens)):
        term_score = _adjusted_term_score(tokens, index)
        if not term_score:
            continue
        side = _nearest_side(index, home_spans, away_spans)
        if side == "home":
            home_score += term_score
        elif side == "away":
            away_score += term_score

    if home_mentions and not away_mentions and overall_score:
        home_score += overall_score
    elif away_mentions and not home_mentions and overall_score:
        away_score += overall_score
    elif home_mentions and away_mentions and not home_score and not away_score and overall_score:
        home_score += overall_score * 0.5
        away_score += overall_score * 0.5

    home_score = home_score / math.sqrt(max(1, len(home_spans)))
    away_score = away_score / math.sqrt(max(1, len(away_spans)))

    home_active = abs(home_score) >= 0.35
    away_active = abs(away_score) >= 0.35
    if home_active and away_active:
        target = "both"
    elif home_active:
        target = "home"
    elif away_active:
        target = "away"
    elif home_mentions and away_mentions:
        target = "both_neutral"
    elif home_mentions:
        target = "home_neutral"
    elif away_mentions:
        target = "away_neutral"
    else:
        target = "unclear"
    return home_score, away_score, target


def score_texts(texts: Iterable[str], batch_size: int = 1000) -> pd.DataFrame:
    """Berechnet Sentiment-Score und Label fuer eine Textserie."""
    nlp = load_spacy_pipeline()
    rows = []
    for doc in nlp.pipe((text or "" for text in texts), batch_size=batch_size):
        score, label = _score_tokens(_tokens(doc))
        rows.append({"sentiment_score": score, "sentiment_label": label})
    return pd.DataFrame(rows)


def score_match_texts(
    texts: Iterable[str],
    home_aliases: Iterable[str | Iterable[str] | None],
    away_aliases: Iterable[str | Iterable[str] | None],
    winner_sides: Iterable[str | None],
    batch_size: int = 1000,
) -> pd.DataFrame:
    """Berechnet allgemeines und teambezogenes Sentiment fuer Matchtexte."""
    nlp = load_spacy_pipeline()
    meta = list(zip(home_aliases, away_aliases, winner_sides))
    rows = []
    for doc, (home_value, away_value, winner_side) in zip(
        nlp.pipe((text or "" for text in texts), batch_size=batch_size),
        meta,
    ):
        tokens = _tokens(doc)
        overall_score, overall_label = _score_tokens(tokens)
        home_score, away_score, target_side = _side_scores(
            tokens,
            _split_aliases(home_value),
            _split_aliases(away_value),
            overall_score,
        )
        winner_score = 0.0
        loser_score = 0.0
        if winner_side == "home":
            winner_score = home_score
            loser_score = away_score
        elif winner_side == "away":
            winner_score = away_score
            loser_score = home_score

        rows.append(
            {
                "sentiment_score": overall_score,
                "sentiment_label": overall_label,
                "home_sentiment_score": home_score,
                "home_sentiment_label": _label(home_score),
                "away_sentiment_score": away_score,
                "away_sentiment_label": _label(away_score),
                "winner_sentiment_score": winner_score,
                "winner_sentiment_label": _label(winner_score),
                "loser_sentiment_score": loser_score,
                "loser_sentiment_label": _label(loser_score),
                "target_side": target_side,
            }
        )
    return pd.DataFrame(rows)
