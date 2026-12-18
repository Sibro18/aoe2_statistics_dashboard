"""Conservative estimates from explicitly attributed orders."""

import math
from collections import Counter

from .catalog import UNIT_NAMES
from .constants import NON_COMBAT_UNITS, UNIT_VILLAGER, VILLAGER_BASE_SPEED
from .models import Epoch, Movement, RankedUnit, ReplayData


def walking_time(replay: ReplayData) -> Movement:
	"""Attribute a destination to its issue time, then cap at the next known interrupt."""
	result = Movement()
	known = set()
	tracked = set()
	positions = {}
	pending = {}
	total = 0.0

	def finish(uid, end):
		nonlocal total
		if uid in pending:
			start, seconds = pending.pop(uid)
			total += min(seconds, (end - start) / 1000)
			result.segment_count += 1

	for event in replay.events:
		kind, p = event.cmd_type, event.payload
		if kind not in ("Move", "Interact", "Build", "Stop", "Delete", "Death", "Conversion"):
			continue
		for uid in set(p.get("unit_ids") or []):
			finish(uid, event.time_ms)
			if kind in ("Death", "Conversion", "Delete"):
				known.discard(uid)
				positions.pop(uid, None)
				continue
			if kind == "Build" or p.get("actor_type") == UNIT_VILLAGER:
				known.add(uid)
			if uid not in known:
				continue
			if kind == "Stop" or not all(
				isinstance(p.get(k), (int, float)) and math.isfinite(p[k]) for k in ("x", "y")
			):
				positions.pop(uid, None)
				continue
			tracked.add(uid)
			here = (p["x"], p["y"])
			if uid in positions:
				speed = p.get("villager_speed")
				if not speed or speed <= 0:
					result.used_base_speed = True
					speed = VILLAGER_BASE_SPEED
				pending[uid] = (event.time_ms, math.dist(positions[uid], here) / speed)
			positions[uid] = here
	for uid in list(pending):
		finish(uid, replay.duration_ms)
	result.tracked_villagers = len(tracked)
	if result.segment_count:
		result.estimated_walk_sec = total
	return result


def queue_rankings(
	replay: ReplayData, epochs: list[Epoch], warnings: list[str]
) -> list[RankedUnit]:
	"""Rank military types by command frequency, regardless of batch size."""
	ranked = []
	unknown = set()
	for ep in epochs:
		if ep.epoch_name not in ("feudal", "castle", "imperial"):
			continue
		frequency = Counter()
		for event in replay.events:
			if event.cmd_type != "DeQueue" or not ep.start_ms <= event.time_ms < ep.end_ms:
				continue
			unit = event.payload["unit_id"]
			if event.payload["amount"] <= 0 or unit in NON_COMBAT_UNITS:
				continue
			if unit not in UNIT_NAMES:
				unknown.add(unit)
				continue
			frequency[unit] += 1
		top = sorted(frequency, key=lambda uid: (-frequency[uid], uid))[:3]
		for rank, uid in enumerate(top, 1):
			ranked.append(RankedUnit(ep.epoch_name, rank, uid, UNIT_NAMES[uid]))
	if unknown:
		warnings.append(f"Unclassified units omitted from rankings: {sorted(unknown)}.")
	return ranked
