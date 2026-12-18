BEGIN;
CREATE TABLE players (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	aoe_user_id INTEGER UNIQUE,
	current_name TEXT NOT NULL,
	created_at TEXT NOT NULL DEFAULT (datetime('now'))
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
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	match_uuid TEXT NOT NULL,
	file_name TEXT NOT NULL,
	played_at TEXT NOT NULL,
	duration_sec INTEGER NOT NULL,
	player_id INTEGER NOT NULL,
	map_id INTEGER,
	civ_id INTEGER NOT NULL,
	elo_start INTEGER,
	winner INTEGER CHECK(winner IN (0,1)),
	match_type TEXT NOT NULL DEFAULT 'undefined'
		CHECK (match_type IN ('1v1', 'team', 'undefined')),
	is_rated INTEGER NOT NULL DEFAULT 0,
	duration_ms INTEGER NOT NULL CHECK(duration_ms > 0 AND duration_sec = duration_ms / 1000),
	analysis_version TEXT NOT NULL,
	game_build INTEGER,
	player_number INTEGER NOT NULL,
	color_number INTEGER CHECK(color_number BETWEEN 1 AND 8),
	created_at TEXT NOT NULL DEFAULT (datetime('now')),
	UNIQUE(match_uuid, player_number),
	UNIQUE(match_uuid, player_id),
	FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE,
	FOREIGN KEY (map_id) REFERENCES maps(id) ON DELETE SET NULL,
	FOREIGN KEY (civ_id) REFERENCES civs(id) ON DELETE RESTRICT
);


CREATE TABLE apm (
	match_id INTEGER PRIMARY KEY REFERENCES matches(id) ON DELETE CASCADE,
	apm_min INTEGER CHECK(apm_min >= 0),
	apm_max INTEGER CHECK(apm_max >= apm_min),
	apm_median REAL CHECK(apm_median BETWEEN apm_min AND apm_max),
	eapm_min INTEGER CHECK(eapm_min BETWEEN 0 AND apm_min),
	eapm_max INTEGER CHECK(eapm_max BETWEEN eapm_min AND apm_max),
	eapm_median REAL CHECK(eapm_median BETWEEN eapm_min AND eapm_max AND eapm_median <= apm_median),
	apm_efficiency REAL CHECK(apm_efficiency BETWEEN 0 AND 1),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE farm_timings (
	match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
	farm_no INTEGER NOT NULL CHECK(farm_no BETWEEN 1 AND 15),
	event_seq INTEGER NOT NULL CHECK(event_seq >= 0),
	issued_at_ms INTEGER NOT NULL CHECK(issued_at_ms >= 0),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY(match_id, farm_no),
	UNIQUE(match_id, event_seq)
);

CREATE TABLE researches (
	match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
	event_seq INTEGER NOT NULL CHECK(event_seq >= 0),
	tech_id INTEGER NOT NULL,
	tech_name TEXT NOT NULL,
	category TEXT NOT NULL CHECK(category IN ('age','eco','military','other')),
	building_id INTEGER,
	clicked_at_ms INTEGER CHECK(clicked_at_ms >= 0),
	finished_at_ms INTEGER CHECK(finished_at_ms >= coalesce(clicked_at_ms,0)),
	outcome TEXT NOT NULL CHECK(outcome IN ('observed','estimated','cancelled','unresolved')),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY(match_id, event_seq),
	CHECK(category != 'age' OR outcome != 'estimated'),
	CHECK((outcome IN ('observed','estimated')) = (finished_at_ms IS NOT NULL))
);
CREATE INDEX research_by_tech ON researches(match_id, tech_id, clicked_at_ms);

CREATE TABLE villager_movement (
	match_id INTEGER PRIMARY KEY REFERENCES matches(id) ON DELETE CASCADE,
	method TEXT NOT NULL,
	tracked_villagers INTEGER NOT NULL CHECK(tracked_villagers >= 0),
	segment_count INTEGER NOT NULL CHECK(segment_count >= 0),
	used_base_speed INTEGER NOT NULL CHECK(used_base_speed IN (0,1)),
	estimated_walk_sec REAL CHECK(estimated_walk_sec >= 0),
	measured_walk_sec REAL CHECK(measured_walk_sec >= 0),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE match_epochs (
	match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
	epoch_name TEXT NOT NULL CHECK(epoch_name IN ('dark','feudal','castle','imperial')),
	start_ms INTEGER NOT NULL CHECK(start_ms >= 0),
	end_ms INTEGER NOT NULL CHECK(end_ms > start_ms),
	start_source TEXT NOT NULL CHECK(start_source IN ('initial','observed')),
	military_actions INTEGER CHECK(military_actions >= 0),
	eco_actions INTEGER CHECK(eco_actions >= 0),
	other_actions INTEGER CHECK(other_actions >= 0),
	is_intensive INTEGER CHECK(is_intensive IN (0,1)),
	created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY(match_id,epoch_name)
);

CREATE TABLE epoch_top_units (
	match_id INTEGER NOT NULL,
	epoch_name TEXT NOT NULL CHECK(epoch_name IN ('feudal','castle','imperial')),
	rank INTEGER NOT NULL CHECK(rank IN (1,2,3)),
	unit_id INTEGER NOT NULL,
	unit_name TEXT NOT NULL,
	PRIMARY KEY(match_id,epoch_name,rank),
	UNIQUE(match_id,epoch_name,unit_id),
	FOREIGN KEY(match_id,epoch_name) REFERENCES match_epochs(match_id,epoch_name) ON DELETE CASCADE
);

CREATE TABLE analysis_warnings (
	match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
	message TEXT NOT NULL,
	PRIMARY KEY(match_id,message)
);
PRAGMA user_version = 3;
COMMIT;
