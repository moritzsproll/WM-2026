"""Grundlegende Tests fuer die neuen ML-Module.

Bewusst ohne Modell-Inferenz (kein Download/Forward-Pass von XLM-R, XLM-EMO
oder BERTopic) -- getestet wird die deterministische Python-Logik drumherum
(Label-Schwellen, Team-Zuordnung, Bot-Heuristik, Stopwort-Aufbau), damit die
Tests schnell und ohne GPU/Netzwerk laufen.
"""

from wm_fan_core.emotion_ml import _looks_like_factual_report
from wm_fan_core.sentiment_ml import _alias_hit, _label_from_score, _target_side, is_bot_like


def test_label_from_score_thresholds():
    assert _label_from_score(0.5) == "positive"
    assert _label_from_score(-0.5) == "negative"
    assert _label_from_score(0.1) == "neutral"
    assert _label_from_score(-0.1) == "neutral"


def test_alias_hit_matches_whole_words_only():
    assert _alias_hit("germany beats curacao", ["germany"])
    assert not _alias_hit("germanywatch", ["germany"])


def test_target_side_prefers_active_scores_over_mentions():
    assert _target_side(0.6, 0.0, True, True) == "home"
    assert _target_side(0.6, -0.6, True, True) == "both"
    assert _target_side(0.0, 0.0, True, True) == "both_neutral"
    assert _target_side(0.0, 0.0, False, False) == "unclear"


def test_is_bot_like_requires_url_and_repost_signal():
    assert not is_bot_like("Great goal by Mbappe!")
    assert not is_bot_like("https://example.com/article no other signal")
    assert is_bot_like("Breaking news https://example.com/article #wc2026 #news")
    assert is_bot_like("SUBSTITUTION 74' Mexico https://example.com/live")


def test_looks_like_factual_report_flags_score_bulletins_not_reactions():
    assert _looks_like_factual_report("FT: South Korea 2-1 Czech Republic Thoughts #worldcup")
    assert _looks_like_factual_report("HT: Canada 0-1 Bosnia & Herzegovina")
    assert _looks_like_factual_report("Group A standings\n\nMexico: 6 pts, +3 GD")
    assert not _looks_like_factual_report("Let's go!!!!!! Danke fuer das Spiel Jungs.")
    assert not _looks_like_factual_report("Hahahahaha wkwkwkwkwkwk")


def test_multilingual_stopwords_cover_expected_languages():
    from wm_fan_core.topics_ml import _multilingual_stopwords

    words = _multilingual_stopwords()
    assert {"the", "die", "das", "und", "le", "el"}.issubset(words)
