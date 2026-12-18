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

from main import import_path
from parser.catalog import TECH_CATALOG, UNIT_NAMES
from parser.constants import NON_COMBAT_UNITS

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "replays" / f"{stem}.aoe2record" for stem in ("1", "2", "3", "4", "test", "test2")]


def raw_orders(path, number):
	(chapter,) = aoe2rec_py.parse_rec(path.read_bytes())["chapters"]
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
						self.assertEqual(import_path(path, "Sibro", db), 0)
					with closing(sqlite3.connect(db)) as conn:
						self.check_recording(path, conn, out.getvalue())

	def check_recording(self, path, conn, output):
		mid, slot, number, duration = conn.execute(
			"SELECT id,player_number,color_number,duration_ms FROM matches WHERE file_name=?",
			(path.name,),
		).fetchone()

		def rows(sql):
			return conn.execute(sql, (mid,)).fetchall()

		expected = (2, 5) if path.stem in ("1", "2") else (1, 6)
		self.assertEqual((slot, number), expected)
		self.assertIn(f"Sibro (color P{number}, slot {slot})", output)
		clock, orders, notices = raw_orders(path, slot)
		self.assertEqual(duration, clock)
		stats = minute_stats(orders, duration // 60000)
		self.assertEqual(
			rows(
				"SELECT apm_min,apm_max,apm_median,eapm_min,eapm_max,eapm_median,apm_efficiency FROM apm WHERE match_id=?"
			),
			[(*stats, stats[5] / stats[2])],
		)
		self.assertIn(f"efficiency {stats[5] / stats[2]:.1%}", output)

		farms = [
			t
			for t, k, p in orders
			if k == "Build" and int.from_bytes(bytes(p["data"][12:16]), "little") == 50
		][:15]
		self.assertEqual(
			rows("SELECT farm_no,issued_at_ms FROM farm_timings WHERE match_id=? ORDER BY farm_no"),
			list(enumerate(farms, 1)),
		)
		clicks = {p["technology_type"]: t for t, k, p in orders if k == "Research"}
		self.assertEqual(
			dict(rows("SELECT tech_id,clicked_at_ms FROM researches WHERE match_id=?")), clicks
		)
		for tech, finish, outcome in rows(
			"SELECT tech_id,finished_at_ms,outcome FROM researches WHERE match_id=?"
		):
			if tech in (101, 102, 103):
				self.assertEqual(outcome, "observed")
				self.assertIn(
					({101: "feudal", 102: "castle", 103: "imperial"}[tech], finish), notices
				)
			elif outcome == "estimated":
				self.assertEqual(finish, clicks[tech] + TECH_CATALOG[tech][2] * 1000)
				self.assertLessEqual(finish, clock)
			else:
				self.assertIsNone(finish)

		epochs = rows(
			"SELECT epoch_name,start_ms,end_ms,military_actions+eco_actions+other_actions FROM match_epochs WHERE match_id=? ORDER BY start_ms"
		)
		self.assertEqual(sum(end - start for _, start, end, _ in epochs), duration)
		for name, start, end, total in epochs:
			active = [(k, p) for t, k, p in orders if start <= t < end]
			self.assertEqual(total, len(active))
			if name == "dark":
				continue
			self.assertIn((name, start), notices)
			freq = Counter(
				p["unit_id"]
				for k, p in active
				if k == "DeQueue"
				and p["amount"] > 0
				and p["unit_id"] in UNIT_NAMES
				and p["unit_id"] not in NON_COMBAT_UNITS
			)
			expected = [UNIT_NAMES[u] for u in sorted(freq, key=lambda i: (-freq[i], i))[:3]]
			actual = conn.execute(
				"SELECT unit_name FROM epoch_top_units WHERE match_id=? AND epoch_name=? ORDER BY rank",
				(mid, name),
			)
			self.assertEqual([x[0] for x in actual], expected)
			if expected:
				self.assertIn("Most queued military units: " + ", ".join(expected), output)
		self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
