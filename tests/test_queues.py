"""Small independent examples for building attribution and timing evidence."""

import unittest

from aoe2_replay.replay.models import GameEvent, PlayerInfo, ReplayData
from aoe2_replay.replay.research import research_attempts


def research(ms, tech, *ids):
	return GameEvent(
		ms,
		"Research",
		{"technology_type": tech, "building_id": ids[-1], "building_ids": list(ids)},
		ms,
	)


def age(ms, name):
	return GameEvent(ms, "SystemAge", {"age": name}, ms, "system")


def attempts(*events, duration=300000, civ=2, standard=True, build=188329):
	game = ReplayData(
		"match",
		"fixture",
		"2026-01-01",
		duration,
		PlayerInfo("P", 1, civ, "fixture"),
		list(events),
		game_build=build,
		standard_rules=standard,
	)
	return research_attempts(game)


class QueueTests(unittest.TestCase):
	def test_two_blacksmiths_and_cutoff(self):
		first, second, parallel = attempts(
			research(1000, 77, 5), research(1420, 75, 5), research(1500, 67, 6), duration=160000
		)
		self.assertEqual(first.finished_at_ms, 71000)
		self.assertEqual((second.clicked_at_ms, second.started_at_ms), (1420, 71000))
		self.assertEqual((second.status, second.finished_at_ms), ("unfinished", None))
		self.assertEqual((parallel.started_at_ms, parallel.finished_at_ms), (1500, 51500))

	def test_never_started(self):
		_, second = attempts(research(100, 77, 5), research(200, 75, 5), duration=40000)
		self.assertEqual(
			(second.status, second.started_at_ms, second.finished_at_ms), ("unfinished", None, None)
		)

	def test_multi_selection_does_not_identify_a_single_queue(self):
		rows = attempts(research(1000, 197, 1, 2, 3), research(1210, 215, 1, 2, 3))
		self.assertEqual(
			[(r.building_id, r.finished_at_ms) for r in rows], [(None, 36000), (None, 41210)]
		)
		(row,) = attempts(
			research(1000, 182, 1, 2),
			GameEvent(2000, "Order", {"order_type": "Unqueue", "object_ids": [1]}, 2),
		)
		self.assertEqual(row.status, "unknown")

	def test_queue_released_on_explicit_cancellation(self):
		first, second = attempts(
			research(10, 67, 5),
			research(20, 68, 5),
			GameEvent(
				5000,
				"Order",
				{"order_type": "Unqueue", "object_ids": [5], "technology_type": 67},
				3,
			),
		)
		self.assertEqual(first.status, "cancelled")
		self.assertEqual((second.started_at_ms, second.finished_at_ms), (5000, 80000))

	def test_deletion_interrupts_active_and_waiting_jobs_only(self):
		rows = attempts(
			research(1000, 67, 5),
			research(2000, 68, 5),
			research(3000, 75, 5),
			research(4000, 76, 6),
			GameEvent(52000, "Delete", {"unit_ids": [5]}, 5),
		)
		self.assertEqual(
			[r.status for r in rows], ["completed", "cancelled", "cancelled", "completed"]
		)
		self.assertIsNone(rows[2].finished_at_ms)

	def test_ambiguous_unqueue_during_delayed_work(self):
		rows = attempts(
			research(1000, 67, 5),
			research(2000, 68, 5),
			GameEvent(80000, "Order", {"order_type": "Unqueue", "object_ids": [5]}, 3),
		)
		self.assertEqual([r.status for r in rows], ["completed", "unknown"])

	def test_waiting_slot_needs_supporting_evidence(self):
		request = research(1000, 100, 5)
		unit = GameEvent(3000, "DeQueue", {"building_ids": [5], "amount": 1, "unit_id": 4}, 3)
		cancel = GameEvent(
			5000, "Order", {"order_type": "Unqueue", "object_ids": [5], "unknown5": 1}, 4
		)
		self.assertEqual(attempts(request, cancel)[0].status, "unknown")
		self.assertEqual(attempts(request, unit, cancel, build=123)[0].status, "unknown")
		self.assertEqual(attempts(request, unit, cancel)[0].status, "completed")

	def test_villagers_during_age_advance(self):
		rows = attempts(
			research(1000, 101, 5),
			GameEvent(2000, "DeQueue", {"building_ids": [5], "unit_id": 83, "amount": 2}, 2),
			age(131000, "feudal"),
			GameEvent(
				132000, "Order", {"order_type": "Unqueue", "object_ids": [5], "unknown5": 1}, 4
			),
			research(133000, 213, 5),
			civ=39,
		)
		self.assertEqual((rows[-1].started_at_ms, rows[-1].finished_at_ms), (156000, 231000))

	def test_bohemian_monks(self):
		monks = GameEvent(1000, "DeQueue", {"building_ids": [5], "unit_id": 125, "amount": 2}, 1)
		self.assertEqual(attempts(monks, research(2000, 231, 5), civ=39)[0].started_at_ms, 103000)
		self.assertEqual(attempts(monks, research(2000, 231, 6), civ=39)[0].started_at_ms, 2000)

	def test_grants_require_observed_age_and_standard_rules(self):
		notice = age(140000, "feudal")
		self.assertEqual([r.tech_id for r in attempts(research(1000, 101, 5))], [101])
		self.assertEqual([r.tech_id for r in attempts(notice, standard=False)], [101])
		self.assertEqual([r.tech_id for r in attempts(notice, civ=5)], [101])
		_, grant = attempts(notice)
		self.assertEqual(
			(grant.tech_id, grant.timing_source, grant.finished_at_ms), (14, "automatic", 140000)
		)
		self.assertIsNone(grant.event_seq)
		self.assertIsNone(grant.clicked_at_ms)
		self.assertIsNone(grant.building_id)
		self.assertEqual(len(attempts(notice, research(150000, 14, 9))), 2)

	def test_cancelled_attempt_does_not_hide_automatic_grant(self):
		rows = attempts(
			research(1000, 14, 9),
			GameEvent(
				2000,
				"Order",
				{"order_type": "Unqueue", "object_ids": [9], "technology_type": 14},
				2,
			),
			age(140000, "feudal"),
		)
		self.assertEqual(
			[(r.tech_id, r.status, r.timing_source) for r in rows],
			[
				(14, "cancelled", None),
				(101, "completed", "observed"),
				(14, "completed", "automatic"),
			],
		)
