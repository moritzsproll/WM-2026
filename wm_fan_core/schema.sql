PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS teams (
    team_id INTEGER PRIMARY KEY,
    team_code TEXT,
    team_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_aliases (
    alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    alias TEXT NOT NULL COLLATE NOCASE,
    language TEXT,
    UNIQUE (team_id, alias),
    FOREIGN KEY (team_id) REFERENCES teams(team_id)
);

CREATE TABLE IF NOT EXISTS matches (
    match_id INTEGER PRIMARY KEY,
    competition_code TEXT NOT NULL,
    season INTEGER,
    kickoff TEXT NOT NULL,
    stage TEXT,
    group_name TEXT,
    home_team_id INTEGER,
    away_team_id INTEGER,
    regular_home_goals INTEGER,
    regular_away_goals INTEGER,
    extra_time_home_goals INTEGER,
    extra_time_away_goals INTEGER,
    penalty_home_goals INTEGER,
    penalty_away_goals INTEGER,
    winner_team_id INTEGER,
    decision_type TEXT,
    status TEXT NOT NULL,
    FOREIGN KEY (home_team_id) REFERENCES teams(team_id),
    FOREIGN KEY (away_team_id) REFERENCES teams(team_id),
    FOREIGN KEY (winner_team_id) REFERENCES teams(team_id)
);

CREATE TABLE IF NOT EXISTS bluesky_posts_raw (
    post_uri TEXT PRIMARY KEY,
    post_cid TEXT,
    candidate_match_id INTEGER NOT NULL,
    search_query TEXT NOT NULL,
    text_original TEXT NOT NULL,
    created_at TEXT,
    indexed_at TEXT,
    author_did TEXT,
    author_handle TEXT,
    like_count INTEGER NOT NULL DEFAULT 0,
    reply_count INTEGER NOT NULL DEFAULT 0,
    repost_count INTEGER NOT NULL DEFAULT 0,
    quote_count INTEGER NOT NULL DEFAULT 0,
    collected_at TEXT NOT NULL,
    raw_json TEXT,
    FOREIGN KEY (candidate_match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS youtube_videos (
    video_id TEXT PRIMARY KEY,
    match_id INTEGER NOT NULL,
    video_title TEXT NOT NULL,
    channel_name TEXT,
    published_at TEXT,
    video_url TEXT,
    search_query TEXT,
    selection_rank INTEGER CHECK (selection_rank BETWEEN 1 AND 3),
    UNIQUE (match_id, selection_rank),
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS youtube_comments_raw (
    comment_id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    text_original TEXT NOT NULL,
    published_at TEXT,
    updated_at TEXT,
    author_name TEXT,
    like_count INTEGER NOT NULL DEFAULT 0,
    reply_count INTEGER NOT NULL DEFAULT 0,
    collected_at TEXT NOT NULL,
    raw_json TEXT,
    FOREIGN KEY (video_id) REFERENCES youtube_videos(video_id)
);

CREATE TABLE IF NOT EXISTS reactions (
    reaction_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('bluesky', 'youtube')),
    content_id TEXT NOT NULL,
    parent_id TEXT,
    match_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT,
    author_name TEXT,
    like_count INTEGER NOT NULL DEFAULT 0 CHECK (like_count >= 0),
    reply_count INTEGER NOT NULL DEFAULT 0 CHECK (reply_count >= 0),
    repost_count INTEGER NOT NULL DEFAULT 0 CHECK (repost_count >= 0),
    search_term TEXT,
    collected_at TEXT NOT NULL,
    UNIQUE (platform, content_id),
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS bluesky_search_hits (
    post_uri TEXT NOT NULL,
    match_id INTEGER NOT NULL,
    search_query TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    PRIMARY KEY (post_uri, match_id, search_query),
    FOREIGN KEY (post_uri) REFERENCES bluesky_posts_raw(post_uri),
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS bluesky_post_validation (
    post_uri TEXT NOT NULL,
    match_id INTEGER NOT NULL,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('accepted', 'rejected')),
    rejection_reason TEXT,
    content_type TEXT NOT NULL DEFAULT 'unknown'
        CHECK (content_type IN ('unknown', 'possible_news', 'possible_bot')),
    validated_at TEXT NOT NULL,
    PRIMARY KEY (post_uri, match_id),
    FOREIGN KEY (post_uri) REFERENCES bluesky_posts_raw(post_uri),
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS reaction_matches (
    reaction_id TEXT NOT NULL,
    match_id INTEGER NOT NULL,
    PRIMARY KEY (reaction_id, match_id),
    FOREIGN KEY (reaction_id) REFERENCES reactions(reaction_id),
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE TABLE IF NOT EXISTS collection_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    match_id INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed')),
    queries_planned INTEGER NOT NULL DEFAULT 0,
    requests_made INTEGER NOT NULL DEFAULT 0,
    api_posts INTEGER NOT NULL DEFAULT 0,
    raw_posts INTEGER NOT NULL DEFAULT 0,
    accepted INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    FOREIGN KEY (match_id) REFERENCES matches(match_id)
);

CREATE INDEX IF NOT EXISTS idx_matches_teams
ON matches(home_team_id, away_team_id);

CREATE INDEX IF NOT EXISTS idx_reactions_match
ON reactions(match_id, platform);

CREATE INDEX IF NOT EXISTS idx_search_hits_match
ON bluesky_search_hits(match_id, post_uri);

CREATE INDEX IF NOT EXISTS idx_validation_match
ON bluesky_post_validation(match_id, validation_status);

CREATE INDEX IF NOT EXISTS idx_reaction_matches_match
ON reaction_matches(match_id, reaction_id);
