"""Boundary cases for the supplied farm-placement heuristic."""

import unittest

from aoe2_replay.replay.farms import farm_timings
from aoe2_replay.replay.models import GameEvent, PlayerInfo, ReplayData


def farm(t, seq, x=10.0, y=10.0):
	return GameEvent(t, "Build", {"building_id": 50, "x": x, "y": y}, seq)


def estimate(*events):
	r = ReplayData(
		"game", "file", "2026-01-01", 1000000, PlayerInfo("P", 1, 1, "Britons"), list(events)
	)
	return [(x.event_seq, x.issued_at_ms) for x in farm_timings(r)]


class FarmHeuristicTests(unittest.TestCase):
	def test_one_or_two_nearby_clicks_keep_first_time(self):
		self.assertEqual(estimate(farm(1000, 1), farm(2000, 2, 11.9)), [(1, 1000)])
		self.assertEqual(estimate(farm(1000, 1), farm(2000, 2, 12.0)), [(1, 1000), (2, 2000)])

	def test_three_rapid_clicks_remove_candidate(self):
		self.assertEqual(estimate(farm(1000, 1), farm(2000, 2), farm(3000, 3)), [])

	def test_later_click_resets_a_rejected_candidate(self):
		self.assertEqual(
			estimate(farm(1000, 1), farm(2000, 2), farm(3000, 3), farm(18000, 4)), [(4, 18000)]
		)

	def test_15_and_360_second_boundaries(self):
		self.assertEqual(estimate(farm(1000, 1), farm(16000, 2)), [(1, 1000)])
		self.assertEqual(estimate(farm(1000, 1), farm(361000, 2)), [(1, 1000)])
		self.assertEqual(estimate(farm(1000, 1), farm(361001, 2)), [(1, 1000), (2, 361001)])

	def test_later_clicks_can_change_first_fifteen(self):
		events = [farm(1000 + i, i + 1, x=i * 4.0) for i in range(16)]
		events.extend([farm(2000, 17, x=0), farm(3000, 18, x=0)])
		result = estimate(*events)
		self.assertEqual(len(result), 15)
		self.assertEqual(result[0], (2, 1001))
		self.assertEqual(result[-1], (16, 1015))

	def test_missing_coordinates_do_not_stop_assignment(self):
		bad = GameEvent(2000, "Build", {"building_id": 50}, 2)
		self.assertEqual(estimate(farm(1000, 1), bad, farm(3000, 3, 30)), [(1, 1000), (3, 3000)])

	def test_out_of_order_input_is_grouped_chronologically(self):
		self.assertEqual(estimate(farm(2000, 2), farm(1000, 1)), [(1, 1000)])
		self.assertEqual(estimate(farm(2000, 2), farm(1000, 1), farm(3000, 3)), [])

	def test_mixed_players_are_filtered(self):
		other = GameEvent(500, "Build", {"player_id": 2, "building_id": 50, "x": 50, "y": 50}, 1)
		own = GameEvent(1000, "Build", {"player_id": 1, "building_id": 50, "x": 10, "y": 10}, 2)
		self.assertEqual(estimate(other, own), [(2, 1000)])

	def test_other_players_bad_payload_does_not_mark_coverage_incomplete(self):
		from aoe2_replay.replay.analyzers import analyze

		r = ReplayData(
			"game",
			"file",
			"2026-01-01",
			100000,
			PlayerInfo("P", 1, 1, "Britons"),
			[GameEvent(1000, "Build", {"player_id": 2, "data": [1]}, 1), farm(2000, 2)],
		)
		result = analyze(r)
		self.assertFalse(result.farm_incomplete)
		self.assertEqual([x.issued_at_ms for x in result.farm_timings], [2000])

	def test_raw_build_payload_and_malformed_orders(self):
		import struct

		from aoe2_replay.replay.analyzers import analyze

		def raw(t, seq, player, data):
			return GameEvent(t, "Build", {"player_id": player, "data": list(data)}, seq)

		data = struct.pack("<IffI", 1, 20.5, 30.5, 50) + bytes(12) + struct.pack("<I", 42)
		r = ReplayData(
			"game",
			"file",
			"2026-01-01",
			100000,
			PlayerInfo("P", 1, 1, "Britons"),
			[raw(1000, 1, 2, b"bad"), raw(2000, 2, 1, b"bad"), raw(3000, 3, 1, data)],
		)
		result = analyze(r)
		self.assertTrue(result.farm_incomplete)
		self.assertEqual([(x.event_seq, x.issued_at_ms) for x in result.farm_timings], [(3, 3000)])
		import contextlib
		import io

		from aoe2_replay.cli.main import report

		output = io.StringIO()
		with contextlib.redirect_stdout(output):
			report(r, result, 1, "P")
		self.assertIn("Farm estimates are incomplete", output.getvalue())

	def test_nonfinite_and_non_numeric_coordinates_do_not_stop_assignment(self):
		bad_nan = farm(2000, 2, float("nan"))
		bad_type = farm(2500, 3, "invalid")
		self.assertEqual(
			estimate(farm(1000, 1), bad_nan, bad_type, farm(3000, 4, 30)), [(1, 1000), (4, 3000)]
		)

	def test_short_match_still_collects_farms(self):
		from aoe2_replay.replay.analyzers import analyze

		r = ReplayData(
			"game",
			"file",
			"2026-01-01",
			30000,
			PlayerInfo("P", 1, 1, "Britons"),
			[farm(1000, 1)],
		)
		result = analyze(r)
		self.assertIsNone(result.apm.apm_median)
		self.assertEqual([x.issued_at_ms for x in result.farm_timings], [1000])

	def test_full_event_stream_is_read_once(self):
		from aoe2_replay.replay.analyzers import analyze

		class ReadOnce:
			def __init__(self, events):
				self.events = events
				self.used = False

			def __iter__(self):
				if self.used:
					raise AssertionError("full event stream was read twice")
				self.used = True
				return iter(self.events)

		events = ReadOnce(
			[
				farm(1000, 1),
				GameEvent(2000, "SystemAge", {"age": "feudal"}, 2, "system"),
				GameEvent(3000, "Research", {"technology_type": 202, "building_id": 9}, 3),
				GameEvent(4000, "DeQueue", {"unit_id": 4, "amount": 1}, 4),
			]
		)
		r = ReplayData(
			"game", "file", "2026-01-01", 120000, PlayerInfo("P", 1, 5, "Japanese"), events
		)
		result = analyze(r)
		self.assertEqual([x.issued_at_ms for x in result.farm_timings], [1000])
		self.assertEqual([x.tech_id for x in result.researches], [101, 202])
		self.assertEqual([x.unit_name for x in result.units], ["Archer"])
