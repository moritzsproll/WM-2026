"""Word-Cloud-Reiter: gefiltert nach aktueller Auswahl, Größe = Häufigkeit."""

from __future__ import annotations

import re

import streamlit as st
import stopwordsiso
from wordcloud import WordCloud

from dashboard.charts import is_dark_theme, metric_value
from dashboard.matches import render_filter_badge
from wm_fan_core.sentiment_ml import MENTION_RE, URL_RE

# Sprachen, die im Fanreaktionen-Korpus tatsächlich vorkommen (siehe lang-Spalte
# aus der Sentiment-Pipeline) -- deckt die Stop-Wörter für die Word Cloud ab.
WORDCLOUD_LANGUAGES = ["en", "de", "es", "pt", "fr", "it", "nl", "ko", "ja", "id", "tr", "pl", "ar", "ru"]
TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


@st.cache_data(show_spinner=False)
def _stopwords() -> set[str]:
    words: set[str] = set()
    for language in WORDCLOUD_LANGUAGES:
        words |= stopwordsiso.stopwords(language)
    return words


def _clean_text(text: str) -> str:
    text = URL_RE.sub(" ", text)
    text = MENTION_RE.sub(" ", text)
    return text


def render(frame, filters: dict[str, object]) -> None:
    render_filter_badge(frame, filters)
    if frame.empty:
        st.info("Keine Reaktionen für die aktuelle Auswahl.")
        return

    texts = frame["text"].dropna().astype(str).map(_clean_text)
    joined = " ".join(texts)

    tokens = [t.lower() for t in TOKEN_RE.findall(joined) if len(t) > 2]
    stopwords = _stopwords()
    filtered_tokens = [t for t in tokens if t not in stopwords]

    if not filtered_tokens:
        st.info("Nach Stopwort-Bereinigung sind keine Wörter für die Word Cloud übrig.")
        return

    st.caption(f"{metric_value(len(frame))} Reaktionen, {metric_value(len(filtered_tokens))} Wörter nach Stopwort-Filter.")

    cloud = WordCloud(
        width=1400, height=700,
        background_color="#22221f" if is_dark_theme() else "white",
        max_words=100, colormap="viridis",
        # collocations=False: WordCloud bildet sonst zusaetzlich Wortpaare (Bigramme) und zeigt
        # z.B. "cup", "fifa cup" und "cup match" gleichzeitig als drei separate Einträge --
        # wirkt wie doppelte Begriffe statt einer sauberen Häufigkeitsliste.
        collocations=False,
    ).generate(" ".join(filtered_tokens))
    st.image(cloud.to_array(), use_container_width=True)
