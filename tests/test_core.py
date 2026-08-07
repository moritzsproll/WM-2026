import sqlite3

import pandas as pd

from wm_fan_core.aliases import match_queries, seed_default_aliases
from wm_fan_core.bluesky import promote_valid_posts, store_search_result
from wm_fan_core.bluesky_import import import_bluesky_raw_files, promote_bluesky_matches
from wm_fan_core.database import initialize_database
from wm_fan_core.football import store_world_cup_data
from wm_fan_core.sentiment import score_match_texts
from wm_fan_core.youtube_import import import_youtube_files


def database():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    initialize_database(connection)
    return connection


def sample_payload():
    return {
        "competition": {"code": "WC"},
        "season": {"startDate": "2026-06-11"},
        "matches": [{
            "id": 12345,
            "utcDate": "2026-06-20T19:00:00Z",
            "stage": "GROUP_STAGE",
            "group": "GROUP_A",
            "status": "FINISHED",
            "homeTeam": {"id": 1, "name": "Germany", "tla": "GER"},
            "awayTeam": {"id": 2, "name": "Curaçao", "tla": "CUW"},
            "score": {
                "winner": "HOME_TEAM",
                "duration": "REGULAR",
                "fullTime": {"home": 2, "away": 1},
            },
        }],
    }


def test_football_and_aliases():
    connection = database()
    team_count, match_count = store_world_cup_data(connection, sample_payload())
    assert (team_count, match_count) == (2, 1)
    seed_default_aliases(connection)
    assert connection.execute("SELECT COUNT(*) FROM team_aliases").fetchone()[0] >= 4
    match = connection.execute("SELECT * FROM matches").fetchone()
    assert match["regular_home_goals"] == 2
    assert match["winner_team_id"] == 1


def test_bluesky_promotion_requires_both_teams():
    connection = database()
    store_world_cup_data(connection, sample_payload())
    seed_default_aliases(connection)
    payload = {"posts": [
        {"uri": "at://good", "cid": "a", "record": {"text": "Germany beats Curaçao", "createdAt": "2026-06-20T21:00:00Z"}},
        {"uri": "at://bad", "cid": "b", "record": {"text": "Germany played well", "createdAt": "2026-06-20T21:00:00Z"}},
    ]}
    store_search_result(connection, 12345, "Germany Curacao", payload)
    accepted, rejected = promote_valid_posts(connection, 12345)
    assert accepted == 1
    assert rejected == ["at://bad"]
    assert connection.execute("SELECT COUNT(*) FROM reactions").fetchone()[0] == 1
    reasons = connection.execute(
        "SELECT validation_status, rejection_reason FROM bluesky_post_validation"
    ).fetchall()
    assert {tuple(row) for row in reasons} == {
        ("accepted", None),
        ("rejected", "missing_team_alias"),
    }
    assert "Germany Curaçao" in match_queries(connection, 12345)


def test_youtube_import(tmp_path):
    connection = database()
    store_world_cup_data(connection, sample_payload())
    videos = pd.DataFrame([{
        "video_id": "v1", "match_id": 12345, "video_title": "Germany vs Curaçao",
        "channel_name": "Channel", "published_at": "2026-06-20T22:00:00Z",
        "video_url": "https://youtube.test/v1", "search_query": "Germany Curacao", "selection_rank": 1,
    }])
    comments = pd.DataFrame([{
        "comment_id": "c1", "video_id": "v1", "text_original": "Great match",
        "published_at": "2026-06-20T22:15:00Z", "updated_at": "2026-06-20T22:15:00Z",
        "author_name": "User", "like_count": 2, "reply_count": 0,
    }])
    vp, cp = tmp_path / "videos.csv", tmp_path / "comments.csv"
    videos.to_csv(vp, index=False)
    comments.to_csv(cp, index=False)
    imported_videos, imported_comments, _ = import_youtube_files(
        connection, vp, cp, require_three_videos=False
    )
    assert (imported_videos, imported_comments) == (1, 1)
    reaction = connection.execute("SELECT * FROM reactions").fetchone()
    assert reaction["platform"] == "youtube"
    assert reaction["match_id"] == 12345


def test_bluesky_raw_import(tmp_path):
    connection = database()
    store_world_cup_data(connection, sample_payload())
    seed_default_aliases(connection)
    posts = pd.DataFrame([{
        "post_uri": "at://good",
        "post_cid": "a",
        "match_id": 12345,
        "search_query": "Germany Curacao",
        "text_original": "Germany beats Curacao",
        "created_at": "2026-06-20T21:00:00Z",
        "indexed_at": "2026-06-20T21:01:00Z",
        "author_did": "did:plc:test",
        "author_handle": "fan.test",
        "like_count": 2,
        "reply_count": 1,
        "repost_count": 0,
        "quote_count": 0,
        "collected_at": "2026-07-17T08:00:00Z",
        "raw_json": "{}",
    }])
    hits = pd.DataFrame([{
        "post_uri": "at://good",
        "match_id": 12345,
        "search_query": "Germany Curacao",
        "collected_at": "2026-07-17T08:00:00Z",
    }])
    runs = pd.DataFrame([{
        "match_id": 12345,
        "match": "Germany vs Curaçao",
        "status": "completed",
        "queries_planned": 1,
        "requests_made": 1,
        "api_posts": 1,
        "unique_posts_for_match": 1,
        "started_at": "2026-07-17T08:00:00Z",
        "finished_at": "2026-07-17T08:01:00Z",
        "error_message": "",
    }])
    pp, hp, rp = tmp_path / "posts.csv", tmp_path / "hits.csv", tmp_path / "runs.csv"
    posts.to_csv(pp, index=False)
    hits.to_csv(hp, index=False)
    runs.to_csv(rp, index=False)
    imported_posts, imported_hits, imported_runs = import_bluesky_raw_files(connection, pp, hp, rp)
    accepted, rejected = promote_bluesky_matches(connection)
    assert (imported_posts, imported_hits, imported_runs) == (1, 1, 1)
    assert (accepted, rejected) == (1, 0)
    assert connection.execute("SELECT COUNT(*) FROM bluesky_posts_raw").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM reactions WHERE platform='bluesky'").fetchone()[0] == 1


def test_team_perspective_sentiment():
    scored = score_match_texts(
        ["Germany destroyed Curacao"],
        ["Germany|||Deutschland|||GER"],
        ["Curaçao|||Curacao|||CUW"],
        ["home"],
    )
    row = scored.iloc[0]
    assert row["home_sentiment_score"] > 0
    assert row["away_sentiment_score"] < 0
    assert row["winner_sentiment_score"] == row["home_sentiment_score"]
    assert row["loser_sentiment_score"] == row["away_sentiment_score"]
