#!/usr/bin/env python3
import argparse
import sqlite3
from pathlib import Path

from parser.analyzers import analyze
from parser.database import DEFAULT_DB, MatchDatabase
from parser.loader import UnsupportedReplay, load_replay_for_player
from parser.models import Activity, Analysis, ReplayData


def elapsed(ms: int | None) -> str:
	if ms is None:
		return "unavailable"
	return f"{ms // 60000:02d}:{ms // 1000 % 60:02d}"


def activity_report(counts: Activity, duration_ms: int):
	stats = counts.summary(duration_ms)
	coverage = stats["coverage"]
	if not coverage:
		print("    Experimental activity unavailable (no classified commands)")
		return
	print(
		f"    Experimental military/eco APM {stats['military_apm']:.1f}/{stats['eco_apm']:.1f}"
		f" | military share of classified actions {stats['military_share']:.1%} | coverage {coverage:.1%}"
		f" ({counts.military + counts.eco} classified, {counts.other} other)"
	)


def report(replay: ReplayData, result: Analysis, match_id: int) -> None:
	p = replay.target_player
	display = f"color P{p.color_number}" if p.color_number is not None else "color unknown"
	status = {True: "win", False: "loss", None: "result unknown"}[p.winner]
	print(
		f"[OK #{match_id}] {replay.file_name} | {p.name} ({display}, slot {p.replay_slot}) | {replay.match_type} | "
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
	activity_report(result.activity, replay.duration_ms)
	print(
		"  Farm orders:",
		", ".join(f"#{f.farm_no} {elapsed(f.issued_at_ms)}" for f in result.farm_timings) or "none",
	)
	print("  Upgrades (last click -> completion, estimates use nominal duration):")
	if not result.researches:
		print("    No research recorded")
	for r in result.researches:
		print(
			f"    {r.tech_name}: {elapsed(r.clicked_at_ms)} -> {elapsed(r.finished_at_ms)} ({r.outcome})"
		)
	if not result.epochs:
		print("  Age statistics unavailable")
	for ep in result.epochs:
		print(
			f"  {ep.epoch_name.title()} Age {elapsed(ep.start_ms)}–{elapsed(ep.end_ms)} ({ep.start_source})"
		)
		activity_report(
			Activity(ep.military_actions, ep.eco_actions, ep.other_actions), ep.end_ms - ep.start_ms
		)
		if ep.epoch_name != "dark":
			names = [row.unit_name for row in result.units if row.epoch_name == ep.epoch_name]
			print("    Most queued military units:", ", ".join(names) or "none identified")
	m = result.movement
	walk = (
		"unavailable"
		if m.estimated_walk_sec is None
		else f"{m.estimated_walk_sec:.1f} villager-seconds"
	)
	print(
		f"  Estimated walking from orders: {walk} ({m.tracked_villagers} tracked, {m.segment_count} segments)"
	)
	for message in result.warnings:
		print(f"  Warning: {message}")


def process_replay_file(rec_path: Path, player_name: str, db: MatchDatabase, *, reanalyze=False):
	replay = load_replay_for_player(rec_path, player_name)
	result = analyze(replay)
	match_id = db.save_parsed_match(replay, result, reanalyze=reanalyze)
	if match_id is None:
		print(f"[SKIP] {rec_path.name} already imported")
	else:
		report(replay, result, match_id)


def import_path(
	target_path: str | Path, player_name: str, db_path=DEFAULT_DB, *, reanalyze=False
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


def main():
	cli = argparse.ArgumentParser(description="Analyze AoE2 DE replay performance")
	cli.add_argument(
		"path",
		nargs="?",
		default=Path(__file__).resolve().parent / "replays",
		help="Replay file or directory",
	)
	cli.add_argument("--player", default="Sibro")
	cli.add_argument("--db", default=DEFAULT_DB)
	cli.add_argument(
		"--reanalyze", action="store_true", help="Replace metrics for existing matches"
	)
	args = cli.parse_args()
	try:
		return int(import_path(args.path, args.player, args.db, reanalyze=args.reanalyze) > 0)
	except (ValueError, OSError, sqlite3.Error) as exc:
		cli.error(str(exc))


if __name__ == "__main__":
	raise SystemExit(main())
