"""Research clicks and age notifications have different evidentiary value."""

from .catalog import TECH_CATALOG
from .constants import AGE_TECHS, AGES
from .models import Epoch, ReplayData, Research

AGE_IDS = {age: tech for tech, age in AGE_TECHS.items()}


def research_attempts(replay: ReplayData, warnings: list[str]) -> list[Research]:
	# A technology can be clicked repeatedly and even at different buildings.
	# Keep the latest request per technology, independent of the APM stream.
	pending: dict[int, Research] = {}
	completed: list[Research] = []
	reached = {replay.initial_age}
	for e in replay.events:
		p = e.payload
		if e.cmd_type == "Research":
			tech = p["technology_type"]
			if tech in AGE_TECHS and AGE_TECHS[tech] in reached:
				continue
			name, category, duration = TECH_CATALOG.get(tech, (f"Tech #{tech}", "other", None))
			building = p.get("building_id")
			ids = p.get("building_ids") or []
			if building is None and len(ids) == 1:
				building = ids[0]
			row = Research(e.seq, tech, name, category, building, e.time_ms)
			pending[tech] = row
			if tech not in AGE_TECHS and duration and duration > 0:
				end = e.time_ms + round(duration * 1000)
				if end <= replay.duration_ms:
					row.finished_at_ms = end
					row.outcome = "estimated"
		elif e.cmd_type == "Order" and p.get("order_type") == "Unqueue":
			ids = p.get("object_ids") or []
			if len(ids) != 1:
				continue
			tech = p.get("technology_type")
			if tech is None:
				# A building-only unqueue could refer to a unit. Withhold an
				# overlapping estimate but retain the click for a later age event.
				for row in pending.values():
					if (
						row.building_id == ids[0]
						and row.finished_at_ms is not None
						and row.finished_at_ms > e.time_ms
					):
						row.outcome = "unresolved"
						row.finished_at_ms = None
				continue
			row = pending.get(tech)
			if row and row.building_id == ids[0]:
				row.outcome = "cancelled"
				row.finished_at_ms = None
				completed.append(pending.pop(tech))
		elif e.cmd_type == "SystemAge" and e.source == "system":
			age = p["age"]
			if age in reached:
				continue
			tech = AGE_IDS[age]
			# Ignore a stale later-age chat when the recording subsequently
			# announces an earlier age (observed near the start of replay 3).
			if any(
				other.cmd_type == "SystemAge"
				and other.source == "system"
				and other.time_ms > e.time_ms
				and AGES.index(other.payload["age"]) < AGES.index(age)
				and other.payload["age"] not in reached
				for other in replay.events
			):
				warnings.append(f"Ignored out-of-order {age} notification at {e.time_ms} ms.")
				continue
			reached.add(age)
			row = pending.pop(tech, None)
			if row is None:
				row = Research(e.seq, tech, TECH_CATALOG[tech][0], "age")
			completed.append(row)
			row.finished_at_ms = e.time_ms
			row.outcome = "observed"
	rows = sorted(
		[*completed, *pending.values()],
		key=lambda row: (
			row.clicked_at_ms if row.clicked_at_ms is not None else row.finished_at_ms,
			row.event_seq,
		),
	)
	# Preserve the requested last-click estimate. Avoid silently presenting
	# two simultaneous estimates at the same building as independent starts.
	busy_until: dict[int, int] = {}
	overlaps = []
	for row in rows:
		if row.building_id is None or row.clicked_at_ms is None or row.finished_at_ms is None:
			continue
		prior_end = busy_until.get(row.building_id, 0)
		if row.outcome == "estimated" and row.clicked_at_ms < prior_end:
			overlaps.append(row.tech_name)
		busy_until[row.building_id] = max(prior_end, row.finished_at_ms)
	if overlaps:
		warnings.append(
			"Research at the same building overlaps. Queue delays may affect "
			+ ", ".join(overlaps)
			+ "."
		)
	return rows


def age_intervals(replay: ReplayData, rows: list[Research], warnings: list[str]) -> list[Epoch]:
	if not replay.initial_age:
		return []
	current = replay.initial_age
	start, source = 0, "initial"
	epochs = []
	for tech, age in AGE_TECHS.items():
		if AGES.index(age) <= AGES.index(current):
			continue
		attempts = [r for r in rows if r.tech_id == tech and r.outcome != "cancelled"]
		finished = [r for r in attempts if r.outcome == "observed"]
		if len(finished) != 1:
			if attempts or any(r.tech_id in AGE_TECHS and r.tech_id > tech for r in rows):
				warnings.append(f"Uncertain {age} transition. Withholding affected age statistics.")
				return epochs
			break
		change = finished[0]
		end = change.finished_at_ms
		if end is None or not start < end <= replay.duration_ms:
			warnings.append(f"Invalid {age} interval. Withholding affected age statistics.")
			return epochs
		epochs.append(Epoch(current, start, end, source))
		start, source, current = end, change.outcome, age
	if start < replay.duration_ms:
		epochs.append(Epoch(current, start, replay.duration_ms, source))
	return epochs
