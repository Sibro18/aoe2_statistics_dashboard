#!/usr/bin/env python3
import argparse
import sqlite3
from pathlib import Path

from aoe2_replay.storage.writer import DEFAULT_DB, MatchDatabase
from aoe2_replay.parser import Analysis, ReplayData, UnsupportedReplay, select_player
from aoe2_replay.application.ingestion import AnomalousReplayError, import_replay


def elapsed(ms: int | None) -> str:
	if ms is None:
		return "unavailable"
	return f"{ms // 60000:02d}:{ms // 1000 % 60:02d}"


def report(replay: ReplayData, result: Analysis, match_id: int, display_name: str) -> None:
	p = replay.target_player
	display = f"color P{p.color_number}" if p.color_number is not None else "color unknown"
	status = {True: "win", False: "loss", None: "result unknown"}[p.winner]
	print(
		f"[OK #{match_id}] {replay.file_name} | {display_name} ({display}, slot {p.replay_slot}) | {replay.match_type} | "
		f"{replay.map_name} | {p.civ_name} | {status} | {elapsed(replay.duration_ms)}"
	)
	a = result.apm
	full_minutes = replay.duration_ms // 60000
	if full_minutes:
		eff = "unavailable" if a.apm_efficiency is None else f"{a.apm_efficiency:.1%}"
		print(
			f"  Min/max/median ({full_minutes} full minutes): APM {a.apm_min}/{a.apm_max}/{a.apm_median} "
			f"| eAPM {a.eapm_min}/{a.eapm_max}/{a.eapm_median} | efficiency {eff}"
		)
	else:
		print("  APM unavailable (no full minutes)")
	print(
		"  Farm placement estimates:",
		", ".join(f"#{f.farm_no} {elapsed(f.issued_at_ms)}" for f in result.farm_timings) or "none",
	)
	if result.farm_incomplete:
		print("  Farm estimates are incomplete: a build command was invalid or undecodable.")
	print("  Upgrades (last click -> start -> finish, estimates include modeled queue delays):")
	if not result.researches:
		print("    No research recorded")
	for r in result.researches:
		location = r.building_type or "unknown building"
		if r.building_id is not None:
			location += f" #{r.building_id}"
		source = f", {r.timing_source}" if r.timing_source else ""
		print(
			f"    {r.tech_name} | {location} | {elapsed(r.clicked_at_ms)} -> "
			f"{elapsed(r.started_at_ms)} -> {elapsed(r.finished_at_ms)} ({r.status}{source})"
		)
	if not result.epochs:
		print("  Age statistics unavailable")
	for ep in result.epochs:
		print(
			f"  {ep.epoch_name.title()} Age {elapsed(ep.start_ms)}–{elapsed(ep.end_ms)} ({ep.start_source})"
		)
		names = [row.unit_name for row in result.units if row.epoch_name == ep.epoch_name]
		print("    Most queued military units:", ", ".join(names) or "none identified")


def process_replay_file(
	rec_path: Path, player_name: str | None, db: MatchDatabase, *, reanalyze=False
):
	result = import_replay(rec_path, db, player_name=player_name, reanalyze=reanalyze)
	if result.status == "duplicate":
		print(f"[SKIP] {rec_path.name} already imported")
		return
	players = result.analyses[0][0].all_players
	target = select_player(players, player_name) if player_name is not None else None
	names = db.participant_names(result.match_id)
	print("Participants:", ", ".join(f"{names[p.replay_slot]} ({p.civ_name})" for p in players))
	for replay, analysis in result.analyses:
		if target is None or target == replay.target_player:
			report(replay, analysis, result.match_id, names[replay.target_player.replay_slot])


def import_path(
	target_path: str | Path, player_name: str | None, db_path=DEFAULT_DB, *, reanalyze=False
) -> int:
	"""Run a batch, returning the number of failed files."""
	path = Path(target_path)
	if not path.exists():
		raise FileNotFoundError(path)
	files = sorted(path.glob("*.aoe2record")) if path.is_dir() else [path]
	if not files:
		print(f"No .aoe2record files found in {path}")
		return 0
	db = MatchDatabase(db_path)
	errors = 0
	for file in files:
		try:
			process_replay_file(file, player_name, db, reanalyze=reanalyze)
		except UnsupportedReplay as e:
			print(f"[SKIP] {file.name}: {e}")
		except AnomalousReplayError as e:
			print(f"[SKIP] {file.name}: {e}")
			with (Path(db_path).parent / "bad_replays.log").open("a", encoding="utf-8") as log:
				log.write(f"{file.name}: {e}\n")
		except (
			OSError,
			sqlite3.Error,
			ValueError,
			KeyError,
			TypeError,
			IndexError,
			OverflowError,
		) as e:
			print(f"[ERR] {file.name}: {e}")
			errors += 1
	return errors


def main(argv=None):
	cli = argparse.ArgumentParser(description="Analyze AoE2 DE replay performance", allow_abbrev=False)
	cli.add_argument("--upgrade-db", action="store_true", help="explicitly upgrade schema 7 to 8 and make a backup")
	cli.add_argument(
		"path",
		nargs="?",
		default=None,
		help="Replay file or directory",
	)
	selection = cli.add_mutually_exclusive_group()
	selection.add_argument(
		"--player",
		default=None,
		help="Require this player and print their report. Store all human participants.",
	)
	selection.add_argument(
		"--all-players",
		action="store_true",
		help="Import without a name filter and print every human participant",
	)
	cli.add_argument("--db", default=DEFAULT_DB)
	cli.add_argument(
		"--reanalyze", action="store_true", help="Replace metrics for existing matches"
	)
	args = cli.parse_args(argv)
	try:
		if args.upgrade_db:
			if args.path is not None or args.player is not None or args.all_players or args.reanalyze:
				cli.error("--upgrade-db cannot be combined with replay import options")
			path = args.db
			backup = MatchDatabase.upgrade_database(path)
			print("Database already uses schema 8" if backup is None else f"Upgraded database. Schema 7 backup: {backup}")
			return 0
		return int(
			import_path(
				args.path or Path("replays"),
				None if args.all_players else (args.player or "Sibro"),
				args.db,
				reanalyze=args.reanalyze,
			)
			> 0
		)
	except (ValueError, OSError, sqlite3.Error) as exc:
		cli.error(str(exc))


if __name__ == "__main__":
	raise SystemExit(main())
