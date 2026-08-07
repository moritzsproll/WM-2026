"""Multilinguale Emotionserkennung fuer Fanreaktionen.

Modellwahl: MilaNLProc/xlm-emo-t (XLM-EMO). Baut wie unser Sentiment-Modell
(wm_fan_core.sentiment_ml) auf der XLM-T-Architektur (Twitter-XLM-RoBERTa)
auf und ist damit technologisch konsistent und fuer Social-Media-Text
mehrsprachig trainiert.

Wichtige Einschraenkung: Das Modell kennt nur 4 Emotionsklassen (anger,
fear, joy, sadness) und hat KEINE eigene "neutral"-Klasse -- es liefert
immer die wahrscheinlichste der vier, auch fuer rein faktische Kommentare
ohne erkennbare Emotion. Um das abzufedern, wird bei niedriger
Modell-Konfidenz (< EMOTION_CONFIDENCE_THRESHOLD) stattdessen
"no_emotion" zurueckgegeben, statt eine schwache Vorhersage als sicheres
Ergebnis auszugeben.

Das reicht allein aber nicht aus: Spielstand-Bulletins, Tabellenstaende und
Ergebnis-Reposts ("FT: Team A 2-1 Team B", Gruppentabellen, News-Reposts)
werden vom Modell mit HOHER Konfidenz faelschlich als "joy" eingeordnet --
vermutlich weil Fussball-Vokabular (Tore, Sieg, Turnier) lexikalisch positiv
wirkt, auch wenn der Text keine persoenliche Reaktion ist. Der
Konfidenz-Schwellenwert greift hier nicht, weil die Fehleinschaetzung
selbstbewusst getroffen wird. Solche Texte werden deshalb schon vor dem
Modellaufruf per Heuristik erkannt (_looks_like_factual_report) und direkt
als "no_emotion" gewertet, analog zur is_bot_like-Heuristik im
Sentiment-Modul.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Iterable

import pandas as pd

from .sentiment_ml import NEWS_SOURCE_RE, SCORE_UPDATE_RE, _preprocess, is_bot_like

EMOTION_MODEL_NAME = "MilaNLProc/xlm-emo-t"
EMOTION_METHOD = "xlm_emo_t_v1"
EMOTION_CONFIDENCE_THRESHOLD = 0.55
NO_EMOTION_LABEL = "no_emotion"

# Halbzeit-/Endstand-Bulletins ("FT: ...", "HT: ...") und Tabellenstaende --
# hochfrequente Fehlerquelle fuer falsches "joy"-Label, siehe Modul-Docstring.
FULLTIME_BULLETIN_RE = re.compile(r"^\s*(FT|HT)\s*:", re.IGNORECASE)
STANDINGS_RE = re.compile(r"\bstandings\b", re.IGNORECASE)


def _looks_like_factual_report(text: str) -> bool:
    """Erkennt sachliche Spielstand-/Tabellen-/News-Repost-Texte ohne persoenliche Reaktion."""
    if not text:
        return False
    stripped = text.strip()
    return bool(
        is_bot_like(text)
        or SCORE_UPDATE_RE.search(text)
        or NEWS_SOURCE_RE.search(stripped)
        or FULLTIME_BULLETIN_RE.match(stripped)
        or STANDINGS_RE.search(text)
    )


@lru_cache(maxsize=1)
def _load_emotion_model() -> Any:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(EMOTION_MODEL_NAME)
    model = AutoModelForSequenceClassification.from_pretrained(EMOTION_MODEL_NAME)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model.to(device)
    model.eval()
    return tokenizer, model, device


def _predict_batch(texts: list[str], batch_size: int = 32) -> list[tuple[str, float]]:
    """Liefert je Text (emotion_label, confidence). Confidence < Schwelle -> 'no_emotion'.

    Sachliche Spielstand-/Tabellen-/News-Repost-Texte (_looks_like_factual_report)
    werden schon vor dem Modellaufruf als 'no_emotion' gewertet, statt sie dem
    Modell zu geben -- es haette sie sonst mit hoher, aber falscher Konfidenz als
    'joy' eingeordnet (siehe Modul-Docstring).
    """
    import torch

    if not texts:
        return []

    report_mask = [_looks_like_factual_report(text) for text in texts]
    score_indices = [i for i, is_report in enumerate(report_mask) if not is_report]
    results: list[tuple[str, float]] = [(NO_EMOTION_LABEL, 0.0)] * len(texts)
    if not score_indices:
        return results

    to_score = [texts[i] for i in score_indices]
    tokenizer, model, device = _load_emotion_model()
    id2label = {int(key): str(value).lower() for key, value in model.config.id2label.items()}
    scored: list[tuple[str, float]] = []

    with torch.no_grad():
        for start in range(0, len(to_score), batch_size):
            batch = [_preprocess(text or "") for text in to_score[start:start + batch_size]]
            encoded = tokenizer(
                batch, return_tensors="pt", padding=True, truncation=True, max_length=128
            ).to(device)
            logits = model(**encoded).logits
            probs = torch.softmax(logits, dim=-1).cpu().numpy()
            for row in probs:
                index = int(row.argmax())
                confidence = float(row[index])
                label = id2label[index] if confidence >= EMOTION_CONFIDENCE_THRESHOLD else NO_EMOTION_LABEL
                scored.append((label, confidence))

    for original_index, prediction in zip(score_indices, scored):
        results[original_index] = prediction
    return results


def score_texts(texts: Iterable[str], batch_size: int = 32) -> pd.DataFrame:
    """Berechnet die dominante Emotion je Text."""
    texts = [text or "" for text in texts]
    predictions = _predict_batch(texts, batch_size=batch_size)
    rows = [
        {"emotion_label": label, "emotion_confidence": confidence}
        for label, confidence in predictions
    ]
    return pd.DataFrame(rows)
