import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aoe2_replay.cli.main import import_path
from aoe2_replay.application.ingestion import AnomalousReplayError, validate_analysis
from aoe2_replay.replay.analyzers import analyze, analyze_apm, farm_timings, repeated
from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.replay.loader import (
	UnsupportedReplay,
	_partition_events,
	_duel_ratings,
	load_replay,
	extract_events,
	load_replay_for_player,
	select_player,
)
from aoe2_replay.replay.models import (
	Analysis,
	Apm,
	Epoch,
	FarmTiming,
	GameEvent,
	PlayerInfo,
	ReplayData,
	Research,
)
from aoe2_replay.replay.research import age_intervals, research_attempts

SAMPLE = Path(__file__).resolve().parents[1] / "replays" / "4.aoe2record"


class AgeSanityTests(unittest.TestCase):
	def replay(self, duration=780000):
		return ReplayData("id", "file.aoe2record", "2026-01-01", duration,
			PlayerInfo("P", 1, 1, "Britons"), [], initial_age="dark")

	def test_stale_age_ignored_but_later_russian_and_fast_ages_kept_by_slot(self):
		ops = [
			{"Sync": {"time_increment": 104}},
			{"Chat": {"text": '{"player":1,"message":"<player_id,1,0> advanced to the Feudal Age."}'}},
			{"Sync": {"time_increment": 59900}},
			{"Chat": {"text": '{"player":2,"message":"Игрок <player_id,2,0> перешел в новую эпоху: Феодальная эпоха."}'}},
			{"Sync": {"time_increment": 100000}},
			{"Chat": {"text": '{"player":1,"message":"<player_id,1,0> advanced to the Castle Age."}'}},
			{"PostGame": {"blocks": []}},
		]
		streams, _, _ = _partition_events(ops, {1, 2}, "dark")
		self.assertEqual([(e.time_ms, e.payload["age"]) for e in streams[1]], [(160004, "castle")])
		self.assertEqual([(e.time_ms, e.payload["age"]) for e in streams[2]], [(60004, "feudal")])

	def test_exact_minute_boundary_and_non_dark_messages(self):
		message = '{"player":1,"message":"<player_id,1,0> advanced to the Feudal Age."}'
		for age, expected in (("dark", [60000]), ("feudal", [104, 60000])):
			ops = [{"Sync": {"time_increment": 104}}, {"Chat": {"text": message}},
				{"Sync": {"time_increment": 59896}}, {"Chat": {"text": message}},
				{"PostGame": {"blocks": []}}]
			streams, _, _ = _partition_events(ops, {1}, age)
			self.assertEqual([e.time_ms for e in streams[1]], expected)

	def test_observed_simplified_chinese_age_messages(self):
		ops = [{"Sync": {"time_increment": 60000}}]
		for age in ("封建", "城堡", "帝王"):
			ops.append({"Chat": {"text": json.dumps({"player": 2,
				"message": f"<player_id,2,0>升级至{age}时代。"}, ensure_ascii=False)}})
			ops.append({"Sync": {"time_increment": 60000}})
		ops.append({"PostGame": {"blocks": []}})
		streams, _, _ = _partition_events(ops, {2}, "dark")
		self.assertEqual([e.payload["age"] for e in streams[2]], ["feudal", "castle", "imperial"])

	def test_chinese_age_message_with_mismatched_player_is_ignored(self):
		ops = [{"Sync": {"time_increment": 60000}},
			{"Chat": {"text": '{"player":1,"message":"<player_id,2,0>升级至封建时代。"}' }},
			{"PostGame": {"blocks": []}}]
		streams, _, _ = _partition_events(ops, {1, 2}, "dark")
		self.assertEqual(streams[1], [])
		self.assertEqual(streams[2], [])

	def test_slot_mismatch_is_ignored(self):
		ops = [{"Sync": {"time_increment": 60000}},
			{"Chat": {"text": '{"player":1,"message":"<player_id,2,0> advanced to the Feudal Age."}'}},
			{"PostGame": {"blocks": []}}]
		streams, _, _ = _partition_events(ops, {1, 2}, "dark")
		self.assertEqual(streams[1], [])
		self.assertEqual(streams[2], [])

	def test_chain_rejects_missing_predecessor_and_allows_unfinished_imperial(self):
		replay = self.replay()
		analysis = Analysis(Apm(apm_median=2), researches=[Research(None, 102, "Castle Age", "age", finished_at_ms=700000)])
		with self.assertRaisesRegex(AnomalousReplayError, "without Feudal"):
			validate_analysis(replay, analysis)
		analysis.researches = [Research(None, 101, "Feudal Age", "age", finished_at_ms=500000), Research(None, 102, "Castle Age", "age", finished_at_ms=700000)]
		validate_analysis(replay, analysis)
		analysis.researches.append(Research(None, 103, "Imperial Age", "age", finished_at_ms=600000))
		with self.assertRaisesRegex(AnomalousReplayError, "chronological"):
			validate_analysis(replay, analysis)
		analysis.apm.apm_median = None
		analysis.researches.pop()
		with self.assertRaisesRegex(AnomalousReplayError, "APM median"):
			validate_analysis(replay, analysis)

	def test_short_match_boundary_does_not_import(self):
		with tempfile.TemporaryDirectory() as tmp:
			path = Path(tmp) / "short.aoe2record"
			path.write_bytes(b"mock")
			chapter = {"zheader": {"replay": {"world_time": 0}, "game_settings": {
				"players": [{"player_type": 2, "civ_id": 1, "player_number": 1,
					"profile_id": 1, "name": "P", "resolved_team_id": 2}],
				"starting_age_id": 2, "timestamp": 0}}, "operations": [{"PostGame": {"blocks": []}}]}
			for duration, accepted in ((779999, False), (780000, True)):
				with patch("aoe2_replay.replay.loader.aoe2rec_py.parse_rec", return_value={"chapters": [chapter]}), \
					patch("aoe2_replay.replay.loader._partition_events", return_value=({1: []}, duration, set())):
					if accepted:
						self.assertEqual(load_replay(path)[0].duration_ms, duration)
					else:
						with self.assertRaisesRegex(UnsupportedReplay, "shorter than 13 minutes"):
							load_replay(path)
						with redirect_stdout(io.StringIO()):
							import_path(path, None, Path(tmp) / "short.db")
					with MatchDatabase(Path(tmp) / "short.db").connect() as conn:
						self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 0)
						self.assertFalse((Path(tmp) / "bad_replays.log").exists())

	def test_bad_chain_is_logged_and_atomic_but_unfinished_progression_imports(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			file = root / "broken.aoe2record"
			file.write_bytes(b"mock")
			players = [PlayerInfo("P1", 1, 1, "Britons"), PlayerInfo("P2", 2, 1, "Britons")]
			perspectives = [ReplayData("broken", file.name, "2026-01-01", 780000, p, [], all_players=players) for p in players]
			valid = Analysis(Apm(apm_median=2), researches=[Research(None, 101, "Feudal Age", "age", finished_at_ms=400000), Research(None, 102, "Castle Age", "age", finished_at_ms=700000)])
			broken = Analysis(Apm(apm_median=2), researches=[Research(None, 102, "Castle Age", "age", finished_at_ms=700000)])
			with patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), patch("aoe2_replay.application.ingestion.analyze", side_effect=[valid, broken]), redirect_stdout(io.StringIO()):
				self.assertEqual(import_path(file, None, root / "bad.db"), 0)
			with MatchDatabase(root / "bad.db").connect() as conn:
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 0)
			self.assertIn("broken.aoe2record", (root / "bad_replays.log").read_text())
			self.assertIn("slot 2 (P2)", (root / "bad_replays.log").read_text())

			file = root / "unfinished.aoe2record"
			file.write_bytes(b"mock")
			perspectives = [ReplayData("unfinished", file.name, "2026-01-01", 780000, p, [], all_players=players) for p in players]
			unfinished = Analysis(Apm(apm_median=2), researches=[Research(None, 101, "Feudal Age", "age", finished_at_ms=400000), Research(None, 102, "Castle Age", "age", finished_at_ms=700000), Research(None, 103, "Imperial Age", "age")])
			with patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives), patch("aoe2_replay.application.ingestion.analyze", return_value=unfinished), redirect_stdout(io.StringIO()):
				self.assertEqual(import_path(file, None, root / "good.db"), 0)
			with MatchDatabase(root / "good.db").connect() as conn:
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)


def event(ms, command, seq=0, **payload):
	if command == "Build" and payload.get("building_id") == 50:
		payload.setdefault("x", float(seq * 4))
		payload.setdefault("y", 0.0)
	return GameEvent(time_ms=ms, cmd_type=command, payload=payload, seq=seq)


class DatabaseCase(unittest.TestCase):
	def setUp(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.path = Path(tmp.name) / "test.db"


@unittest.skipUnless(SAMPLE.exists(), "Local replay 4.aoe2record missing")
class ReplayTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.replay = load_replay_for_player(SAMPLE, " Sibro ")

	def test_apm_and_farms(self):
		a = analyze_apm(self.replay)
		self.assertEqual(
			a,
			Apm(26, 93, 60, 26, 91, 57),
		)
		farms = farm_timings(self.replay)
		self.assertEqual(len(farms), 15)
		self.assertEqual(
			[farms[i].issued_at_ms for i in (0, 2, 3, 14)], [665535, 666757, 700271, 922077]
		)

	def test_research(self):
		rows = research_attempts(self.replay)
		self.assertEqual(len(rows), 26)
		by_id = {r.tech_id: r for r in rows}
		self.assertEqual((by_id[101].clicked_at_ms, by_id[101].finished_at_ms), (430716, 560508))
		self.assertEqual((by_id[102].clicked_at_ms, by_id[102].finished_at_ms), (1040910, 1200693))
		self.assertEqual((by_id[22].clicked_at_ms, by_id[22].finished_at_ms), (399243, 424243))
		self.assertEqual([r.timing_source for r in rows if r.tech_id == 101], ["observed"])
		self.assertEqual(
			[r.tech_name for r in rows if r.tech_id in (197, 215, 429, 96)],
			["Pikeman", "Squires", "Halberdier", "Capped Ram"],
		)
		self.assertEqual(
			[x.start_ms for x in age_intervals(self.replay, rows)],
			[0, 560508, 1200693, 2289955],
		)

	def test_sample_input(self):
		r = self.replay
		self.assertEqual(r.duration_ms, 2631447)
		self.assertEqual(r.target_player.name, "Sibro")
		self.assertEqual((r.target_player.replay_slot, r.target_player.color_number), (1, 6))
		self.assertEqual(
			[e.time_ms for e in r.events if e.cmd_type == "SystemAge"], [560508, 1200693, 2289955]
		)
		self.assertEqual(sum(e.cmd_type == "Research" for e in r.events), 24)
		self.assertEqual(
			sum(e.cmd_type != "SystemAge" and e.time_ms < 2580000 for e in r.events), 2612
		)


class InputTests(unittest.TestCase):
	def test_duel_rating_evidence(self):
		board = {
			"players": [
				{"player_number": 0, "elo": 1500},
				{"player_number": 0, "elo": 1600},
				{"player_number": 1, "elo": 1550},
				{"player_number": 2, "elo": None},
				{"elo": 1400},
			]
		}
		boards = [board]
		postgame = {"blocks": [{"Leaderboards": {"leaderboards": boards}}]}
		self.assertEqual(_duel_ratings(postgame), {2: 1550})
		boards.append(board)
		self.assertEqual(_duel_ratings(postgame), {})

	def test_identity(self):
		players = [PlayerInfo(" A", 1, 1, "Britons"), PlayerInfo("a", 2, 1, "Britons")]
		for name in ("a", "missing"):
			with self.assertRaises(ValueError):
				select_player(players, name)

	def test_time_and_source(self):
		def action(name):
			return {"Action": {"world_time": 10, "action_data": {name: {"player_id": 1}}}}

		ops = [
			{"Sync": {"time_increment": 10}},
			action("Move"),
			action("Interact"),
			{"Sync": {"time_increment": 100}},
			{"PostGame": {}},
		]
		events, duration, _ = extract_events(ops, 1)
		self.assertEqual(duration, 110)
		self.assertEqual([(e.seq, e.cmd_type) for e in events], [(1, "Move"), (2, "Interact")])
		with self.assertRaises(UnsupportedReplay):
			extract_events(ops[:-1], 1)

	def test_unavailable(self):
		result = Analysis(
			Apm(),
			researches=[Research(0, 101, "Feudal Age", "age")],
			epochs=[Epoch("dark", 0, 1000, "initial")],
		)
		self.assertEqual(result.farm_timings, [])
		self.assertFalse(hasattr(result, "movement"))
		self.assertIsNone(result.researches[0].finished_at_ms)
		self.assertFalse(hasattr(result, "activity"))


class SchemaTests(DatabaseCase):
	def test_release_schema(self):
		with MatchDatabase(self.path).connect() as conn:

			def columns(table):
				return {r["name"] for r in conn.execute(f"PRAGMA table_xinfo({table})")}

			self.assertEqual(
				columns("apm"),
				{
					"match_player_id",
					"apm_min",
					"apm_max",
					"apm_median",
					"eapm_min",
					"eapm_max",
					"eapm_median",
					"apm_efficiency",
					"created_at",
				},
			)
			self.assertEqual(
				columns("epoch_top_units"),
				{"match_player_id", "rank", "unit_id", "unit_name", "epoch_name"},
			)
			self.assertFalse(columns("epoch_unit_counts"))
			self.assertFalse({"cancelled_at_ms", "repeat_of_seq"} & columns("researches"))
			self.assertFalse(columns("match_epochs"))
			self.assertFalse(columns("analysis_warnings"))
			self.assertFalse({"current_name", "player_name"} & columns("match_players"))
			self.assertTrue({"current_name", "last_seen_at"} <= columns("players"))
			self.assertFalse(columns("villager_movement"))
			self.assertFalse(
				{"player_id", "civ_id", "winner", "elo_start", "player_number"} & columns("matches")
			)
			self.assertTrue(
				{
					"match_id",
					"player_id",
					"civ_id",
					"winner",
					"elo_start",
					"team_id",
					"player_number",
				}
				<= columns("match_players")
			)
			self.assertEqual(
				columns("researches"),
				{
					"id",
					"match_player_id",
					"tech_id",
					"tech_name",
					"category",
					"clicked_at_ms",
					"started_at_ms",
					"finished_at_ms",
					"created_at",
				},
			)

	def test_constraints(self):
		MatchDatabase(self.path)
		with MatchDatabase(self.path).connect() as conn:
			conn.execute("INSERT INTO players(current_name,last_seen_at) VALUES ('A','2026-01-01')")
			conn.execute("INSERT INTO civs(civ_name) VALUES ('B')")
			conn.execute("""INSERT INTO matches(match_uuid,file_name,played_at,duration_ms,match_type,is_rated)
				VALUES ('x','f','t',3000,'1v1',1)""")
			conn.execute("""INSERT INTO match_players(match_id,player_id,civ_id,analysis_version,player_number)
				VALUES(1,1,1,'v',1)""")
			sql = "INSERT INTO farm_timings(match_player_id,farm_no,event_seq,issued_at_ms) VALUES(?,?,?,500)"
			conn.execute(sql, (1, 1, 1))
			for row in [(1, 0, 2), (1, 16, 2), (1, 1, 2), (2, 2, 2)]:
				with self.assertRaises(sqlite3.IntegrityError):
					conn.execute(sql, row)
			with self.assertRaises(sqlite3.IntegrityError):
				conn.execute("""INSERT INTO epoch_top_units(match_player_id,epoch_name,rank,unit_id,unit_name)
					VALUES(2,'castle',1,4,'Archer')""")

	def test_incompatible(self):
		with sqlite3.connect(self.path) as conn:
			conn.execute("CREATE TABLE old_data(value)")
		conn.close()
		before = self.path.read_bytes()
		with self.assertRaisesRegex(ValueError, "Incompatible"):
			MatchDatabase(self.path)
		self.assertEqual(self.path.read_bytes(), before)


def replay(*events, duration=120000):
	return ReplayData(
		"uuid", "game", "2026-01-01", duration, PlayerInfo("A", 1, 1, "Britons", 123), list(events)
	)


class MetricTests(unittest.TestCase):
	def test_minutes(self):
		self.assertEqual(analyze_apm(replay(duration=59999)), Apm())
		self.assertIsNone(analyze_apm(replay()).apm_efficiency)
		commands = [event(60000 + i, "Move", i, unit_ids=[max(i, 2)], x=1, y=2) for i in range(10)]
		a = analyze_apm(replay(*commands, event(120000, "Build"), duration=125000))
		self.assertEqual(
			(a.apm_min, a.apm_max, a.apm_median, a.eapm_median, a.apm_efficiency),
			(0, 10, 5, 4, 0.8),
		)

	def test_boundaries(self):
		first = event(59900, "Move", unit_ids=[1], x=1, y=2)
		second = event(60100, "Move", unit_ids=[1], x=2, y=2)
		system = GameEvent(60000, "SystemAge", {"age": "feudal"}, 5, "system")
		a = analyze_apm(replay(first, system, second))
		self.assertEqual((a.apm_median, a.eapm_median), (1, 0.5))
		for change in ({"x": 3}, {"unit_ids": []}, {"unit_ids": [2]}, {"target_id": 10}):
			self.assertFalse(repeated(first, event(60100, "Move", **(second.payload | change))))
		self.assertFalse(repeated(first, event(60220, "Move", **second.payload)))

	def test_fewer_farms(self):
		rows = farm_timings(replay(*(event(i, "Build", i, building_id=50) for i in range(9))))
		self.assertEqual([x.farm_no for x in rows], list(range(1, 10)))

	def test_three_or_more_same_point_clicks_are_excluded(self):
		r = replay(
			*(event(1000, "Build", i, building_id=50, x=42.5, y=18.5) for i in range(1, 4)),
			event(1200, "Build", 4, building_id=50, x=42.5, y=18.5),
		)
		self.assertEqual(farm_timings(r), [])


def age(ms, name, seq):
	return GameEvent(ms, "SystemAge", {"age": name}, seq, "system")


class ResearchTests(unittest.TestCase):
	def test_order_and_missing(self):
		r = replay(
			age(9880, "castle", 1),
			age(555555, "feudal", 2),
			age(1650631, "castle", 3),
			duration=1900000,
		)
		rows = research_attempts(r)
		self.assertEqual([x.start_ms for x in age_intervals(r, rows)], [0, 555555, 1650631])
		self.assertIsNone(rows[0].clicked_at_ms)
		r = replay(event(1000, "Research", 1, technology_type=101, building_id=5))
		self.assertEqual(age_intervals(r, research_attempts(r)), [])

	def test_final_click_across_buildings(self):
		r = replay(
			event(100, "Research", 1, technology_type=202, building_id=5),
			event(1999, "Research", 2, technology_type=202, building_id=6),
			duration=26999,
		)
		(row,) = research_attempts(r)
		self.assertEqual(
			(
				row.event_seq,
				row.building_id,
				row.clicked_at_ms,
				row.finished_at_ms,
				row.timing_source,
			),
			(2, 6, 1999, 26999, "estimated"),
		)
		r.duration_ms -= 1
		self.assertIsNone(research_attempts(r)[0].finished_at_ms)

	def test_unsubstantiated_age_jump(self):
		r = replay(age(104, "imperial", 1))
		result = analyze(r)
		self.assertFalse(result.researches)
		self.assertEqual([ep.epoch_name for ep in result.epochs], ["dark"])

	def test_cancellation(self):
		r = replay(
			event(10, "Research", 1, technology_type=202, building_id=5),
			event(20, "Order", 2, order_type="Unqueue", object_ids=[5], technology_type=202),
			event(30, "Research", 3, technology_type=202, building_id=5),
			event(40, "Order", 4, order_type="Unqueue", object_ids=[5]),
			event(50, "Research", 5, technology_type=999999, building_id=6),
		)
		rows = research_attempts(r)
		self.assertEqual([x.status for x in rows], ["cancelled", "unknown", "unknown"])
		self.assertEqual(rows[-1].tech_name, "Tech #999999")
		self.assertTrue(all(x.finished_at_ms is None for x in rows))


class PersistenceTests(DatabaseCase):
	def test_efficiency_is_generated(self):
		db = MatchDatabase(self.path)
		r = replay()
		db.save_parsed_match(r, analyze(r))
		with db.connect() as conn:

			def efficiency():
				return conn.execute("SELECT apm_efficiency FROM apm").fetchone()[0]

			self.assertIsNone(efficiency())
			conn.execute("""UPDATE apm SET apm_max=10, apm_median=5,
				eapm_max=8, eapm_median=4""")
			self.assertEqual(efficiency(), 0.8)
			conn.execute("UPDATE apm SET eapm_median=0")
			self.assertEqual(efficiency(), 0.0)
			conn.execute("UPDATE apm SET apm_median=NULL, eapm_median=NULL")
			self.assertIsNone(efficiency())
			with self.assertRaises(sqlite3.OperationalError):
				conn.execute("UPDATE apm SET apm_efficiency=1")

	def test_latest_profile_name_across_imports(self):
		db = MatchDatabase(self.path)

		def save(uuid, day, name, reanalyze=False):
			r = replay()
			r.match_uuid = uuid
			r.played_at = f"2026-01-{day:02d}T12:00:00+00:00"
			r.target_player.name = name
			return db.save_parsed_match(r, analyze(r), reanalyze=reanalyze)

		middle = save("middle", 2, "B")
		old = save("old", 1, "A")
		self.assertEqual(db.participant_names(old), {1: "B"})
		save("new", 3, "C")
		save("tied", 3, "Other")
		save("old", 1, "A", reanalyze=True)
		self.assertEqual(db.participant_names(middle), {1: "C"})
		with db.connect() as conn:
			self.assertEqual(
				[tuple(r) for r in conn.execute("SELECT current_name,last_seen_at FROM players")],
				[("C", "2026-01-03T12:00:00+00:00")],
			)

	def test_research_completion_scope(self):
		db = MatchDatabase(self.path)
		r = replay(
			event(100, "Research", 1, technology_type=22, building_id=5),
			event(200, "Order", 2, order_type="Unqueue", object_ids=[5], technology_type=22),
			event(300, "Research", 3, technology_type=22, building_id=5),
			age(60000, "feudal", 4),
		)
		db.save_parsed_match(r, analyze(r))
		r.target_player = PlayerInfo("B", 2, 1, "Britons", 456)
		db.save_parsed_match(r, analyze(r))
		with db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM researches").fetchone()[0], 6)
			for tech in (22, 101):
				with self.assertRaises(sqlite3.IntegrityError):
					conn.execute(
						"""INSERT INTO researches(match_player_id, tech_id, tech_name,
						category, finished_at_ms)
						SELECT match_player_id, tech_id, tech_name, category,
						finished_at_ms FROM researches
						WHERE tech_id=? AND finished_at_ms IS NOT NULL LIMIT 1""",
						(tech,),
					)
			with self.assertRaises(sqlite3.IntegrityError):
				conn.execute(
					"""UPDATE researches SET finished_at_ms=clicked_at_ms+1 WHERE finished_at_ms IS NULL AND tech_id=22"""
				)

	def test_separate_spies_treason_attempts(self):
		db = MatchDatabase(self.path)
		r = replay(
			event(100, "Research", 1, technology_type=408),
			event(200, "Research", 2, technology_type=408),
			event(5000, "Research", 3, technology_type=408),
		)
		db.save_parsed_match(r, analyze(r))
		with db.connect() as conn:
			rows = conn.execute("""SELECT clicked_at_ms FROM researches
				WHERE tech_id=408 AND finished_at_ms IS NOT NULL ORDER BY clicked_at_ms""")
			self.assertEqual([r[0] for r in rows], [200, 5000])

	def test_atomic_writes(self):
		db = MatchDatabase(self.path)
		r = replay(event(1000, "Build", 1, building_id=50))
		result = analyze(r)
		match_id = db.save_parsed_match(r, result)
		r.file_name = "renamed"
		self.assertIsNone(db.save_parsed_match(r, result))
		with db.connect() as c:
			before = c.execute("SELECT id,created_at FROM matches").fetchone()
		result.farm_timings.append(FarmTiming(2, 2, 2000))
		self.assertEqual(db.save_parsed_match(r, result, reanalyze=True), match_id)
		result.farm_timings.append(FarmTiming(2, 3, 3000))
		with self.assertRaises(sqlite3.IntegrityError):
			db.save_parsed_match(r, result, reanalyze=True)
		r.match_uuid = "new"
		r.target_player.aoe_user_id = 444
		with self.assertRaises(sqlite3.IntegrityError):
			db.save_parsed_match(r, result)
		with db.connect() as c:
			self.assertEqual(c.execute("SELECT id,created_at FROM matches").fetchall(), [before])
			self.assertEqual(c.execute("SELECT count(*) FROM players").fetchone()[0], 1)
			self.assertEqual(c.execute("SELECT count(*) FROM farm_timings").fetchone()[0], 2)
			self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])


class UnitTests(unittest.TestCase):
	def test_ambiguous_unqueue_and_deletion_do_not_invent_unit_cancellations(self):
		r = replay(
			event(100, "DeQueue", 1, unit_id=4, amount=5, building_ids=[10]),
			event(200, "Research", 2, technology_type=100, building_id=10),
			event(300, "Order", 3, order_type="Unqueue", object_ids=[10]),
			event(400, "Delete", 4, unit_ids=[10]),
		)
		self.assertEqual(
			[(x.epoch_name, x.unit_name) for x in analyze(r).units], [("dark", "Archer")]
		)

	def test_rapid_queue_orders_can_both_be_intentional(self):
		r = replay(
			event(100, "DeQueue", 1, unit_id=4, amount=1, building_ids=[10]),
			event(200, "DeQueue", 2, unit_id=4, amount=1, building_ids=[10]),
			event(300, "DeQueue", 3, unit_id=38, amount=1, building_ids=[10]),
		)
		self.assertEqual([x.unit_name for x in analyze(r).units], ["Archer", "Knight"])

	def test_duplicate_ids_for_same_unit_are_combined(self):
		r = replay(
			age(1, "feudal", 1),
			event(2, "DeQueue", 2, unit_id=1786, amount=1),
			event(3, "DeQueue", 3, unit_id=93, amount=1),
			event(4, "DeQueue", 4, unit_id=4, amount=1),
		)
		self.assertEqual(
			[(x.unit_name, x.unit_id) for x in analyze(r).units], [("Spearman", 93), ("Archer", 4)]
		)

	def test_units_and_ties(self):
		orders = [
			event(i + 1, "DeQueue", i + 1, unit_id=u, amount=n)
			for i, (u, n) in enumerate(
				[(93, 6), (4, 6), (38, 8), (74, 2), (83, 80), (999999, 10), (74, 1), (7, 0)]
			)
		]
		result = analyze(replay(age(1, "feudal", 0), *orders))
		self.assertEqual([(x.rank, x.unit_id) for x in result.units], [(1, 38), (2, 4), (3, 93)])

	def test_queue_time_and_batches(self):
		r = replay(
			event(100, "DeQueue", 1, unit_id=93, amount=1),
			age(50000, "feudal", 2),
			event(50000, "DeQueue", 3, unit_id=38, amount=5),
			event(50100, "DeQueue", 4, unit_id=4, amount=1),
			event(50200, "DeQueue", 5, unit_id=4, amount=1),
			age(60000, "castle", 6),
			event(60000, "DeQueue", 7, unit_id=7, amount=1),
		)
		self.assertEqual(
			[(x.epoch_name, x.unit_name) for x in analyze(r).units],
			[
				("dark", "Spearman"),
				("feudal", "Knight"),
				("feudal", "Archer"),
				("castle", "Skirmisher"),
			],
		)


class IntegrationTests(DatabaseCase):
	@unittest.skipUnless(SAMPLE.exists(), "Local replay 4.aoe2record missing")
	def test_clean_rebuild_and_batch(self):
		root = self.path.parent
		(root / "0.aoe2record").touch()
		(root / "1.aoe2record").symlink_to(SAMPLE)
		(root / "2.aoe2record").symlink_to(SAMPLE)
		out = io.StringIO()
		second = root / "second.db"
		with redirect_stdout(out):
			self.assertEqual(import_path(root, "Sibro", self.path), 1)
			self.assertEqual(import_path(SAMPLE, "Sibro", second), 0)
			self.assertEqual(import_path(SAMPLE, "Sibro", second, reanalyze=True), 0)
		text = out.getvalue()
		for value in (
			"[ERR] 0.",
			"[SKIP] 2.",
			"95.0%",
			"#15 15:22",
			"Hand Cannoneer, Spearman, Battering Ram",
		):
			self.assertIn(value, text)

		def snapshot(path):
			with MatchDatabase(path).connect() as conn:
				self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
				self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)
				self.assertEqual(
					conn.execute("SELECT COUNT(*) FROM match_players").fetchone()[0], 2
				)
				pid = conn.execute(
					"SELECT mp.id FROM match_players mp JOIN players p ON p.id=mp.player_id WHERE p.current_name='Sibro'"
				).fetchone()[0]
				self.assertEqual(
					conn.execute(
						"SELECT COUNT(*) FROM farm_timings WHERE match_player_id=?", (pid,)
					).fetchone()[0],
					15,
				)
				self.assertEqual(
					conn.execute(
						"SELECT COUNT(*) FROM researches WHERE match_player_id=?", (pid,)
					).fetchone()[0],
					26,
				)
				self.assertEqual(
					[
						tuple(r)
						for r in conn.execute(
							"SELECT epoch_name,rank,unit_name FROM epoch_top_units WHERE match_player_id=? ORDER BY epoch_name,rank",
							(pid,),
						)
					],
					[
						("castle", 1, "Hand Cannoneer"),
						("castle", 2, "Spearman"),
						("castle", 3, "Battering Ram"),
						("feudal", 1, "Scout Cavalry"),
						("feudal", 2, "Spearman"),
						("imperial", 1, "Spearman"),
						("imperial", 2, "Bombard Cannon"),
					],
				)
				self.assertEqual(
					conn.execute(
						"SELECT apm_efficiency FROM apm WHERE match_player_id=?", (pid,)
					).fetchone()[0],
					0.95,
				)
				self.assertEqual(
					conn.execute(
						"SELECT issued_at_ms FROM farm_timings WHERE farm_no=15 AND match_player_id=?",
						(pid,),
					).fetchone()[0],
					922077,
				)
				snapshot = {}
				for table in (
					"matches",
					"match_players",
					"apm",
					"farm_timings",
					"epoch_top_units",
					"researches",
					"players",
				):
					snapshot[table] = [
						tuple(
							(k, value)
							for k, value in dict(r).items()
							if k not in ("created_at", "file_name")
							and not (table == "researches" and k == "id")
						)
						for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
					]
				return snapshot

		self.assertEqual(snapshot(self.path), snapshot(second))

	def test_unsupported(self):
		self.path.touch()
		for chapters in ([{}, {}], [{"zheader": {"replay": {"world_time": 1}}}]):
			with (
				patch("aoe2_replay.replay.loader.aoe2rec_py.parse_rec", return_value={"chapters": chapters}),
				self.assertRaises(UnsupportedReplay),
			):
				load_replay_for_player(self.path, "A")

	def test_player_without_profile(self):
		db = MatchDatabase(self.path)
		r = replay()
		r.target_player.aoe_user_id = None
		self.assertIsNotNone(db.save_parsed_match(r, analyze(r)))
		self.assertIsNone(db.save_parsed_match(r, analyze(r)))
		r.match_uuid = "other"
		self.assertIsNotNone(db.save_parsed_match(r, analyze(r)))
		with db.connect() as conn:
			self.assertEqual(conn.execute("SELECT count(*) FROM players").fetchone()[0], 2)


class EvidenceTests(unittest.TestCase):
	def test_ambiguous_unqueue_reopens_attempt(self):
		r = replay(
			event(10, "Research", 1, technology_type=202, building_id=5),
			event(20, "Order", 2, order_type="Unqueue", object_ids=[5]),
			event(30, "Research", 3, technology_type=202, building_id=5),
		)
		rows = research_attempts(r)
		self.assertEqual([(x.clicked_at_ms, x.finished_at_ms) for x in rows], [(30, 25030)])

	def test_only_verified_times(self):
		r = replay(
			event(
				50,
				"Research",
				1,
				technology_type=101,
				building_id=1,
				research_start_ms=1000,
				nominal_duration_verified=True,
			),
			duration=140000,
		)
		self.assertEqual(analyze(r).epochs, [])
		self.assertIsNone(analyze(r).researches[0].finished_at_ms)
		r.duration_ms = 115000
		self.assertIsNone(analyze(r).researches[0].finished_at_ms)
		r.duration_ms = 140000
		r.events.append(age(130500, "feudal", 2))
		self.assertEqual(analyze(r).epochs[1].start_ms, 130500)

	def test_invalid_build_and_foreign_chat(self):
		ops = [
			{"Sync": {"time_increment": 100}},
			{
				"Chat": {
					"text": '{"player":2,"message":"<player_id,2,0> advanced to the Castle Age."}'
				}
			},
			{
				"Action": {
					"world_time": 100,
					"action_data": {"Build": {"player_id": 1, "data": [1]}},
				}
			},
			{"Sync": {"time_increment": 10}},
			{"PostGame": {}},
		]
		events, _, _ = extract_events(ops, 1)
		self.assertEqual([e.cmd_type for e in events], ["Build"])
		self.assertIsNone(events[0].payload["building_id"])

	def test_filter_preserves_different_targets(self):
		first = event(0, "Interact", unit_ids=[1, 2], target_id=5, x=1, y=1)
		self.assertTrue(repeated(first, event(10, "Interact", unit_ids=[2, 1], target_id=5)))
		self.assertFalse(
			repeated(first, event(10, "Interact", unit_ids=[1, 2], target_id=6, x=1, y=1))
		)


class AccuracyTests(unittest.TestCase):
	def test_truncated_build_does_not_create_farm(self):
		import struct

		from aoe2_replay.replay.binary_decoder import decode_build

		for data in (
			struct.pack("<IffI", 0, 1, 2, 50),
			struct.pack("<IffI", 1, 1, 2, 50) + bytes(8) + struct.pack("<I", 42),
		):
			with self.assertRaises(ValueError):
				decode_build(list(data))

	def test_same_building_estimates(self):
		r = replay(
			event(1000, "Research", 1, technology_type=197, building_id=8),
			event(1210, "Research", 2, technology_type=215, building_id=8),
		)
		a = analyze(r)
		self.assertEqual([x.finished_at_ms for x in a.researches], [36000, 76000])
		self.assertEqual([x.timing_source for x in a.researches], ["estimated", "estimated"])

	def test_missing_build_keeps_later_farms_and_marks_incomplete(self):
		r = replay(
			event(0, "Build", 1, building_id=50),
			event(1, "Build", 2),
			event(2, "Build", 3, building_id=50),
		)
		self.assertEqual(farm_timings(r), [FarmTiming(1, 1, 0), FarmTiming(2, 3, 2)])
		self.assertTrue(analyze(r).farm_incomplete)

	def test_tactical_payloads(self):
		import struct

		from aoe2_replay.replay.binary_decoder import tactical_selection

		header = bytearray(88)
		struct.pack_into("<II", header, 0, 2, 1)
		struct.pack_into("<f", header, 8, 1.25)
		struct.pack_into("<f", header, 48, 3.75)
		raw = header + struct.pack("<II", 42, 43)
		self.assertEqual(
			tactical_selection("Patrol", raw), {"unit_ids": [42, 43], "x": 1.25, "y": 3.75}
		)
		self.assertEqual(tactical_selection("Patrol", raw[:-1]), {})
		self.assertEqual(
			tactical_selection("Formation", struct.pack("<III", 1, 2, 42)), {"unit_ids": [42]}
		)

	def test_research_and_farm_commands_unfiltered(self):
		r = replay(
			event(100, "Build", 1, building_id=50),
			event(100, "Build", 2, building_id=50),
			event(450, "Research", 3, technology_type=22),
			event(460, "Research", 4, technology_type=22),
			duration=60000,
		)
		a = analyze(r)
		self.assertEqual(a.apm, Apm(4, 4, 4, 4, 4, 4))
		self.assertEqual([x.farm_no for x in a.farm_timings], [1, 2])
		self.assertEqual([x.finished_at_ms for x in a.researches], [25460])

	def test_system_age_at_end(self):
		r = replay(age(60000, "feudal", 1), duration=60000)
		a = analyze(r)
		self.assertEqual([x.epoch_name for x in a.epochs], ["dark"])
		self.assertEqual(a.researches[0].finished_at_ms, 60000)
		self.assertEqual(a.apm.apm_max, 0)


class ParticipantTests(DatabaseCase):
	def setUp(self):
		super().setUp()
		self.db = MatchDatabase(self.path)
		self.first = replay(event(1000, "Build", 1, building_id=50))
		self.second = replay(event(2000, "Build", 2, building_id=50))
		self.second.target_player = PlayerInfo("B", 2, 2, "Franks", 456, team_id=3)

	def test_participant_isolation_and_cascade(self):
		mid = self.db.save_parsed_match(self.first, analyze(self.first))
		self.assertEqual(self.db.save_parsed_match(self.second, analyze(self.second)), mid)
		self.assertIsNone(self.db.save_parsed_match(self.first, analyze(self.first)))
		self.first.events = []
		self.db.save_parsed_match(self.first, analyze(self.first), reanalyze=True)
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM match_players").fetchone()[0], 2)
			self.assertEqual(
				[
					tuple(r)
					for r in conn.execute("""SELECT p.current_name,f.issued_at_ms
				FROM farm_timings f JOIN match_players mp ON mp.id=f.match_player_id JOIN players p ON p.id=mp.player_id""")
				],
				[("B", 2000)],
			)
			conn.execute("DELETE FROM matches WHERE id=?", (mid,))
			for table in ("match_players", "apm", "farm_timings"):
				self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM players").fetchone()[0], 2)

	def test_failed_opponent_rolls_back_whole_match(self):
		bad = analyze(self.second)
		bad.farm_timings.append(FarmTiming(1, 3, 2000))
		with self.assertRaises(sqlite3.IntegrityError):
			self.db.save_participants([(self.first, analyze(self.first)), (self.second, bad)])
		with self.db.connect() as conn:
			for table in ("matches", "players", "match_players", "apm", "farm_timings"):
				self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

	def test_inconsistent_game_and_slot(self):
		self.second.duration_ms += 1
		with self.assertRaises(ValueError):
			self.db.save_participants(
				[(self.first, analyze(self.first)), (self.second, analyze(self.second))]
			)
		self.db.save_parsed_match(self.first, analyze(self.first))
		self.second.duration_ms = self.first.duration_ms
		self.second.target_player.replay_slot = self.first.target_player.replay_slot
		with self.assertRaises(ValueError):
			self.db.save_parsed_match(self.second, analyze(self.second), reanalyze=True)
		with self.db.connect() as conn:
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM match_players").fetchone()[0], 1)
			self.assertEqual(
				conn.execute("SELECT issued_at_ms FROM farm_timings").fetchone()[0], 1000
			)

	def test_changed_civilization_requires_reanalysis(self):
		self.db.save_parsed_match(self.first, analyze(self.first))
		self.first.target_player.civilization = 2
		self.first.target_player.civ_name = "Japanese"
		with self.assertRaisesRegex(ValueError, "Inconsistent civilization"):
			self.db.save_parsed_match(self.first, analyze(self.first))
		with self.db.connect() as conn:
			self.assertEqual(
				conn.execute(
					"SELECT c.civ_id FROM match_players mp JOIN civs c ON c.id=mp.civ_id"
				).fetchone()[0],
				1,
			)
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM apm").fetchone()[0], 1)

		self.db.save_parsed_match(self.first, analyze(self.first), reanalyze=True)
		with self.db.connect() as conn:
			self.assertEqual(
				conn.execute(
					"SELECT c.civ_id FROM match_players mp JOIN civs c ON c.id=mp.civ_id"
				).fetchone()[0],
				2,
			)
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM apm").fetchone()[0], 1)

	def test_reanalysis_rolls_back_civilization_on_later_participant_failure(self):
		self.db.save_participants(
			[(self.first, analyze(self.first)), (self.second, analyze(self.second))]
		)
		self.first.target_player.civilization = 2
		self.first.target_player.civ_name = "Franks"
		bad = analyze(self.second)
		bad.farm_timings.append(FarmTiming(1, 3, 3000))
		with self.assertRaises(sqlite3.IntegrityError):
			self.db.save_participants(
				[(self.first, analyze(self.first)), (self.second, bad)], reanalyze=True
			)
		with self.db.connect() as conn:
			self.assertEqual(
				conn.execute(
					"SELECT c.civ_id FROM match_players mp JOIN civs c ON c.id=mp.civ_id WHERE mp.player_number=1"
				).fetchone()[0],
				1,
			)
			self.assertEqual(conn.execute("SELECT COUNT(*) FROM farm_timings").fetchone()[0], 2)

	def test_research_contract(self):
		self.first.events = [
			event(1000, "Research", 1, technology_type=202, building_id=52),
			event(2000, "Research", 2, technology_type=101, building_id=12),
			age(60000, "feudal", 3),
			event(119000, "Research", 4, technology_type=67, building_id=99),
		]
		self.db.save_parsed_match(self.first, analyze(self.first))
		with self.db.connect() as conn:
			rows = conn.execute("""SELECT clicked_at_ms,started_at_ms,finished_at_ms
				FROM researches ORDER BY clicked_at_ms""")
			self.assertEqual(
				[tuple(r) for r in rows],
				[(1000, 1000, 26000), (2000, None, 60000), (119000, 119000, None)],
			)
			with self.assertRaises(sqlite3.IntegrityError):
				conn.execute("UPDATE researches SET started_at_ms=0 WHERE tech_id=202")

	def test_team_game_single_decode(self):
		players = [
			{
				"player_type": 2,
				"civ_id": 1,
				"player_number": i,
				"profile_id": i,
				"name": f"Player {i}",
				"color_id": i - 1,
				"resolved_team_id": 2 if i <= 2 else 3,
			}
			for i in range(1, 5)
		]
		header = {
			"replay": {"world_time": 0},
			"game_settings": {"players": players, "starting_age_id": 2, "timestamp": 0},
		}
		ops = [
			{"Action": {"world_time": 10, "action_data": {"Move": {"player_id": i}}}}
			for i in (1, 1, 2, 3)
		]
		ops.extend([{"Sync": {"time_increment": 780000}}, {"PostGame": {}}])
		chapter = {"zheader": header, "operations": ops}
		rec = self.path.parent / "team.aoe2record"
		rec.write_bytes(b"fixture")
		with (
			patch(
				"aoe2_replay.replay.loader.aoe2rec_py.parse_rec", return_value={"chapters": [chapter]}
			) as decode,
			redirect_stdout(io.StringIO()),
		):
			self.assertEqual(import_path(rec, None, self.path), 0)
			decode.assert_called_once()
		with self.db.connect() as conn:
			rows = conn.execute("""SELECT m.match_type,mp.team_id,mp.winner,a.apm_median
				FROM matches m JOIN match_players mp ON m.id=mp.match_id JOIN apm a ON mp.id=a.match_player_id
				ORDER BY mp.player_number""")
			self.assertEqual(
				[tuple(r) for r in rows],
				[
					("team", 2, None, 0),
					("team", 2, None, 0),
					("team", 3, None, 0),
					("team", 3, None, 0),
				],
			)
