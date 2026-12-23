import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from aoe2_replay.replay.analyzers import analyze
from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.replay.models import GameEvent, PlayerInfo, ReplayData
from aoe2_replay.cli.calibrate import compare, reviews, time_matches


class CalibrationTests(unittest.TestCase):
	def test_alignment_is_one_to_one(self):
		self.assertEqual(time_matches([100, 100, 5000], [100, 3000]), 2)
		self.assertEqual(time_matches([1000, 4000], [0, 10, 4100]), 2)
		self.assertEqual(time_matches([1000, 4000], []), 0)

	def test_review_labels(self):
		notes = """# 3.aoe2record
| Halbardier | ~60:05 | ~60:55 |
| Blast Furnance | ~60:56 | Games ended before researched |
| 1 | ~10:12 |
# 6.aoe2record (shallow)
"""
		first, second = reviews(notes)
		self.assertEqual(first[1], {1: 612000})
		self.assertEqual(first[2], {429: (3605000, 3655000), 75: (3656000, None)})
		self.assertFalse(second[2])

	def test_review_with_confirmed_unknown_finish(self):
		notes = "# 2.aoe2record\n| Bodkin Arrow | ~26:49 | completed, finish unknown |\n"
		self.assertEqual(next(reviews(notes))[2][200], (1609000, "completed_unknown"))

	def test_inconsistent_manual_time_and_wrong_replay(self):
		notes = """# 2.aoe2record
| Bodkin Arrow | ~26:49 | ~24:24 |
elo per start: 1568
"""
		r = ReplayData(
			"id",
			"2.aoe2record",
			"2026-01-02",
			1700000,
			PlayerInfo("Sibro", 1, 5, "Japanese", elo=1568),
			[GameEvent(1610000, "Research", {"technology_type": 200}, 1)],
		)
		with TemporaryDirectory() as tmp:
			db = MatchDatabase(Path(tmp) / "test.db")
			db.save_parsed_match(r, analyze(r))
			out = io.StringIO()
			with db.connect() as conn, redirect_stdout(out):
				compare(conn, notes, "Sibro", [])
				with self.assertRaisesRegex(ValueError, "rating differs"):
					compare(conn, notes.replace("1568", "1500"), "Sibro", [])
			self.assertIn("excluded inconsistent timing Bodkin Arrow", out.getvalue())
			self.assertIn("estimated finishes n=0", out.getvalue())
			self.assertIn("recorded clicks n=1 median=1.00s", out.getvalue())
