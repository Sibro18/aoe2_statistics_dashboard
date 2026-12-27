"""Estimate farm placements from nearby build orders in replay time."""

import math
from dataclasses import dataclass

from .binary_decoder import decode_build
from .constants import BUILDING_FARM
from .models import FarmTiming, GameEvent, ReplayData


@dataclass
class _FarmCandidate:
	x: float
	y: float
	first_ms: int
	last_ms: int
	event_seq: int
	clicks: int = 1


class FarmAnalyzer:
	"""Collect one player's farm orders, then apply the location heuristic."""

	def __init__(self, player_slot: int):
		self.player_slot = player_slot
		self.orders: list[tuple[int, int, float, float]] = []
		self.incomplete = False

	def process_event(self, event: GameEvent) -> None:
		if event.cmd_type != "Build" or event.source != "action":
			return
		payload = event.payload
		if not isinstance(payload, dict):
			self.incomplete = True
			return
		player = payload.get("player_id")
		if player is not None and player != self.player_slot:
			return
		building = payload.get("building_id")
		if building is not None and building != BUILDING_FARM:
			return
		x, y = payload.get("x"), payload.get("y")
		if building is None or x is None or y is None:
			try:
				decoded = decode_build(payload["data"])
			except (KeyError, TypeError, ValueError, OverflowError):
				self.incomplete = True
				return
			building, x, y = decoded["building_id"], decoded["x"], decoded["y"]
		if building != BUILDING_FARM:
			return
		try:
			valid = math.isfinite(x) and math.isfinite(y)
		except (TypeError, ValueError, OverflowError):
			valid = False
		if not valid:
			self.incomplete = True
			return
		self.orders.append((event.time_ms, event.seq, x, y))

	def get_result(self) -> list[FarmTiming]:
		# Group chronological orders even if a caller supplied an unsorted stream.
		candidates: list[_FarmCandidate] = []
		for time_ms, event_seq, x, y in sorted(self.orders):
			for i, candidate in enumerate(candidates):
				if math.hypot(x - candidate.x, y - candidate.y) >= 2.0:
					continue
				delta = time_ms - candidate.last_ms
				if delta < 15000:
					candidate.last_ms = time_ms
					candidate.clicks += 1
					break
				if delta <= 360000:
					if candidate.clicks >= 3:
						candidates[i] = _FarmCandidate(x, y, time_ms, time_ms, event_seq)
					break
			else:
				candidates.append(_FarmCandidate(x, y, time_ms, time_ms, event_seq))
		valid = sorted(
			(candidate for candidate in candidates if candidate.clicks <= 2),
			key=lambda candidate: (candidate.first_ms, candidate.event_seq),
		)[:15]
		return [
			FarmTiming(n, candidate.event_seq, candidate.first_ms)
			for n, candidate in enumerate(valid, 1)
		]


def farm_timings(replay: ReplayData) -> list[FarmTiming]:
	"""Analyze a participant stream. Results are estimates, not confirmations."""
	analyzer = FarmAnalyzer(replay.target_player.replay_slot)
	for event in replay.events:
		analyzer.process_event(event)
	return analyzer.get_result()
