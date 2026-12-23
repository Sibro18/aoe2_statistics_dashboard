"""Metrics over the time-ordered, player-specific replay stream."""

import math
from dataclasses import replace
from statistics import median

from .constants import (
	SPAM_COMMAND_TYPES,
	SPAM_DIST_THRESHOLD_TILES,
	SPAM_TIME_THRESHOLD_MS,
)
from .farms import FarmAnalyzer, farm_timings  # noqa: F401
from .models import Analysis, Apm, GameEvent, ReplayData
from .research import age_intervals, research_attempts
from .units import queue_rankings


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


def analyze_apm(
	replay: ReplayData,
	farm_analyzer: FarmAnalyzer | None = None,
	deferred: list[GameEvent] | None = None,
) -> Apm:
	n = replay.duration_ms // 60000
	raw, effective = [0] * n, [0] * n
	previous = None
	for event in replay.events:
		if farm_analyzer is not None:
			farm_analyzer.process_event(event)
		if deferred is not None and event.cmd_type in (
			"Research",
			"Order",
			"SystemAge",
			"DeQueue",
			"Delete",
		):
			deferred.append(event)
		if event.source != "action" or not 0 <= event.minute < n:
			continue
		raw[event.minute] += 1
		if not repeated(previous, event):
			effective[event.minute] += 1
		previous = event
	if not n:
		return Apm()
	a, e = median(raw), median(effective)
	return Apm(min(raw), max(raw), a, min(effective), max(effective), e)


def analyze(replay: ReplayData) -> Analysis:
	farms = FarmAnalyzer(replay.target_player.replay_slot)
	deferred: list[GameEvent] = []
	apm = analyze_apm(replay, farms, deferred)
	result = Analysis(apm=apm, farm_timings=farms.get_result(), farm_incomplete=farms.incomplete)
	# Age notices can occur out of order and queue rankings need the final age
	# boundaries. Revisit only relevant events after the single full-stream pass.
	analysis_replay = replace(replay, events=deferred)
	result.researches = research_attempts(analysis_replay)
	result.epochs = age_intervals(replay, result.researches)
	result.units = queue_rankings(analysis_replay, result.epochs)
	return result
