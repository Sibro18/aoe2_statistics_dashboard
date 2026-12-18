"""Experimental action classification. No labels are enabled by default."""

from collections import Counter

from .catalog import TECH_CATALOG, UNIT_NAMES
from .constants import BUILDING_FARM, ECONOMIC_UNITS, NON_COMBAT_UNITS
from .models import Activity, Epoch, GameEvent, ReplayData

TACTICAL = {"Stance", "Formation", "Patrol"}
DIRECTED = {"Move", "Interact", "Guard", "Follow", "Stop"}
# Only dedicated economic and combat structures. Mixed-use sites stay unknown.
ECO_BUILDINGS = {BUILDING_FARM, 68, 84, 562, 584}
MILITARY_BUILDINGS = {12, 49, 82, 87, 101, 209}


def unit_role(unit_id):
	if unit_id in ECONOMIC_UNITS:
		return "eco"
	if unit_id in UNIT_NAMES and unit_id not in NON_COMBAT_UNITS:
		return "military"
	return "other"


def actor_roles(events: list[GameEvent]) -> tuple[set[int], set[int]]:
	"""Use evidence across a match. Exclude ambiguous IDs from both sets."""
	builders, military, uncertain = set(), set(), set()
	for event in events:
		ids = event.payload.get("unit_ids") or ()
		if event.cmd_type == "Build":
			builders.update(ids)
		elif event.cmd_type in TACTICAL:
			military.update(ids)
		elif event.cmd_type == "Conversion":
			uncertain.update(ids)
	return builders - military - uncertain, military - builders - uncertain


def classify(event: GameEvent, builders: set[int], military: set[int]) -> str:
	p = event.payload
	if event.cmd_type == "DeQueue":
		return unit_role(p["unit_id"])
	if event.cmd_type == "Research":
		category = TECH_CATALOG.get(p["technology_type"], (None, "other", None))[1]
		return category if category in ("military", "eco") else "other"
	if event.cmd_type == "Build":
		if p.get("building_id") in ECO_BUILDINGS:
			return "eco"
		if p.get("building_id") in MILITARY_BUILDINGS:
			return "military"
	if event.cmd_type in TACTICAL or event.cmd_type in DIRECTED:
		ids = set(p.get("unit_ids") or ())
		if ids and ids <= military:
			return "military"
		if ids and ids <= builders:
			return "eco"
	if event.cmd_type in ("Buy", "Sell", "BackToWork"):
		return "eco"
	return "other"


def activity(replay: ReplayData, epochs: list[Epoch]) -> Activity:
	"""Count every raw player action once, including any gaps in age coverage."""
	total = Counter()
	by_age = {ep.epoch_name: Counter() for ep in epochs}
	builders, military = actor_roles(replay.events)
	for e in replay.events:
		if e.source != "action":
			continue
		category = classify(e, builders, military)
		total[category] += 1
		for ep in epochs:
			if ep.start_ms <= e.time_ms < ep.end_ms:
				by_age[ep.epoch_name][category] += 1
				break
	for ep in epochs:
		counts = by_age[ep.epoch_name]
		ep.military_actions = counts["military"]
		ep.eco_actions = counts["eco"]
		ep.other_actions = counts["other"]
	return Activity(**total)
