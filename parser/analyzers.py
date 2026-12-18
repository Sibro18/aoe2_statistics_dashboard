"""Metrics over the time-ordered, player-specific replay stream."""

import math
from statistics import median

from .activity import activity
from .constants import (
	BUILDING_FARM,
	SPAM_COMMAND_TYPES,
	SPAM_DIST_THRESHOLD_TILES,
	SPAM_TIME_THRESHOLD_MS,
)
from .models import Analysis, Apm, FarmTiming, GameEvent, ReplayData
from .research import age_intervals, research_attempts
from .units import queue_rankings, walking_time


def repeated(previous: GameEvent | None, current: GameEvent) -> bool:
	if (
		not previous
		or current.cmd_type not in SPAM_COMMAND_TYPES
		or previous.cmd_type != current.cmd_type
	):
		return False
	if not 0 <= current.time_ms - previous.time_ms < SPAM_TIME_THRESHOLD_MS:
		return False
	a, b = previous.payload, current.payload
	actors = set(a.get("unit_ids") or ())
	if not actors or actors != set(b.get("unit_ids") or ()):
		return False
	targets = [p.get("target_id") for p in (a, b)]
	if any(t is not None and t >= 0 for t in targets):
		return targets[0] == targets[1]
	if any(p.get(axis) is None for p in (a, b) for axis in ("x", "y")):
		return False
	return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < SPAM_DIST_THRESHOLD_TILES


def analyze_apm(replay: ReplayData) -> Apm:
	n = replay.duration_ms // 60000
	if not n:
		return Apm()
	raw, effective = [0] * n, [0] * n
	previous = None
	for event in replay.events:
		if event.source != "action" or not 0 <= event.minute < n:
			continue
		raw[event.minute] += 1
		if not repeated(previous, event):
			effective[event.minute] += 1
		previous = event
	a, e = median(raw), median(effective)
	return Apm(min(raw), max(raw), a, min(effective), max(effective), e, e / a if a else None)


def farm_timings(replay: ReplayData) -> list[FarmTiming]:
	rows = []
	for event in replay.events:
		if event.cmd_type != "Build" or event.source != "action":
			continue
		if event.payload.get("building_id") is None:
			# The loader warns about this error. Later ordinals are ambiguous.
			break
		if event.payload["building_id"] == BUILDING_FARM:
			rows.append(FarmTiming(len(rows) + 1, event.seq, event.time_ms))
			if len(rows) == 15:
				break
	return rows


def analyze(replay: ReplayData) -> Analysis:
	result = Analysis(
		apm=analyze_apm(replay), farm_timings=farm_timings(replay), warnings=list(replay.warnings)
	)
	result.researches = research_attempts(replay, result.warnings)
	result.epochs = age_intervals(replay, result.researches, result.warnings)
	result.movement = walking_time(replay)
	result.units = queue_rankings(replay, result.epochs, result.warnings)
	result.activity = activity(replay, result.epochs)
	return result
