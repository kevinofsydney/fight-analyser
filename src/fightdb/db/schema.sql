-- Fight Analyser core schema (DuckDB). Contract file: see AGENTS.md before changing.
-- IDs: UFCStats hex IDs where a source provides them ("ufcstats" alias), otherwise
-- "<source>:<id>" (e.g. "espn:401914105", "fc:372536").
-- Derived tables (fighter_snapshots, matchup_projections, division_baselines, ...) are
-- rebuilt by `fightdb build` and are defined by the code that creates them.

CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER PRIMARY KEY,
    applied_at  TIMESTAMP DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS events (
    event_id    VARCHAR PRIMARY KEY,
    name        VARCHAR NOT NULL,
    date        DATE,
    location    VARCHAR,
    status      VARCHAR NOT NULL,            -- 'upcoming' | 'completed' | 'cancelled' | 'past'
    source      VARCHAR NOT NULL,            -- 'fight_canon' | 'greco' | 'espn'
    updated_at  TIMESTAMP DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS fighters (
    fighter_id  VARCHAR PRIMARY KEY,
    name        VARCHAR NOT NULL,
    nickname    VARCHAR,
    dob         DATE,
    height_cm   DOUBLE,
    reach_cm    DOUBLE,
    stance      VARCHAR,
    sex         VARCHAR,                     -- 'M' | 'F' | NULL
    pro_wins    INTEGER,
    pro_losses  INTEGER,
    pro_draws   INTEGER,
    nationality VARCHAR,
    source      VARCHAR NOT NULL,
    updated_at  TIMESTAMP DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS fighter_aliases (
    source      VARCHAR NOT NULL,            -- 'ufcstats' | 'fight_canon' | 'espn' | ...
    source_id   VARCHAR NOT NULL,
    fighter_id  VARCHAR NOT NULL,
    name        VARCHAR,
    method      VARCHAR,                     -- how the link was made: 'source' | 'exact' | 'fuzzy' | 'override'
    PRIMARY KEY (source, source_id)
);

CREATE TABLE IF NOT EXISTS bouts (
    bout_id          VARCHAR PRIMARY KEY,
    event_id         VARCHAR NOT NULL,
    weight_class     VARCHAR,
    division         VARCHAR,
    sex              VARCHAR,
    is_title         BOOLEAN NOT NULL DEFAULT FALSE,
    scheduled_rounds INTEGER,
    card_order       INTEGER,                -- 0 = main event, larger = earlier on the card
    fighter_a_id     VARCHAR NOT NULL,
    fighter_b_id     VARCHAR NOT NULL,
    status           VARCHAR NOT NULL,       -- 'scheduled' | 'completed' | 'cancelled' | 'past' (ESPN listing after the event)
    result_a         VARCHAR,                -- 'W' | 'L' | 'D' | 'NC' from fighter A's side
    winner_id        VARCHAR,
    method           VARCHAR,
    method_group     VARCHAR,                -- 'ko_tko' | 'sub' | 'dec' | 'dq' | 'nc' | 'other'
    details          VARCHAR,
    end_round        INTEGER,
    end_time_s       INTEGER,
    fight_seconds    INTEGER,                -- total elapsed fight time
    time_format      VARCHAR,
    referee          VARCHAR,
    replaces_bout_id VARCHAR,
    source           VARCHAR NOT NULL,
    first_seen_at    TIMESTAMP DEFAULT current_timestamp,
    last_seen_at     TIMESTAMP DEFAULT current_timestamp,
    updated_at       TIMESTAMP DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS round_stats (
    bout_id     VARCHAR NOT NULL,
    fighter_id  VARCHAR NOT NULL,
    round       INTEGER NOT NULL,
    kd          INTEGER,
    sig_l       INTEGER, sig_a     INTEGER,
    tot_l       INTEGER, tot_a     INTEGER,
    td_l        INTEGER, td_a      INTEGER,
    sub_att     INTEGER,
    rev         INTEGER,
    ctrl_s      INTEGER,
    head_l      INTEGER, head_a    INTEGER,
    body_l      INTEGER, body_a    INTEGER,
    leg_l       INTEGER, leg_a     INTEGER,
    dist_l      INTEGER, dist_a    INTEGER,
    clinch_l    INTEGER, clinch_a  INTEGER,
    ground_l    INTEGER, ground_a  INTEGER,
    PRIMARY KEY (bout_id, fighter_id, round)
);

-- Official judges' scorecards, per round (fight-canon-db: mmadecisions.com and ufc.com).
CREATE TABLE IF NOT EXISTS judge_scores (
    bout_id     VARCHAR NOT NULL,
    fighter_id  VARCHAR NOT NULL,
    round       INTEGER NOT NULL,
    judge       VARCHAR NOT NULL,
    score       INTEGER,                  -- after point deductions, as on the card
    deduction   INTEGER NOT NULL DEFAULT 0,
    source      VARCHAR,
    PRIMARY KEY (bout_id, fighter_id, round, judge)
);

CREATE TABLE IF NOT EXISTS odds (
    bout_id            VARCHAR NOT NULL,
    fighter_id         VARCHAR NOT NULL,
    open_american      INTEGER,
    close_low          INTEGER,
    close_high         INTEGER,
    implied_prob_close DOUBLE,               -- vig-free, from the midpoint of the closing range
    PRIMARY KEY (bout_id, fighter_id)
);

-- Every pro MMA result fight-canon-db has, all promotions (UFC included). Used only for the
-- all-promotion rating and pro record in fighter_snapshots; no stats, no events.
CREATE TABLE IF NOT EXISTS pro_fights (
    fight_id      VARCHAR PRIMARY KEY,
    date          DATE NOT NULL,
    promotion     VARCHAR,
    fighter_a_id  VARCHAR NOT NULL,          -- fighters.fighter_id, or "fc-fighter:<n>" if never in the UFC
    fighter_b_id  VARCHAR NOT NULL,
    result_a      VARCHAR NOT NULL,          -- 'W' | 'L' | 'D' (no contests are left out)
    is_finish     BOOLEAN NOT NULL DEFAULT FALSE
);

-- Names (every spelling the source has) and basic details of the fighters in pro_fights, so a
-- scheduled fighter with no UFC bout can be linked to their earlier fights. Not shown in the app.
CREATE TABLE IF NOT EXISTS pro_fighters (
    fighter_id  VARCHAR NOT NULL,            -- as in pro_fights
    name        VARCHAR NOT NULL,
    dob         DATE,
    height_cm   DOUBLE,
    reach_cm    DOUBLE,
    stance      VARCHAR,
    sex         VARCHAR,
    nationality VARCHAR,
    PRIMARY KEY (fighter_id, name)
);

CREATE TABLE IF NOT EXISTS card_changes (
    change_id    VARCHAR PRIMARY KEY,
    detected_at  TIMESTAMP NOT NULL,
    run_id       VARCHAR,
    event_id     VARCHAR,
    bout_id      VARCHAR,
    change_type  VARCHAR NOT NULL,
    summary      VARCHAR NOT NULL,
    old_value    VARCHAR,                    -- JSON
    new_value    VARCHAR                     -- JSON
);

CREATE TABLE IF NOT EXISTS scrape_runs (
    run_id          VARCHAR PRIMARY KEY,
    kind            VARCHAR NOT NULL,        -- 'backfill' | 'refresh' | 'build'
    started_at      TIMESTAMP NOT NULL,
    finished_at     TIMESTAMP,
    status          VARCHAR NOT NULL,        -- 'running' | 'ok' | 'failed'
    source          VARCHAR,
    source_version  VARCHAR,
    max_event_date  DATE,
    counts          VARCHAR,                 -- JSON
    error           VARCHAR
);

CREATE TABLE IF NOT EXISTS model_evals (
    model_name        VARCHAR NOT NULL,
    test_year         INTEGER NOT NULL,
    n                 INTEGER,
    brier             DOUBLE,
    log_loss          DOUBLE,
    accuracy          DOUBLE,
    brier_baseline    DOUBLE,
    brier_market      DOUBLE,              -- closing line, on bouts that have odds
    brier_model_on_market_rows DOUBLE,     -- our model, on the same bouts
    n_market          INTEGER,
    reliability       VARCHAR,               -- JSON list of {bin, mean_pred, mean_obs, n}
    created_at        TIMESTAMP DEFAULT current_timestamp,
    PRIMARY KEY (model_name, test_year)
);

-- Decision models' answers (fightdb.decisions, task M25): who wins, how and when, asked of each
-- model through OpenRouter in three variants. Kept across refreshes; never rebuilt. Probabilities
-- are the model's own (normalised), before any overconfidence correction.
CREATE TABLE IF NOT EXISTS decision_predictions (
    bout_id          VARCHAR NOT NULL,       -- the bout as stored when asked (an ESPN ID if upcoming)
    model            VARCHAR NOT NULL,       -- OpenRouter model ID, e.g. 'typesafe/jev-1.14'
    variant          VARCHAR NOT NULL,       -- 'anon' | 'named' | 'names_only'
    event_date       DATE NOT NULL,
    fighter_a_id     VARCHAR NOT NULL,       -- the fighter shown to the model as A
    fighter_b_id     VARCHAR NOT NULL,
    fighter_a_name   VARCHAR,
    fighter_b_name   VARCHAR,
    scheduled_rounds INTEGER NOT NULL,
    p_a              DOUBLE,                 -- chance A wins; NULL if the model refused
    method_probs     VARCHAR,                -- JSON {a_ko_tko, a_sub, a_dec, b_ko_tko, b_sub, b_dec}
    round_probs      VARCHAR,                -- JSON {r1, ..., rN, decision}
    market_p_a       DOUBLE,                 -- bookmakers' chance for A when asked, if known
    model_p_a        DOUBLE,                 -- fight-analyser's win model for A when asked
    input_tokens     INTEGER,
    cost             DOUBLE,                 -- USD, OpenRouter's usage.cost
    served_model     VARCHAR,                -- the dated model version that answered
    prompt_version   VARCHAR NOT NULL,
    origin           VARCHAR NOT NULL,       -- 'refresh' | 'backfill' | 'import'
    predicted_at     TIMESTAMP NOT NULL,     -- UTC
    PRIMARY KEY (bout_id, model, variant)
);

INSERT OR IGNORE INTO schema_version (version) VALUES (1);
