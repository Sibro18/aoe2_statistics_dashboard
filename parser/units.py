"""Military queue rankings by observed age interval."""

from collections import Counter

from .catalog import UNIT_NAMES
from .constants import NON_COMBAT_UNITS
from .models import Epoch, RankedUnit, ReplayData


def queue_rankings(replay: ReplayData, epochs: list[Epoch]) -> list[RankedUnit]:
	"""Rank military types by units requested in positive queue commands."""
	ranked = []
	for ep in epochs:
		if ep.epoch_name not in ("dark", "feudal", "castle", "imperial"):
			continue
		frequency = Counter()
		unit_ids = {}
		for event in replay.events:
			if event.cmd_type != "DeQueue" or not ep.start_ms <= event.time_ms < ep.end_ms:
				continue
			unit = event.payload["unit_id"]
			if event.payload["amount"] <= 0 or unit in NON_COMBAT_UNITS:
				continue
			if unit not in UNIT_NAMES:
				continue
			name = UNIT_NAMES[unit]
			frequency[name] += event.payload["amount"]
			unit_ids[name] = min(unit_ids.get(name, unit), unit)
		top = sorted(frequency, key=lambda name: (-frequency[name], unit_ids[name]))[:3]
		for rank, name in enumerate(top, 1):
			ranked.append(RankedUnit(ep.epoch_name, rank, unit_ids[name], name))
	return ranked
