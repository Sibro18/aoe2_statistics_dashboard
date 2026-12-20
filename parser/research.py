"""Research clicks and age notifications have different evidentiary value."""

from dataclasses import dataclass

from .catalog import TECH_CATALOG
from .constants import AGE_TECHS, AGES
from .models import Epoch, ReplayData, Research

# The replay ID covers both Spies and Treason. Treason can be purchased repeatedly.
SPIES_OR_TREASON = 408
AGE_IDS = {age: tech for tech, age in AGE_TECHS.items()}


# Known technology locations. Never substitute a building type ID for a
# specific building object, and keep ambiguous or unmapped types nullable.
BUILDING_BY_TECH = {
	tech: building
	for building, technologies in {
		"Town Center": (8, 280, 22, 101, 102, 103, 213, 249),
		"Mill": (12, 13, 14),
		"Lumber Camp": (202, 203, 221),
		"Mining Camp": (55, 182, 278, 279),
		"Blacksmith": (67, 68, 74, 75, 76, 77, 80, 81, 82, 199, 200, 201, 211, 212, 219),
		"Barracks": (885, 197, 207, 215, 222, 429),
		"Archery Range": (98, 100, 436, 437),
		"Stable": (526, 39, 209, 236, 254, 435),
		"Castle": (315, 504),
		"University": (47, 50, 51, 54, 93, 140, 322, 377),
		"Monastery": (230, 231, 233, 252, 316, 319, 438, 439, 441),
		"Siege Workshop": (96,),
		"Market": (15, 17, 23, 48),
	}.items()
	for tech in technologies
}


# Grants checked against the reviewed DE recordings. Keys are civ ID and age tech ID.
AGE_GRANTS = {
	2: {101: (14,), 102: (13,), 103: (12,)},  # Franks
	39: {101: (55, 278), 102: (182, 279)},  # Bohemians
}


def _add_grants(replay, rows):
	if not replay.standard_rules:
		return
	grants = AGE_GRANTS.get(replay.target_player.civilization, {})
	seen = {row.tech_id for row in rows if row.status != "cancelled"}
	for age in list(rows):
		if age.timing_source != "observed" or age.finished_at_ms is None:
			continue
		for tech in grants.get(age.tech_id, ()):
			if tech in seen:
				continue
			name, category, _ = TECH_CATALOG[tech]
			rows.append(
				Research(
					None,
					tech,
					name,
					category,
					building_type=BUILDING_BY_TECH[tech],
					started_at_ms=age.finished_at_ms,
					finished_at_ms=age.finished_at_ms,
					status="completed",
					timing_source="automatic",
				)
			)
			seen.add(tech)


def _building(payload):
	# A group selection can report the same primary ID for two parallel upgrades.
	ids = payload.get("building_ids") or []
	if len(ids) > 1 or (payload.get("selected") or 0) > 1:
		return None
	building = payload.get("building_id")
	if ids and building not in (None, -1, ids[0]):
		return None
	if ids:
		building = ids[0]
	return building if building is not None and building > 0 else None


@dataclass
class _Job:
	end: int
	research: Research | None = None  # None represents a nominal unit-training interval.


def _interrupt(row, status):
	row.status = status
	row.started_at_ms = row.finished_at_ms = row.timing_source = None


def _train(jobs, replay, event):
	"""Use only unit delays with a reviewed timing anchor and one known building."""
	unit = event.payload.get("unit_id")
	civ = replay.target_player.civilization
	head = jobs[0].research if jobs else None
	if unit == 83 and head and head.category == "age" and civ in (2, 5, 23, 39):
		# Count villagers ordered behind a known age transition. Early clicks
		# from the start of the game include failed requests and cannot be summed.
		duration = 25000
	elif unit == 125 and civ == 39:
		duration = 51000  # Bohemian monk before a monastery upgrade
	else:
		return
	for _ in range(min(event.payload["amount"], 15 - len(jobs))):
		jobs.append(_Job((jobs[-1].end if jobs else event.time_ms) + duration))


def _unqueue(jobs, candidates, position, last_unit, now):
	# A positive unknown5 appears to target a waiting slot on build 188329.
	# Require a later unit order too. This is a heuristic, not a decoded tech ID.
	waiting = isinstance(position, int) and position > 0
	for job in candidates:
		row = job.research
		if (
			job.end > now
			and row.timing_source == "estimated"
			and not (waiting and last_unit > row.clicked_at_ms)
		):
			_interrupt(row, "unknown")
	if not jobs:
		return
	if waiting and position < len(jobs) and all(j.research is None for j in jobs[position:]):
		# The remaining tail contains identical training intervals.
		jobs.pop()
		return
	head = jobs[0].research
	if waiting and head and len(jobs) == 1 and last_unit > head.clicked_at_ms:
		return
	for job in jobs:
		if job.research and job.research.timing_source == "estimated":
			_interrupt(job.research, "unknown")
	jobs[:] = [j for j in jobs if j.research and j.research.timing_source == "observed"]


def _schedule(replay, rows, cancellations):
	"""Replay retained clicks in order. Only unambiguous objects share a queue."""
	clicks = {
		(r.clicked_at_ms, r.event_seq, r.tech_id): r for r in rows if r.clicked_at_ms is not None
	}
	queues = {}
	candidates = {}
	last_unit_order = {}

	def active(building, now):
		jobs = queues.setdefault(building, [])
		while jobs and jobs[0].end <= now:
			jobs.pop(0)
		return jobs

	for e in replay.events:
		p, now = e.payload, e.time_ms
		if e.cmd_type == "Research":
			row = clicks.get((now, e.seq, p["technology_type"]))
			if row is None:
				continue
			jobs = active(row.building_id, now) if row.building_id is not None else []
			if row.category == "age":
				if row.timing_source == "observed":
					# The actual age notification supersedes estimated prior work.
					jobs[:] = [_Job(row.finished_at_ms, row)]
				continue
			duration = TECH_CATALOG.get(row.tech_id, (None, None, None))[2]
			if not duration:
				continue
			start = jobs[-1].end if jobs else now
			end = start + round(duration * 1000)
			if row.status == "cancelled":
				end = min(end, cancellations[row.event_seq])
				if end > start:
					jobs.append(_Job(end, row))
				continue
			row.timing_source = "estimated"
			row.started_at_ms = start if start < replay.duration_ms else None
			row.finished_at_ms = end if end <= replay.duration_ms else None
			row.status = "completed" if row.finished_at_ms is not None else "unfinished"
			job = _Job(end, row)
			jobs.append(job)
			if row.building_id is None:
				# Keep possible interruption evidence without blocking all selected queues.
				for b in p.get("building_ids") or []:
					candidates.setdefault(b, []).append(job)
		elif e.cmd_type == "DeQueue" and p.get("amount", 0) > 0:
			for b in p.get("building_ids") or []:
				last_unit_order[b] = now
			building = _building(p)
			if building is None or not replay.standard_rules:
				continue
			_train(active(building, now), replay, e)
		elif e.cmd_type == "Delete":
			for b in p.get("unit_ids", []):
				for job in active(b, now):
					if job.research and job.research.timing_source == "estimated":
						_interrupt(job.research, "cancelled")
				queues.pop(b, None)
				for job in candidates.pop(b, []):
					if job.end > now:
						_interrupt(job.research, "unknown")
		elif (
			e.cmd_type == "Order"
			and p.get("order_type") == "Unqueue"
			and p.get("technology_type") is None
		):
			ids = p.get("object_ids") or []
			if len(ids) != 1:
				continue
			b = ids[0]
			position = p.get("unknown5") if replay.game_build == 188329 else None
			_unqueue(
				active(b, now), candidates.get(b, []), position, last_unit_order.pop(b, -1), now
			)


def research_attempts(replay: ReplayData) -> list[Research]:
	# A technology can be clicked repeatedly and even at different buildings.
	# Keep the latest request per technology, independent of the APM stream.
	pending: dict[int, Research] = {}
	completed: list[Research] = []
	reached = {replay.initial_age}
	cancellations = {}
	for e in replay.events:
		p = e.payload
		if e.cmd_type == "Research":
			tech = p["technology_type"]
			if tech in AGE_TECHS and AGE_TECHS[tech] in reached:
				continue
			name, category, duration = TECH_CATALOG.get(tech, (f"Tech #{tech}", "other", None))
			building = _building(p)
			row = Research(e.seq, tech, name, category, building, e.time_ms)
			row.building_type = BUILDING_BY_TECH.get(tech)
			if tech == SPIES_OR_TREASON:
				previous = pending.get(tech)
				if previous and previous.clicked_at_ms + round(duration * 1000) <= e.time_ms:
					completed.append(previous)
			pending[tech] = row
		elif e.cmd_type == "Order" and p.get("order_type") == "Unqueue":
			ids = p.get("object_ids") or []
			if len(ids) != 1:
				continue
			tech = p.get("technology_type")
			row = pending.get(tech)
			if row and row.building_id == ids[0]:
				row.status = "cancelled"
				cancellations[row.event_seq] = e.time_ms
				completed.append(pending.pop(tech))
		elif e.cmd_type == "SystemAge" and e.source == "system":
			age = p["age"]
			if age in reached:
				continue
			tech = AGE_IDS[age]
			# Stray chat can announce Imperial at the start of a Dark Age
			# game. Require a plausible predecessor or supporting research.
			if replay.initial_age:
				previous_age = AGES[AGES.index(age) - 1]
				if AGES.index(age) <= AGES.index(replay.initial_age) or (
					previous_age not in reached
					and tech not in pending
					and AGE_IDS.get(previous_age) not in pending
				):
					continue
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
				continue
			reached.add(age)
			row = pending.pop(tech, None)
			if row is None:
				row = Research(e.seq, tech, TECH_CATALOG[tech][0], "age")
			completed.append(row)
			row.finished_at_ms = e.time_ms
			row.status = "completed"
			row.timing_source = "observed"
	rows = [*completed, *pending.values()]
	_schedule(replay, rows, cancellations)
	_add_grants(replay, rows)
	return sorted(
		rows,
		key=lambda row: (
			row.clicked_at_ms if row.clicked_at_ms is not None else row.finished_at_ms,
			row.event_seq if row.event_seq is not None else float("inf"),
		),
	)


def age_intervals(replay: ReplayData, rows: list[Research]) -> list[Epoch]:
	if not replay.initial_age:
		return []
	current = replay.initial_age
	start, source = 0, "initial"
	epochs = []
	for tech, age in AGE_TECHS.items():
		if AGES.index(age) <= AGES.index(current):
			continue
		attempts = [r for r in rows if r.tech_id == tech and r.status != "cancelled"]
		finished = [r for r in attempts if r.timing_source == "observed"]
		if len(finished) != 1:
			if attempts or any(r.tech_id in AGE_TECHS and r.tech_id > tech for r in rows):
				return epochs
			break
		change = finished[0]
		end = change.finished_at_ms
		if end is None or not start < end <= replay.duration_ms:
			return epochs
		epochs.append(Epoch(current, start, end, source))
		start, source, current = end, "observed", age
	if start < replay.duration_ms:
		epochs.append(Epoch(current, start, replay.duration_ms, source))
	return epochs
