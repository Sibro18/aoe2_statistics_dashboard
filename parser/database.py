import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .models import Analysis, ReplayData

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "replays.db"
SCHEMA_SQL = Path(__file__).with_name("schema.sql").read_text()
ANALYSIS_VERSION = "1.3"


class MatchDatabase:
	def __init__(self, db_path: str | Path = DEFAULT_DB):
		self.db_path = Path(db_path)
		self.db_path.parent.mkdir(parents=True, exist_ok=True)
		with self.connect() as conn:
			if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
				conn.executescript(SCHEMA_SQL)
			elif conn.execute("PRAGMA user_version").fetchone()[0] != 3:
				raise ValueError(
					f"Incompatible database {db_path}. Choose a new --db or rebuild explicitly."
				)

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
		"""Return the match ID, or None for a skipped duplicate."""
		p = replay.target_player
		with self.connect() as conn:
			conn.execute("BEGIN IMMEDIATE")
			previous = conn.execute(
				"""
				SELECT m.id, m.player_id, p.aoe_user_id FROM matches m
				JOIN players p ON p.id=m.player_id
				WHERE m.match_uuid=? AND (p.aoe_user_id=? OR m.player_number=?)
			""",
				(replay.match_uuid, p.aoe_user_id, p.replay_slot),
			).fetchone()
			if previous:
				if previous["aoe_user_id"] != p.aoe_user_id:
					raise ValueError("Inconsistent player identity for existing replay")
				if not reanalyze:
					return None
				match_id = previous["id"]
				for table in (
					"apm",
					"farm_timings",
					"researches",
					"match_epochs",
					"villager_movement",
					"analysis_warnings",
				):
					conn.execute(f"DELETE FROM {table} WHERE match_id=?", (match_id,))
				conn.execute(
					"UPDATE matches SET analysis_version=? WHERE id=?", (ANALYSIS_VERSION, match_id)
				)
			else:
				match_id = self._insert_match(conn, replay)
			for table, rows in (
				("apm", [analysis.apm]),
				("farm_timings", analysis.farm_timings),
				("researches", analysis.researches),
				("match_epochs", analysis.epochs),
				("villager_movement", [analysis.movement]),
				("epoch_top_units", analysis.units),
			):
				if rows:
					# Only internal dataclass field names form the SQL identifiers.
					data = [asdict(row) for row in rows]
					names = ", ".join(data[0])
					values = ", ".join(":" + key for key in data[0])
					conn.executemany(
						f"INSERT INTO {table}(match_id,{names}) VALUES(:match_id,{values})",
						[dict(match_id=match_id, **row) for row in data],
					)
			conn.executemany(
				"INSERT INTO analysis_warnings(match_id,message) VALUES(?,?)",
				[(match_id, msg) for msg in dict.fromkeys(analysis.warnings)],
			)
			return match_id

	@staticmethod
	def _insert_match(conn, replay):
		p = replay.target_player
		player_id = conn.execute(
			"""
			INSERT INTO players(aoe_user_id,current_name) VALUES(?,?)
			ON CONFLICT(aoe_user_id) DO UPDATE SET current_name=excluded.current_name RETURNING id
		""",
			(p.aoe_user_id, p.name),
		).fetchone()[0]
		civ_id = conn.execute(
			"""
			INSERT INTO civs(civ_id,civ_name) VALUES(?,?)
			ON CONFLICT(civ_id) DO UPDATE SET civ_name=excluded.civ_name RETURNING id
		""",
			(p.civilization, p.civ_name),
		).fetchone()[0]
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
			INSERT INTO matches(match_uuid,file_name,played_at,duration_sec,duration_ms,player_id,
				player_number,color_number,map_id,civ_id,elo_start,winner,match_type,is_rated,game_build,analysis_version)
			VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
		""",
			(
				replay.match_uuid,
				replay.file_name,
				replay.played_at,
				replay.duration_sec,
				replay.duration_ms,
				player_id,
				p.replay_slot,
				p.color_number,
				map_id,
				civ_id,
				p.elo,
				p.winner,
				replay.match_type,
				replay.is_rated,
				replay.game_build,
				ANALYSIS_VERSION,
			),
		).lastrowid
