"""Streamlit-Dashboard für WM-Fanreaktionen: Overview + 4 Use-Case-Reiter."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import tempfile

MPLCONFIGDIR = Path(tempfile.gettempdir()) / "wm_2026_matplotlib"
MPLCONFIGDIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", str(MPLCONFIGDIR))

import matplotlib

matplotlib.use("Agg")
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.data import DB_PATH, load_filter_options, load_reactions, pipeline_status
from dashboard.flags import team_de
from dashboard.tabs import emotion, overview, sentiment, topics, wordcloud_tab

st.set_page_config(page_title="WM 2026 Fananalyse", page_icon="⚽", layout="wide", initial_sidebar_state="expanded")

st.markdown(
    "<style>.reaction-table{font-size:12px;border-collapse:collapse;width:100%}"
    ".reaction-table td,.reaction-table th{padding:4px 8px;border-bottom:1px solid #e8eaef;text-align:left}</style>",
    unsafe_allow_html=True,
)

if not DB_PATH.exists():
    st.error(f"Datenbank nicht gefunden: {DB_PATH}")
    st.stop()

db_mtime = DB_PATH.stat().st_mtime
options = load_filter_options(db_mtime)
status = pipeline_status(db_mtime)

st.title("WM 2026 Fananalyse")

status_notes = []
for name, (done, total) in status.items():
    if 0 < done < total:
        status_notes.append(f"{name}: {done:,}/{total:,} ({done/total*100:.0f}%)".replace(",", "."))
if status_notes:
    st.info("Hintergrundjobs laufen noch -- " + " · ".join(status_notes))

FILTER_KEYS = ["filter_platforms", "filter_team", "filter_match_id"]

with st.sidebar:
    header_col, reset_col = st.columns((2.2, 1))
    header_col.header("Filter")
    if reset_col.button("Zurücksetzen"):
        for key in FILTER_KEYS:
            st.session_state.pop(key, None)
        st.rerun()
    st.caption("Gilt für die 4 Analyse-Reiter, nicht für Overview.")
    platforms = st.multiselect("Plattform", options["platforms"], default=options["platforms"], key="filter_platforms")
    selected_team = st.selectbox("Team", [None, *options["teams"]], format_func=lambda t: "Alle Teams" if t is None else team_de(t), key="filter_team")
    selected_match_id = st.selectbox(
        "Spiel", [None, *options["match_ids"]],
        format_func=lambda match_id: "Alle Spiele" if match_id is None else options["match_labels"][match_id],
        key="filter_match_id",
    )

filters = {
    "platforms": platforms,
    "stages": options["stages"],
    "teams": [selected_team] if selected_team else [],
    "match_id": selected_match_id,
}

tab_overview, tab_sentiment, tab_emotion, tab_topics, tab_wordcloud = st.tabs(
    ["Overview", "Sentimentanalyse", "Emotionserkennung", "Themenanalyse", "Word Cloud"]
)

with tab_overview:
    overview.render()

with st.spinner("Lade gefilterte Reaktionen ..."):
    filtered = load_reactions(filters)

if filtered.empty:
    with tab_sentiment, tab_emotion, tab_topics, tab_wordcloud:
        st.warning("Keine Reaktionen für die aktuelle Filterauswahl.")
else:
    with tab_sentiment:
        sentiment.render(filtered, filters)
    with tab_emotion:
        emotion.render(filtered, filters)
    with tab_topics:
        topics.render(filtered, filters)
    with tab_wordcloud:
        wordcloud_tab.render(filtered, filters)
