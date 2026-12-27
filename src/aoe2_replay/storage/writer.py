import os
import sqlite3
import shlex
import tempfile
from functools import lru_cache
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from aoe2_replay.parser import Analysis, ReplayData

DEFAULT_DB = (
	Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
	/ "aoe2-replay"
	/ "replays.db"
)
SCHEMA_SQL = Path(__file__).with_name("schema.sql").read_text()
ANALYSIS_VERSION = "1.11"

class SchemaUpgradeRequired(ValueError):
	"""An existing schema 7 library needs an explicit upgrade before writes."""


class MatchDatabase:
	@staticmethod
	@lru_cache(maxsize=1)
	def _expected_schema():
		mem = sqlite3.connect(":memory:")
		try:
			mem.executescript(SCHEMA_SQL)
			return {r[0]: tuple(tuple(c) for c in mem.execute(f"PRAGMA table_xinfo({r[0]})"))
					for r in mem.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
		finally:
			mem.close()

	@classmethod
	def _validate_schema(cls, conn, version):
		expected = cls._expected_schema()
		if version == 7:
			expected = {name: columns for name, columns in expected.items() if name != "profile_checks"}
		actual = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
		if not set(expected) <= actual:
			raise ValueError(f"Schema {version} database is missing tables")
		for table, want in expected.items():
			got = tuple(tuple(c) for c in conn.execute(f"PRAGMA table_xinfo({table})"))
			if got != want:
				raise ValueError(f"Schema {version} database has invalid {table} columns")
		if version == 7 and "profile_checks" in actual:
			raise ValueError("Schema 7 database unexpectedly has profile_checks")

	def __init__(self, db_path: str | Path = DEFAULT_DB):
		self.db_path = Path(db_path)
		self.db_path.parent.mkdir(parents=True, exist_ok=True)
		with self.connect() as conn:
			has_tables = conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table','view')").fetchone()
			version = conn.execute("PRAGMA user_version").fetchone()[0]
			if not has_tables and version == 0:
				conn.executescript(SCHEMA_SQL)
			elif version == 7:
				raise SchemaUpgradeRequired(
					f"Schema 7 database {db_path} is read-only. Run aoe2-replay --upgrade-db --db {shlex.quote(str(db_path))} to enable imports."
				)
			elif version != 8:
				raise ValueError(
					f"Incompatible database {db_path}. Choose a new --db or upgrade explicitly."
				)
			else:
				self._validate_schema(conn, 8)

	def record_profile_check(self, profile_id: int, checked_at: datetime) -> str:
		if isinstance(profile_id, bool) or not isinstance(profile_id, int) or not 1 <= profile_id <= 2**63 - 1:
			raise ValueError("Profile ID must be a positive integer")
		if checked_at.tzinfo is None or checked_at.utcoffset() is None:
			raise ValueError("Profile check time must include a timezone")
		value = checked_at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
		with self.connect() as conn:
			conn.execute("""INSERT INTO profile_checks(aoe_user_id,last_checked_at) VALUES (?,?)
				ON CONFLICT(aoe_user_id) DO UPDATE SET last_checked_at=
				CASE WHEN excluded.last_checked_at > profile_checks.last_checked_at
				THEN excluded.last_checked_at ELSE profile_checks.last_checked_at END""",
				(profile_id, value))
			return conn.execute("SELECT last_checked_at FROM profile_checks WHERE aoe_user_id=?",
				(profile_id,)).fetchone()[0]

	@classmethod
	def upgrade_database(cls, path: str | Path) -> Path | None:
		path = Path(path).expanduser().resolve()
		if not path.is_file():
			raise FileNotFoundError(f"Database does not exist: {path}")
		with closing(sqlite3.connect(path, isolation_level=None)) as conn:
			conn.execute("BEGIN IMMEDIATE")
			version = conn.execute("PRAGMA user_version").fetchone()[0]
			if version == 8:
				cls._validate_schema(conn, 8)
				conn.rollback()
				return None
			if version != 7:
				raise ValueError(f"Cannot upgrade schema {version}; expected schema 7")
			cls._validate_schema(conn, 7)
			# mkstemp atomically reserves a private sibling, so concurrent upgrades
			# cannot overwrite a backup or each other's temporary file.
			fd, backup_name = tempfile.mkstemp(prefix=path.name + ".schema7.", suffix=".db", dir=path.parent)
			os.close(fd)
			backup = Path(backup_name)
			try:
				try:
					with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(backup)) as target:
						source.backup(target)
				except Exception:
					backup.unlink(missing_ok=True)
					raise
				conn.execute("CREATE TABLE profile_checks(aoe_user_id INTEGER PRIMARY KEY, last_checked_at TEXT NOT NULL)")
				conn.execute("PRAGMA user_version=8")
				conn.commit()
			except Exception:
				conn.rollback()
				# Keep the backup for recovery and inspection.
				raise
		return backup

	@contextmanager
	def connect(self):
		conn = sqlite3.connect(self.db_path)
		try:
			conn.row_factory = sqlite3.Row
			conn.execute("PRAGMA foreign_keys=ON")
			with conn:
				yield conn
		finally:
			conn.close()

	def save_parsed_match(
		self, replay: ReplayData, analysis: Analysis, *, reanalyze=False
	) -> int | None:
		"""Save one perspective without replacing any other participant."""
		return self.save_participants([(replay, analysis)], reanalyze=reanalyze)

	def save_participants(
		self, results: list[tuple[ReplayData, Analysis]], *, reanalyze=False
	) -> int | None:
		"""Commit one game atomically. Return None if every participant was already present."""
		if not results:
			raise ValueError("No participants to save")
		first = results[0][0]
		slots = {r.target_player.replay_slot for r, _ in results}
		if len(slots) != len(results) or any(
			r.match_uuid != first.match_uuid or r.duration_ms != first.duration_ms
			for r, _ in results
		):
			raise ValueError("Expected distinct participant slots from one game")
		with self.connect() as conn:
			conn.execute("BEGIN IMMEDIATE")
			match = conn.execute(
				"SELECT id,duration_ms,played_at FROM matches WHERE match_uuid=?",
				(first.match_uuid,),
			).fetchone()
			if match and match["duration_ms"] != first.duration_ms:
				raise ValueError("Existing game has a different duration")
			mid = match["id"] if match else self._insert_match(conn, first)
			played_at = match["played_at"] if match else first.played_at
			changed = False
			for replay, analysis in results:
				p = replay.target_player
				existing = conn.execute(
					"""
					SELECT mp.id, mp.player_number, p.aoe_user_id, c.civ_id
					FROM match_players mp
					JOIN players p ON p.id=mp.player_id
					JOIN civs c ON c.id=mp.civ_id
					WHERE mp.match_id=? AND (p.aoe_user_id=? OR mp.player_number=?)
				""",
					(mid, p.aoe_user_id, p.replay_slot),
				).fetchone()
				if existing:
					if (
						existing["aoe_user_id"] != p.aoe_user_id
						or existing["player_number"] != p.replay_slot
					):
						raise ValueError("Inconsistent player identity for existing replay")
					if not reanalyze:
						if existing["civ_id"] != p.civilization:
							raise ValueError(
								"Inconsistent civilization for existing replay participant"
							)
						continue
					pid = existing["id"]
					for table in (
						"apm",
						"farm_timings",
						"researches",
						"epoch_top_units",
					):
						conn.execute(f"DELETE FROM {table} WHERE match_player_id=?", (pid,))
					conn.execute(
						"""UPDATE match_players SET analysis_version=?, elo_start=?, winner=?,
						color_number=?,team_id=?,civ_id=? WHERE id=?""",
						(
							ANALYSIS_VERSION,
							p.elo,
							p.winner,
							p.color_number,
							p.team_id,
							self._civ_id(conn, p),
							pid,
						),
					)
				else:
					pid = self._insert_participant(conn, mid, p, played_at)
				self._save_metrics(conn, pid, analysis)
				changed = True
			return mid if changed else None

	@staticmethod
	def _save_metrics(conn, pid, analysis):
		for table, rows in (
			("apm", [analysis.apm]),
			("farm_timings", analysis.farm_timings),
			("researches", analysis.researches),
			("epoch_top_units", analysis.units),
		):
			if not rows:
				continue
			# Identifiers come from internal dataclasses, all replay values are bound.
			data = [asdict(row) for row in rows]
			if table == "researches":
				for item in data:
					for key in (
						"event_seq",
						"building_id",
						"building_type",
						"status",
						"timing_source",
					):
						item.pop(key)
			names = ", ".join(data[0])
			values = ", ".join(":" + key for key in data[0])
			conn.executemany(
				f"INSERT INTO {table}(match_player_id,{names}) VALUES(:match_player_id,{values})",
				[dict(match_player_id=pid, **row) for row in data],
			)

	def match_id_for_uuid(self, match_uuid: str) -> int | None:
		with self.connect() as conn:
			row = conn.execute(
				"SELECT id FROM matches WHERE match_uuid=?", (match_uuid,)
			).fetchone()
		return row[0] if row else None

	def match_summary(self, match_id: int) -> dict:
		with self.connect() as conn:
			match = conn.execute(
				"""SELECT m.match_uuid, m.played_at, m.duration_ms, ma.map_name
				FROM matches m
				LEFT JOIN maps ma ON ma.id=m.map_id
				WHERE m.id=?""",
				(match_id,),
			).fetchone()
			if match is None:
				return {}
			roster = conn.execute(
				"""SELECT p.current_name, c.civ_name, mp.winner, a.apm_median,
					f.issued_at_ms AS first_farm_ms
				FROM match_players mp
				JOIN players p ON p.id=mp.player_id
				LEFT JOIN civs c ON c.id=mp.civ_id
				LEFT JOIN apm a ON a.match_player_id=mp.id
				LEFT JOIN farm_timings f ON f.match_player_id=mp.id AND f.farm_no=1
				WHERE mp.match_id=?
				ORDER BY mp.player_number""",
				(match_id,),
			).fetchall()
		return {
			"match_uuid": match["match_uuid"],
			"played_at": match["played_at"],
			"duration_ms": match["duration_ms"],
			"map_name": match["map_name"],
			"roster": [dict(row) for row in roster],
		}

	def participant_names(self, match_id: int) -> dict[int, str]:
		"""Resolve the current display names by replay slot for this game."""
		with self.connect() as conn:
			return dict(
				conn.execute(
					"""SELECT mp.player_number, p.current_name
				FROM match_players mp JOIN players p ON p.id=mp.player_id
				WHERE mp.match_id=?""",
					(match_id,),
				)
			)

	@staticmethod
	def _insert_participant(conn, mid, p, played_at):
		# Replay timestamps are normalized to UTC ISO 8601 by the loader.
		player_id = conn.execute(
			"""
			INSERT INTO players(aoe_user_id,current_name,last_seen_at) VALUES(?,?,?)
			ON CONFLICT(aoe_user_id) DO UPDATE SET
				current_name=CASE WHEN excluded.last_seen_at > players.last_seen_at
					THEN excluded.current_name ELSE players.current_name END,
				last_seen_at=max(players.last_seen_at, excluded.last_seen_at)
			RETURNING id
		""",
			(p.aoe_user_id, p.name, played_at),
		).fetchone()[0]
		civ_id = MatchDatabase._civ_id(conn, p)
		return conn.execute(
			"""
			INSERT INTO match_players(match_id,player_id,player_number,color_number,
				team_id,civ_id,elo_start,winner,analysis_version)
			VALUES(?,?,?,?,?,?,?,?,?)
		""",
			(
				mid,
				player_id,
				p.replay_slot,
				p.color_number,
				p.team_id,
				civ_id,
				p.elo,
				p.winner,
				ANALYSIS_VERSION,
			),
		).lastrowid

	@staticmethod
	def _civ_id(conn, p):
		return conn.execute(
			"""
			INSERT INTO civs(civ_id,civ_name) VALUES(?,?)
			ON CONFLICT(civ_id) DO UPDATE SET civ_name=excluded.civ_name RETURNING id
		""",
			(p.civilization, p.civ_name),
		).fetchone()[0]

	@staticmethod
	def _insert_match(conn, replay):
		map_id = None
		if replay.game_map_id is not None:
			map_id = conn.execute(
				"""
				INSERT INTO maps(map_id,map_name,openness,water_type) VALUES(?,?,?,?)
				ON CONFLICT(map_id) DO UPDATE SET map_name=excluded.map_name,
				openness=excluded.openness, water_type=excluded.water_type RETURNING id
			""",
				(replay.game_map_id, replay.map_name, replay.map_openness, replay.map_water_type),
			).fetchone()[0]
		return conn.execute(
			"""
			INSERT INTO matches(match_uuid,file_name,played_at,duration_ms,map_id,match_type,
				is_rated,initial_age,game_build) VALUES(?,?,?,?,?,?,?,?,?)
		""",
			(
				replay.match_uuid,
				replay.file_name,
				replay.played_at,
				replay.duration_ms,
				map_id,
				replay.match_type,
				replay.is_rated,
				replay.initial_age,
				replay.game_build,
			),
		).lastrowid
