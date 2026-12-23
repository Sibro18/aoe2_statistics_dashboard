"""Compare stored results with reviewed recordings without modifying either input."""

import argparse
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import median

from aoe2_replay.replay.catalog import TECH_CATALOG
from aoe2_replay.replay.constants import BUILDING_FARM
from aoe2_replay.storage.writer import DEFAULT_DB
from aoe2_replay.replay.loader import load_replay

ROOT = Path.cwd()


def key(name):
	return re.sub("[^a-z0-9]", "", name.split("(")[0].lower())


TECH_IDS = {key(v[0]): k for k, v in TECH_CATALOG.items()}
TECH_IDS.update(blastfurnance=75, halbardier=429, sancity=231)


def millis(value):
	minutes, seconds = value.lstrip("~").split(":")
	return (int(minutes) * 60 + int(seconds)) * 1000


def reviews(text):
	for section in re.split(r"(?m)^# ", text):
		header, _, body = section.partition("\n")
		if ".aoe2record" not in header:
			continue
		farms, upgrades = {}, {}
		for line in body.splitlines():
			if not line.startswith("|"):
				continue
			fields = [s.strip() for s in line.strip("| ").split("|")]
			if fields[0].isdigit():
				farms[int(fields[0])] = millis(fields[1])
			elif len(fields) == 3 and ":" in fields[1]:
				name, click, finish = fields
				tech = TECH_IDS[key(name)]
				if tech in upgrades:
					raise ValueError(f"Duplicate review for {name} in {header}")
				if ":" in finish:
					end = millis(finish)
				elif re.search("completed, finish unknown", finish, re.IGNORECASE):
					end = "completed_unknown"
				elif re.search("not done|ended before", finish, re.IGNORECASE):
					end = None
				else:
					raise ValueError(f"Unrecognized result {finish}")
				upgrades[tech] = (millis(click), end)
		file = header.split()[0]
		if Path(file).name != file or not file.endswith(".aoe2record"):
			raise ValueError(f"Expected a recording filename in {header}")
		yield file, farms, upgrades, body


def summary(errors):
	if not errors:
		return "n=0"
	errors = sorted(errors)
	return f"n={len(errors)} median={median(errors) / 1000:.2f}s p90={errors[math.ceil(0.9 * len(errors)) - 1] / 1000:.2f}s"


def time_matches(expected, actual, tolerance=2000):
	"""Count one-to-one matches allowing skipped orders. Never change stored ordinals."""
	remaining = iter(actual)
	current = next(remaining, None)
	matches = 0
	for ms in expected:
		while current is not None and current < ms - tolerance:
			current = next(remaining, None)
		if current is not None and current <= ms + tolerance:
			matches += 1
			current = next(remaining, None)
	return matches


def participant(db, file, player, body):
	rows = db.execute(
		"""SELECT mp.id,a.eapm_min,a.eapm_max,a.eapm_median,mp.elo_start
		FROM matches m JOIN match_players mp ON m.id=mp.match_id
		JOIN players p ON p.id=mp.player_id JOIN apm a ON a.match_player_id=mp.id
		WHERE m.file_name=? AND p.current_name=?""",
		(file, player),
	).fetchall()
	if len(rows) != 1:
		raise ValueError(f"{file} expected one result for {player}, found {len(rows)}")
	pid, low, high, mid, elo = rows[0]
	ref_elo = re.search(r"elo per start: (\d+)", body, re.IGNORECASE)
	if ref_elo and int(ref_elo[1]) != elo:
		raise ValueError(f"{file} rating differs from review. Check recording and player.")
	ref = re.findall(r"(?m)^(?:Min|Max|Median): ([\d,.]+)", body)
	print(file, "eAPM min/max/median", low, high, mid, "Insights", " ".join(ref))
	return pid


def rankings(db, pid, body):
	for age in ("dark", "feudal", "castle", "imperial"):
		units = [
			r[0]
			for r in db.execute(
				"""SELECT unit_name FROM epoch_top_units
			WHERE match_player_id=? AND epoch_name=? ORDER BY rank""",
				(pid, age),
			)
		]
		manual = re.search(rf"(?im)^most .*? units in {age}(?: age)?: (.+)", body)
		if units or manual:
			print(
				" ",
				age,
				", ".join(units) or "none",
				"| review",
				manual[1] if manual else "unavailable",
			)


def all_farm_orders(db, pid, path):
	"""Resolve the reviewed participant by game UUID and slot before reading extra orders."""
	uuid, slot = db.execute(
		"""SELECT m.match_uuid,mp.player_number
		FROM match_players mp JOIN matches m ON mp.match_id=m.id WHERE mp.id=?""",
		(pid,),
	).fetchone()
	for replay in load_replay(path):
		if replay.match_uuid == uuid and replay.target_player.replay_slot == slot:
			return [
				e.time_ms
				for e in replay.events
				if e.cmd_type == "Build" and e.payload.get("building_id") == BUILDING_FARM
			]
	raise ValueError(f"Recording and database disagree for {path}")


def compare(db, text, player, files, verbose=False, replays=None):
	errors, ages, automatic, farm_errors = [], [], [], []
	click_errors = []
	aligned = all_aligned = 0
	expected = matched = false_finishes = unlisted = total_farms = 0
	seen = set()
	for file, farms, upgrades, body in reviews(text):
		if files and file not in files:
			continue
		seen.add(file)
		pid = participant(db, file, player, body)
		if not upgrades and not farms:
			continue
		clicks = dict(
			db.execute(
				"""SELECT tech_id, max(clicked_at_ms) FROM researches
			WHERE match_player_id=? AND clicked_at_ms IS NOT NULL GROUP BY tech_id""",
				(pid,),
			)
		)
		actual = {}
		for tech, end, category, requested, start in db.execute(
			"""SELECT tech_id,finished_at_ms,category,clicked_at_ms,started_at_ms FROM researches
			WHERE match_player_id=? AND finished_at_ms IS NOT NULL""",
			(pid,),
		):
			if tech in actual:
				raise ValueError(
					f"Review of multiple completions for technology {tech} needs attempt IDs"
				)
			source = (
				"observed"
				if category == "age"
				else "automatic"
				if requested is None
				else "estimated"
			)
			actual[tech] = (end, source, requested, start)
		for tech, (click, finish) in upgrades.items():
			name = TECH_CATALOG[tech][0]
			end, source, requested, start = actual.pop(tech, (None,) * 4)
			last_click = clicks.get(tech)
			if last_click is not None:
				click_errors.append(abs(last_click - click))
				if verbose and abs(last_click - click) > 3000:
					print(f"  {name} click error {(last_click - click) / 1000:+.2f}s")
			if finish is None:
				if end is not None:
					false_finishes += 1
					print("  false completion", name)
				continue
			expected += 1
			if end is None:
				print("  missing completion", name)
				continue
			matched += 1
			if finish == "completed_unknown":
				print("  completion confirmed, finish time unknown", name)
				continue
			if finish < click or (finish == click and source != "automatic"):
				print("  excluded inconsistent timing", name)
				continue
			error = abs(end - finish)
			if TECH_CATALOG[tech][1] == "age":
				ages.append(error)
			elif source == "automatic":
				automatic.append(error)
			else:
				errors.append(error)
			if verbose:
				print(
					f"  {name} {source} click/start/end ms {requested}/{start}/{end} finish error {(end - finish) / 1000:+.2f}s"
				)
			elif error > 3000:
				print(f"  {name} {(end - finish) / 1000:+.2f}s")
		if upgrades:
			unlisted += len(actual)
			for tech in actual:
				print("  unlisted completion", TECH_CATALOG[tech][0])
		orders = dict(
			db.execute(
				"SELECT farm_no,issued_at_ms FROM farm_timings WHERE match_player_id=?", (pid,)
			)
		)
		diff = [abs(orders[n] - ms) for n, ms in farms.items() if n in orders]
		if verbose:
			for n, ms in farms.items():
				print(
					f"  farm {n}", f"{(orders[n] - ms) / 1000:+.2f}s" if n in orders else "missing"
				)
		aligned += time_matches(sorted(farms.values()), sorted(orders.values()))
		if replays and farms:
			all_aligned += time_matches(
				sorted(farms.values()), all_farm_orders(db, pid, replays / file)
			)
		total_farms += len(farms)
		farm_errors.extend(diff)
		print("  farm ordinals within 2s", sum(d <= 2000 for d in diff), "/", len(farms))
		rankings(db, pid, body)
	if set(files) - seen:
		raise ValueError(f"Missing reviews: {set(files) - seen}")
	print(
		f"Reviewed completions found {matched}/{expected}, contradicted finishes {false_finishes}, unlisted {unlisted}"
	)
	print("Absolute error for age advances", summary(ages))
	print("Absolute error for recorded clicks", summary(click_errors))
	print("Absolute error for estimated finishes", summary(errors))
	print("Absolute error for automatic grants", summary(automatic))
	print("Farm times within 2s allowing ordinal shifts", aligned, "/", total_farms)
	if replays:
		print(
			"Farm times within 2s across all orders ignoring ordinal", all_aligned, "/", total_farms
		)
	print("Farm ordinals within 2s", sum(e <= 2000 for e in farm_errors), "/", total_farms)


def main():
	cli = argparse.ArgumentParser(description=__doc__)
	cli.add_argument("--db", type=Path, default=DEFAULT_DB)
	cli.add_argument("--notes", type=Path, default=ROOT / "docs/parser/aoe2_correct_replay_data.md")
	cli.add_argument("--player", default="Sibro")
	cli.add_argument("--verbose", action="store_true")
	cli.add_argument(
		"--replays", type=Path, help="Also search orders beyond farm 15 in this directory"
	)
	cli.add_argument("files", nargs="*", help="Optional filenames, e.g. 1.aoe2record")
	args = cli.parse_args()
	with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
		compare(db, args.notes.read_text(), args.player, args.files, args.verbose, args.replays)


if __name__ == "__main__":
	main()
