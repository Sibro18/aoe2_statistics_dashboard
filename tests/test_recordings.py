"""Cross-check the six local fixtures against the decoded operations, bypassing our loader."""

import io
import json
import math
import sqlite3
import statistics
import tempfile
import unittest
from collections import Counter
from contextlib import closing, redirect_stdout
from itertools import pairwise
from pathlib import Path

import aoe2rec_py

from aoe2_replay.cli.main import import_path
from aoe2_replay.replay.catalog import TECH_CATALOG, UNIT_NAMES
from aoe2_replay.replay.constants import NON_COMBAT_UNITS

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "replays" / f"{stem}.aoe2record" for stem in ("1", "2", "3", "4", "5", "6")]


def raw_orders(chapter, number):
	orders = []
	notices = []
	clock = 0
	for op in chapter["operations"]:
		if "Sync" in op:
			clock += op["Sync"]["time_increment"]
		elif "Chat" in op:
			message = json.loads(op["Chat"]["text"])["message"]
			if message.startswith(f"<player_id,{number},0> advanced to the "):
				notices.append((message.split()[-2].lower(), clock))
		elif "Action" in op:
			action = op["Action"]
			for name, payload in action["action_data"].items():
				if payload.get("player_id") == number:
					orders.append((action["world_time"], name, payload))
	return clock, [o for o in orders if o[0] < clock], notices


def minute_stats(orders, minutes):
	# These recordings contain no suppressed patrol or guard pairs. Independently
	# reconstruct all suppressed Move and Interact pairs from explicit selections.
	raw = Counter(t // 60000 for t, _, _ in orders)
	effective = raw.copy()
	for (t, kind, p), (u, next_kind, q) in pairwise(orders):
		if kind not in ("Move", "Interact") or kind != next_kind or u - t >= 320:
			continue
		if not p["unit_ids"] or sorted(p["unit_ids"]) != sorted(q["unit_ids"]):
			continue
		if kind == "Move":
			repeat = math.dist((p["x"], p["y"]), (q["x"], q["y"])) < 2
		else:
			repeat = p["target_id"] == q["target_id"]
		if repeat:
			effective[u // 60000] -= 1

	def stats(series):
		values = [series[i] for i in range(minutes)]
		return min(values), max(values), statistics.median(values)

	return (*stats(raw), *stats(effective))


class RecordingTests(unittest.TestCase):
	def test_recordings(self):
		with tempfile.TemporaryDirectory() as tmp:
			db = Path(tmp) / "fixtures.db"
			for path in FILES:
				with self.subTest(path=path.name):
					if not path.is_file():
						self.skipTest("local recording absent")
					out = io.StringIO()
					with redirect_stdout(out):
						self.assertEqual(import_path(path, None, db), 0)
					with closing(sqlite3.connect(db)) as conn:
						self.check_recording(path, conn, out.getvalue())

	def check_recording(self, path, conn, output):
		(chapter,) = aoe2rec_py.parse_rec(path.read_bytes())["chapters"]
		participants = conn.execute(
			"""SELECT mp.id, mp.player_number, mp.color_number, m.duration_ms,
			p.current_name,mp.elo_start,mp.winner FROM matches m JOIN match_players mp ON m.id=mp.match_id
			JOIN players p ON p.id=mp.player_id
			WHERE m.file_name=?""",
			(path.name,),
		).fetchall()
		self.assertEqual(len(participants), 2)
		self.assertEqual(sum(row[-1] for row in participants), 1)
		for row in participants:
			with self.subTest(player=row[4]):
				self.check_player(path, conn, output, chapter, row)

	def check_player(self, path, conn, output, chapter, participant):
		mid, slot, number, duration, name, elo, _ = participant

		def rows(sql):
			return conn.execute(sql, (mid,)).fetchall()

		name_is_sibro = name == "Sibro"
		if name_is_sibro:
			expected = (2, 5) if path.stem in ("1", "2") else (1, 6)
			self.assertEqual((slot, number), expected)
			self.assertEqual(elo, [1586, 1568, 1551, 1564, 1660, 1610][int(path.stem) - 1])
		self.assertIn(f"{name} (color P{number}, slot {slot})", output)
		clock, orders, notices = raw_orders(chapter, slot)
		self.assertEqual(duration, clock)
		stats = minute_stats(orders, duration // 60000)
		self.assertEqual(
			rows(
				"SELECT apm_min,apm_max,apm_median,eapm_min,eapm_max,eapm_median,apm_efficiency FROM apm WHERE match_player_id=?"
			),
			[(*stats, stats[5] / stats[2])],
		)
		self.assertIn(f"efficiency {stats[5] / stats[2]:.1%}", output)

		# Every reported estimate must originate from a recorded farm command.
		farms = [
			t
			for t, k, p in orders
			if k == "Build" and int.from_bytes(bytes(p["data"][12:16]), "little") == 50
		]
		stored = rows(
			"SELECT farm_no,issued_at_ms FROM farm_timings WHERE match_player_id=? ORDER BY farm_no"
		)
		self.assertEqual([n for n, _ in stored], list(range(1, len(stored) + 1)))
		self.assertLessEqual(len(stored), 15)
		self.assertEqual([t for _, t in stored], sorted(t for _, t in stored))
		self.assertTrue(all(t in farms for _, t in stored))
		if name_is_sibro and path.stem in ("4", "5"):
			# Independently transcribed reviewed times, in whole game seconds.
			reviewed = {
				"4": [666, 667, 700, 701, 761, 779, 793, 812, 840, 848, 871, 877, 902, 911, 923],
				"5": [
					762,
					816,
					817,
					825,
					834,
					909,
					942,
					944,
					976,
					1015,
					1015,
					1016,
					1016,
					1017,
					1128,
				],
			}[path.stem]
			matches = sum(
				abs(actual - expected * 1000) <= 2000
				for (_, actual), expected in zip(stored, reviewed)
			)
			self.assertEqual(matches, {"4": 13, "5": 15}[path.stem])

		clicks = {p["technology_type"]: t for t, k, p in orders if k == "Research"}
		self.assertEqual(
			dict(
				rows(
					"SELECT tech_id,clicked_at_ms FROM researches WHERE match_player_id=? AND clicked_at_ms IS NOT NULL"
				)
			),
			clicks,
		)
		ages = []
		grants = {}
		for tech, start, finish, click in rows(
			"SELECT tech_id,started_at_ms,finished_at_ms,clicked_at_ms FROM researches WHERE match_player_id=?"
		):
			if tech in (101, 102, 103) and finish is not None:
				name = {101: "feudal", 102: "castle", 103: "imperial"}[tech]
				self.assertIn((name, finish), notices)
				ages.append((finish, name))
			elif click is None and finish is not None:
				self.assertEqual(start, finish)
				self.assertNotIn(tech, clicks)
				grants[tech] = finish
			elif finish is not None:
				self.assertGreaterEqual(start, clicks[tech])
				self.assertEqual(finish, start + TECH_CATALOG[tech][2] * 1000)
				self.assertLessEqual(finish, clock)
			else:
				self.assertIsNone(finish)

		by_age = {age: ms for ms, age in ages}
		expected_grants = {}
		if name_is_sibro and path.stem == "1":
			expected_grants = {14: by_age["feudal"], 13: by_age["castle"], 12: by_age["imperial"]}
		if name_is_sibro and path.stem == "4":
			expected_grants = {
				55: by_age["feudal"],
				278: by_age["feudal"],
				182: by_age["castle"],
				279: by_age["castle"],
			}
		self.assertEqual(grants, expected_grants)
		if name_is_sibro and path.stem in ("3", "5"):
			self.assertEqual(
				rows(
					"SELECT unit_name FROM epoch_top_units WHERE match_player_id=? AND epoch_name='dark' ORDER BY rank"
				),
				[("Militia",)],
			)
		if name_is_sibro:
			# Reviewed examples. Assert the estimate and the raw click separately.
			finishes = dict(
				rows("SELECT tech_id,finished_at_ms FROM researches WHERE match_player_id=?")
			)
			if path.stem == "1":
				self.assertEqual(
					rows("""SELECT started_at_ms,finished_at_ms FROM researches
					WHERE match_player_id=? AND tech_id=75"""),
					[(finishes[77], None)],
				)
				self.assertLessEqual(abs(finishes[74] - 2188000), 2000)
			elif path.stem == "3":
				for tech, seconds in [
					(213, 1725),
					(100, 1702),
					(435, 2676),
					(254, 2721),
					(67, 2866),
				]:
					self.assertLessEqual(abs(finishes[tech] - seconds * 1000), 2000)
			elif path.stem == "4":
				for tech, seconds in [(213, 1300), (231, 2089), (197, 2179), (215, 2185)]:
					self.assertLessEqual(abs(finishes[tech] - seconds * 1000), 2000)
			elif path.stem == "5":
				self.assertLessEqual(abs(finishes[200] - 1528000), 2000)
		for (start, name), (end, _) in pairwise(sorted(ages) + [(duration, None)]):
			active = [(k, p) for t, k, p in orders if start <= t < end]
			freq = Counter()
			for k, p in active:
				if (
					k == "DeQueue"
					and p["amount"] > 0
					and p["unit_id"] in UNIT_NAMES
					and p["unit_id"] not in NON_COMBAT_UNITS
				):
					freq[p["unit_id"]] += p["amount"]
			combined = Counter()
			ids_by_name = {}
			for unit_id, count in freq.items():
				unit_name = UNIT_NAMES[unit_id]
				combined[unit_name] += count
				ids_by_name[unit_name] = min(ids_by_name.get(unit_name, unit_id), unit_id)
			expected = sorted(combined, key=lambda name: (-combined[name], ids_by_name[name]))[:3]
			actual = conn.execute(
				"SELECT unit_name FROM epoch_top_units WHERE match_player_id=? AND epoch_name=? ORDER BY rank",
				(mid, name),
			)
			self.assertEqual([x[0] for x in actual], expected)
			if expected:
				self.assertIn("Most queued military units: " + ", ".join(expected), output)
		self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
