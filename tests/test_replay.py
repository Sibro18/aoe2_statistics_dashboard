import io
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import import_path
from parser.analyzers import analyze, analyze_apm, farm_timings, repeated
from parser.database import MatchDatabase
from parser.loader import (
	UnsupportedReplay,
	extract_events,
	load_replay_for_player,
	select_player,
)
from parser.models import (
	Activity,
	Analysis,
	Apm,
	Epoch,
	FarmTiming,
	GameEvent,
	PlayerInfo,
	ReplayData,
	Research,
)
from parser.research import age_intervals, research_attempts
from parser.units import walking_time

SAMPLE = Path(__file__).resolve().parents[1] / "replays" / "4.aoe2record"


def event(ms, command, seq=0, **payload):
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
			Apm(26, 93, 60, 26, 91, 57, 0.95),
		)
		farms = farm_timings(self.replay)
		self.assertEqual(len(farms), 15)
		self.assertEqual(
			[farms[i].issued_at_ms for i in (0, 2, 3, 14)], [665535, 666757, 699257, 908466]
		)

	def test_research(self):
		rows = research_attempts(self.replay, [])
		self.assertEqual(len(rows), 22)
		by_id = {r.tech_id: r for r in rows}
		self.assertEqual((by_id[101].clicked_at_ms, by_id[101].finished_at_ms), (430716, 560508))
		self.assertEqual((by_id[102].clicked_at_ms, by_id[102].finished_at_ms), (1040910, 1200693))
		self.assertEqual((by_id[22].clicked_at_ms, by_id[22].finished_at_ms), (399243, 424243))
		self.assertEqual([r.outcome for r in rows if r.tech_id == 101], ["observed"])
		self.assertEqual(
			[r.tech_name for r in rows if r.tech_id in (197, 215, 429, 96)],
			["Pikeman", "Squires", "Halberdier", "Capped Ram"],
		)
		self.assertEqual(
			[x.start_ms for x in age_intervals(self.replay, rows, [])],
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
		events, duration, _ = extract_events(ops, 1, [])
		self.assertEqual(duration, 110)
		self.assertEqual([(e.seq, e.cmd_type) for e in events], [(1, "Move"), (2, "Interact")])
		with self.assertRaises(UnsupportedReplay):
			extract_events(ops[:-1], 1, [])

	def test_unavailable(self):
		result = Analysis(
			Apm(),
			researches=[Research(0, 101, "Feudal Age", "age")],
			epochs=[Epoch("dark", 0, 1000, "initial")],
		)
		self.assertEqual(result.farm_timings, [])
		self.assertIsNone(result.movement.estimated_walk_sec)
		self.assertIsNone(result.researches[0].finished_at_ms)
		self.assertIsNone(result.epochs[0].is_intensive)


class SchemaTests(DatabaseCase):
	def test_release_schema(self):
		with MatchDatabase(self.path).connect() as conn:

			def columns(table):
				return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}

			self.assertEqual(
				columns("apm"),
				{
					"match_id",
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
				{"match_id", "rank", "unit_id", "unit_name", "epoch_name"},
			)
			self.assertFalse(columns("epoch_unit_counts"))
			self.assertFalse({"cancelled_at_ms", "repeat_of_seq"} & columns("researches"))
			self.assertNotIn("production_status", columns("match_epochs"))

	def test_constraints(self):
		MatchDatabase(self.path)
		with MatchDatabase(self.path).connect() as conn:
			conn.execute("INSERT INTO players(current_name) VALUES ('A')")
			conn.execute("INSERT INTO civs(civ_name) VALUES ('B')")
			conn.execute("""INSERT INTO matches(match_uuid,file_name,played_at,duration_sec,
				duration_ms,player_id,civ_id,analysis_version,player_number)
				VALUES ('x','f','t',3,3000,1,1,'v',1)""")
			sql = "INSERT INTO farm_timings(match_id,farm_no,event_seq,issued_at_ms) VALUES(?,?,?,500)"
			conn.execute(sql, (1, 1, 1))
			for row in [(1, 0, 2), (1, 16, 2), (1, 1, 2), (2, 2, 2)]:
				with self.assertRaises(sqlite3.IntegrityError):
					conn.execute(sql, row)
			with self.assertRaises(sqlite3.IntegrityError):
				conn.execute("""INSERT INTO epoch_top_units(match_id,epoch_name,rank,unit_id,unit_name)
					VALUES(1,'castle',1,4,'Archer')""")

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
		warnings = []
		rows = research_attempts(r, warnings)
		self.assertEqual(
			[x.start_ms for x in age_intervals(r, rows, warnings)], [0, 555555, 1650631]
		)
		self.assertEqual(len(warnings), 1)
		self.assertIsNone(rows[0].clicked_at_ms)
		r = replay(event(1000, "Research", 1, technology_type=101, building_id=5))
		self.assertEqual(age_intervals(r, research_attempts(r, []), []), [])

	def test_final_click_across_buildings(self):
		r = replay(
			event(100, "Research", 1, technology_type=202, building_id=5),
			event(1999, "Research", 2, technology_type=202, building_id=6),
			duration=26999,
		)
		(row,) = research_attempts(r, [])
		self.assertEqual(
			(row.event_seq, row.building_id, row.clicked_at_ms, row.finished_at_ms, row.outcome),
			(2, 6, 1999, 26999, "estimated"),
		)
		r.duration_ms -= 1
		self.assertIsNone(research_attempts(r, [])[0].finished_at_ms)

	def test_cancellation(self):
		r = replay(
			event(10, "Research", 1, technology_type=202, building_id=5),
			event(20, "Order", 2, order_type="Unqueue", object_ids=[5], technology_type=202),
			event(30, "Research", 3, technology_type=202, building_id=5),
			event(40, "Order", 4, order_type="Unqueue", object_ids=[5]),
			event(50, "Research", 5, technology_type=999999, building_id=6),
		)
		rows = research_attempts(r, [])
		self.assertEqual([x.outcome for x in rows], ["cancelled", "unresolved", "unresolved"])
		self.assertEqual(rows[-1].tech_name, "Tech #999999")
		self.assertTrue(all(x.finished_at_ms is None for x in rows))


class PersistenceTests(DatabaseCase):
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
	def test_walking(self):
		start = event(0, "Build", unit_ids=[1], building_id=50, x=0, y=0)
		move = event(5000, "Move", unit_ids=[1, 2], x=0, y=4)
		stop = event(7000, "Stop", unit_ids=[1])
		self.assertIsNone(walking_time(replay(move)).estimated_walk_sec)
		self.assertIsNone(walking_time(replay(start)).estimated_walk_sec)
		self.assertEqual(walking_time(replay(start, move)).estimated_walk_sec, 5)
		self.assertEqual(walking_time(replay(start, move, stop)).estimated_walk_sec, 2)
		self.assertEqual(walking_time(replay(start, move, duration=5500)).estimated_walk_sec, 0.5)
		self.assertEqual(walking_time(replay(start, move, stop)).tracked_villagers, 1)

	def test_units_and_ties(self):
		orders = [
			event(i + 1, "DeQueue", i + 1, unit_id=u, amount=n)
			for i, (u, n) in enumerate(
				[(93, 6), (4, 6), (38, 8), (74, 2), (83, 80), (999999, 10), (74, 1), (7, 0)]
			)
		]
		result = analyze(replay(age(1, "feudal", 0), *orders))
		self.assertEqual([(x.rank, x.unit_id) for x in result.units], [(1, 74), (2, 4), (3, 38)])
		self.assertTrue(result.warnings)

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
			[("feudal", "Archer"), ("feudal", "Knight"), ("castle", "Skirmisher")],
		)


class ActivityTests(unittest.TestCase):
	def test_thresholds(self):
		counts = Activity(60, 40, 100)
		self.assertTrue(counts.candidate_label("feudal"))
		self.assertFalse(counts.candidate_label("castle"))
		self.assertTrue(Activity(70, 30).candidate_label("castle"))
		self.assertIsNone(counts.candidate_label("imperial"))
		self.assertIsNone(Activity().candidate_label("castle"))
		self.assertEqual(
			counts.summary(120000),
			{
				"military_apm": 30,
				"eco_apm": 20,
				"military_share": 0.6,
				"eco_share": 0.4,
				"coverage": 0.5,
			},
		)

	def test_actions(self):
		r = replay(
			event(0, "DeQueue", 1, unit_id=4, amount=5),
			age(60000, "feudal", 2),
			event(60000, "Build", 3, building_id=50, unit_ids=[1]),
			event(65000, "Move", 4, unit_ids=[1, 2]),
			event(70000, "Move", 5, unit_ids=[1]),
		)
		result = analyze(r)
		self.assertEqual(result.activity, Activity(1, 2, 1))
		self.assertEqual(result.epochs[1].eco_actions, 2)
		self.assertEqual(sum(ep.other_actions for ep in result.epochs), 1)
		self.assertIsNone(result.epochs[1].is_intensive)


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
			"#15 15:08",
			"Hand Cannoneer, Battering Ram, Monk",
		):
			self.assertIn(value, text)

		def snapshot(path):
			with MatchDatabase(path).connect() as conn:
				self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
				self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)
				self.assertEqual(
					conn.execute("SELECT COUNT(*) FROM farm_timings").fetchone()[0], 15
				)
				self.assertEqual(conn.execute("SELECT COUNT(*) FROM researches").fetchone()[0], 22)
				self.assertEqual(
					conn.execute("SELECT SUM(end_ms-start_ms) FROM match_epochs").fetchone()[0],
					2631447,
				)
				self.assertEqual(
					[
						tuple(r)
						for r in conn.execute(
							"SELECT epoch_name,rank,unit_name FROM epoch_top_units ORDER BY epoch_name,rank"
						)
					],
					[
						("castle", 1, "Hand Cannoneer"),
						("castle", 2, "Battering Ram"),
						("castle", 3, "Monk"),
						("feudal", 1, "Scout Cavalry"),
						("feudal", 2, "Spearman"),
						("imperial", 1, "Spearman"),
						("imperial", 2, "Bombard Cannon"),
					],
				)
				self.assertEqual(conn.execute("SELECT apm_efficiency FROM apm").fetchone()[0], 0.95)
				self.assertEqual(
					conn.execute(
						"SELECT issued_at_ms FROM farm_timings WHERE farm_no=15"
					).fetchone()[0],
					908466,
				)
				identity = tuple(
					conn.execute(
						"SELECT match_uuid,aoe_user_id FROM matches m JOIN players p ON p.id=m.player_id"
					).fetchone()
				)
				return identity, {
					table: [dict(row) for row in conn.execute(f"SELECT * FROM {table}")]
					for table in (
						"apm",
						"farm_timings",
						"match_epochs",
						"epoch_top_units",
						"researches",
						"villager_movement",
					)
				}

		left, right = snapshot(self.path), snapshot(second)
		for _, tables in (left, right):
			for rows in tables.values():
				for row in rows:
					row.pop("created_at", None)
					row.pop("match_id")
		self.assertEqual(left, right)

	def test_unsupported(self):
		self.path.touch()
		for chapters in ([{}, {}], [{"zheader": {"replay": {"world_time": 1}}}]):
			with (
				patch("parser.loader.aoe2rec_py.parse_rec", return_value={"chapters": chapters}),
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
		rows = research_attempts(r, [])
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
		warnings = []
		events, _, _ = extract_events(ops, 1, warnings)
		self.assertEqual([e.cmd_type for e in events], ["Build"])
		self.assertEqual(len(warnings), 1)

	def test_filter_preserves_different_targets(self):
		first = event(0, "Interact", unit_ids=[1, 2], target_id=5, x=1, y=1)
		self.assertTrue(repeated(first, event(10, "Interact", unit_ids=[2, 1], target_id=5)))
		self.assertFalse(
			repeated(first, event(10, "Interact", unit_ids=[1, 2], target_id=6, x=1, y=1))
		)


class AccuracyTests(unittest.TestCase):
	def test_same_building_overlap_is_flagged(self):
		r = replay(
			event(1000, "Research", 1, technology_type=197, building_id=8),
			event(1210, "Research", 2, technology_type=215, building_id=8),
		)
		a = analyze(r)
		self.assertEqual([x.finished_at_ms for x in a.researches], [36000, 41210])
		self.assertTrue(any("Squires" in msg for msg in a.warnings))

	def test_missing_build_breaks_ordinals(self):
		r = replay(
			event(0, "Build", 1, building_id=50),
			event(1, "Build", 2),
			event(2, "Build", 3, building_id=50),
		)
		self.assertEqual(farm_timings(r), [FarmTiming(1, 1, 0)])

	def test_selection_evidence_and_unknowns(self):
		r = replay(
			event(0, "Move", unit_ids=[1]),
			event(10, "Formation", unit_ids=[1, 3]),
			event(11, "Build", unit_ids=[2, 3], building_id=50),
			event(12, "Interact", unit_ids=[2]),
			event(13, "Move", unit_ids=[1, 2]),
			event(14, "Move", unit_ids=[]),
			event(15, "Move", unit_ids=[3]),
		)
		self.assertEqual(analyze(r).activity, Activity(1, 2, 4))

	def test_tactical_payloads(self):
		import struct

		from parser.binary_decoder import tactical_selection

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
		self.assertEqual(a.apm, Apm(4, 4, 4, 4, 4, 4, 1.0))
		self.assertEqual([x.farm_no for x in a.farm_timings], [1, 2])
		self.assertEqual([x.finished_at_ms for x in a.researches], [25460])

	def test_system_age_at_end(self):
		r = replay(age(60000, "feudal", 1), duration=60000)
		a = analyze(r)
		self.assertEqual([x.epoch_name for x in a.epochs], ["dark"])
		self.assertEqual(a.researches[0].finished_at_ms, 60000)
		self.assertEqual(a.apm.apm_max, 0)
