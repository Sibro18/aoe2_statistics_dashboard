BEGIN;
CREATE TABLE players (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	aoe_user_id INTEGER UNIQUE,
	current_name TEXT NOT NULL,
	last_seen_at TEXT NOT NULL,
	created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE profile_checks (
	aoe_user_id INTEGER PRIMARY KEY,
	last_checked_at TEXT NOT NULL
);

CREATE TABLE maps (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	map_id INTEGER UNIQUE,
	map_name TEXT NOT NULL,
	openness TEXT NOT NULL DEFAULT 'unknown'
		CHECK (openness IN ('open', 'semi-closed', 'closed', 'unknown')),
	water_type TEXT NOT NULL DEFAULT 'unknown'
		CHECK (water_type IN ('land', 'hybrid', 'water', 'unknown')),
	created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE civs (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	civ_id INTEGER UNIQUE,
	civ_name TEXT NOT NULL,
	created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE matches (
	id INTEGER PRIMARY KEY,
	match_uuid TEXT UNIQUE NOT NULL,
	file_name TEXT NOT NULL,
	played_at TEXT NOT NULL,
	duration_ms INTEGER NOT NULL CHECK(duration_ms > 0),
	duration_sec INTEGER GENERATED ALWAYS AS (duration_ms / 1000) STORED,
	map_id INTEGER REFERENCES maps(id) ON DELETE SET NULL,
	match_type TEXT NOT NULL CHECK(match_type IN ('1v1','team','undefined')),
	is_rated INTEGER NOT NULL CHECK(is_rated IN (0,1)),
	initial_age TEXT CHECK(initial_age IN ('dark','feudal','castle','imperial')),
	game_build INTEGER,
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE match_players (
	id INTEGER PRIMARY KEY,
	match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
	player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE RESTRICT,
	player_number INTEGER NOT NULL CHECK(player_number > 0),
	color_number INTEGER CHECK(color_number BETWEEN 1 AND 8),
	team_id INTEGER,
	civ_id INTEGER NOT NULL REFERENCES civs(id) ON DELETE RESTRICT,
	elo_start INTEGER,
	winner INTEGER CHECK(winner IN (0,1)),
	analysis_version TEXT NOT NULL,
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
	UNIQUE(match_id, player_id),
	UNIQUE(match_id, player_number)
);
CREATE INDEX player_history ON match_players(player_id, match_id);

CREATE TABLE apm (
	match_player_id INTEGER PRIMARY KEY REFERENCES match_players(id) ON DELETE CASCADE,
	apm_min INTEGER CHECK(apm_min >= 0),
	apm_max INTEGER CHECK(apm_max >= apm_min),
	apm_median REAL CHECK(apm_median BETWEEN apm_min AND apm_max),
	eapm_min INTEGER CHECK(eapm_min BETWEEN 0 AND apm_min),
	eapm_max INTEGER CHECK(eapm_max BETWEEN eapm_min AND apm_max),
	eapm_median REAL CHECK(eapm_median BETWEEN eapm_min AND eapm_max AND eapm_median <= apm_median),
	apm_efficiency REAL GENERATED ALWAYS AS (eapm_median / NULLIF(apm_median, 0)) STORED
		CHECK(apm_efficiency BETWEEN 0 AND 1),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE farm_timings (
	match_player_id INTEGER NOT NULL REFERENCES match_players(id) ON DELETE CASCADE,
	farm_no INTEGER NOT NULL CHECK(farm_no BETWEEN 1 AND 15),
	event_seq INTEGER NOT NULL CHECK(event_seq >= 0),
	issued_at_ms INTEGER NOT NULL CHECK(issued_at_ms >= 0),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY(match_player_id, farm_no),
	UNIQUE(match_player_id, event_seq)
);

CREATE TABLE researches (
	id INTEGER PRIMARY KEY,
	match_player_id INTEGER NOT NULL REFERENCES match_players(id) ON DELETE CASCADE,
	tech_id INTEGER NOT NULL,
	tech_name TEXT NOT NULL,
	category TEXT NOT NULL CHECK(category IN ('age','eco','military','other')),
	clicked_at_ms INTEGER CHECK(clicked_at_ms >= 0),
	started_at_ms INTEGER CHECK(started_at_ms >= coalesce(clicked_at_ms,0)),
	finished_at_ms INTEGER CHECK(finished_at_ms >= coalesce(started_at_ms,clicked_at_ms,0)),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Standard technologies are unique when a finish is recorded. Treason can repeat.
CREATE UNIQUE INDEX one_completed_research ON researches(match_player_id, tech_id)
	WHERE finished_at_ms IS NOT NULL AND tech_id <> 408;
CREATE INDEX research_by_tech ON researches(match_player_id, tech_id, clicked_at_ms);

CREATE TABLE epoch_top_units (
	match_player_id INTEGER NOT NULL REFERENCES match_players(id) ON DELETE CASCADE,
	epoch_name TEXT NOT NULL CHECK(epoch_name IN ('dark','feudal','castle','imperial')),
	rank INTEGER NOT NULL CHECK(rank IN (1,2,3)),
	unit_id INTEGER NOT NULL,
	unit_name TEXT NOT NULL,
	PRIMARY KEY(match_player_id,epoch_name,rank),
	UNIQUE(match_player_id,epoch_name,unit_id)
);

PRAGMA user_version = 8;
COMMIT;
