"""Collect replay history for World's Edge profile IDs."""

import argparse
import sqlite3
from pathlib import Path

from aoe2_replay.application.collection import collect_profiles, parse_profile_ids
from aoe2_replay.storage.writer import DEFAULT_DB


def _ids(values, ids_file):
    result = list(values or [])
    if ids_file:
        for line_number, line in enumerate(Path(ids_file).read_text(encoding="utf-8").splitlines(), 1):
            value = line.split("#", 1)[0].strip()
            if value:
                try:
                    result.append(str(int(value)))
                except ValueError as exc:
                    raise ValueError(f"Invalid profile ID on line {line_number}: {value!r}") from exc
    return parse_profile_ids(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", nargs="*", default=[], metavar="PROFILE_ID")
    parser.add_argument("--ids-file", type=Path)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--mode", choices=("all", "1v1", "team", "any"), default="1v1")
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--persistent", action="store_true",
                        help="page Companion history until target is met or history ends")
    args = parser.parse_args(argv)
    try:
        ids = _ids(args.ids, args.ids_file)
        if not ids:
            parser.error("Provide --ids and/or --ids-file")
        if args.limit < 1:
            parser.error("--limit must be at least 1")
        if args.delay < 0:
            parser.error("--delay cannot be negative")
        outcome = collect_profiles(
            ids, args.db, mode=args.mode, limit=args.limit,
            persistent=args.persistent, delay=args.delay,
            on_result=lambda profile, match, status, reason: print(
                f"Profile {profile} {match}: {status}" + (f" — {reason}" if reason else "")
            ),
        )
        if outcome.failure:
            print(f"[ERR] profile collection metadata: {outcome.failure}")
        for warning in outcome.warnings:
            print(f"[WARN] {warning}")
        for profile in outcome.profiles:
            print(f"Profile {profile.profile_id} last checked: "
                  f"{profile.last_checked_at or 'Unknown'}")
            if args.persistent:
                labels = {
                    "target_met": "target reached",
                    "history_exhausted": "available history ended",
                    "no_progress_page": "page had no new match IDs",
                    "page_bound": "50-page safety limit reached",
                    "failed": "history page request failed",
                    "malformed": "history response malformed",
                    "cancelled": "cancelled",
                    "unattempted": "not attempted",
                }
                print(f"Profile {profile.profile_id}: "
                      f"{labels.get(profile.history.status, profile.history.status)}"
                      + (f"; {max(0, args.limit - profile.imported)} short of target"
                         if profile.history.status not in {"target_met", "cancelled", "unattempted"}
                         else ""))
        print(
            f"Summary: Imported {outcome.imported}, Skipped {outcome.skipped}, Errors {outcome.errors}"
            + (f", Target shortfall {outcome.shortfall}" if outcome.shortfall else "")
        )
        return int(outcome.errors > 0)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    return 2
