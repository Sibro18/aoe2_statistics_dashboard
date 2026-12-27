"""Shared headless profile history collection and replay import workflow."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from contextlib import closing
from datetime import datetime, timezone
import re
import sqlite3
import tempfile
import time
import urllib.error
import zipfile
import zlib
from pathlib import Path
from typing import Callable

from aoe2_replay.application.ingestion import AnomalousReplayError, import_replay
from aoe2_replay.integrations import http
from aoe2_replay.integrations.aoe2_companion import paginated_matches
from aoe2_replay.integrations.worlds_edge import fetch_history, ranked_match_types
from aoe2_replay.parser import UnsupportedReplay
from aoe2_replay.storage.writer import MatchDatabase
from aoe2_replay.storage.reader import Database


@dataclass(frozen=True)
class HistoryOutcome:
    status: str
    successful: bool
    detail: str = ""


@dataclass(frozen=True)
class ProfileResult:
    profile_id: int
    imported: int = 0
    skipped: int = 0
    errors: int = 0
    history: HistoryOutcome = HistoryOutcome("unattempted", False)
    last_checked_at: str | None = None
    check_saved: bool = False


@dataclass
class CollectionResult:
    profiles: list[ProfileResult] = field(default_factory=list)
    imported: int = 0
    skipped: int = 0
    errors: int = 0
    cancelled: bool = False
    shortfall: int = 0
    warnings: list[str] = field(default_factory=list)
    failure: str | None = None

    @property
    def history_outcomes(self):
        return {result.profile_id: result.history for result in self.profiles}


def parse_profile_ids(values):
    ids = []
    for value in values:
        try:
            profile_id = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid profile ID: {value!r}") from exc
        if profile_id <= 0:
            raise ValueError("Profile IDs must be positive integers")
        if profile_id > 2**63 - 1:
            raise ValueError("Profile ID exceeds SQLite's supported range")
        if profile_id not in ids:
            ids.append(profile_id)
    return ids


def sanitize_reason(reason):
    value = re.sub(r"https?://[^\s'\"<>]+", "<url-redacted>", str(reason))
    return value.replace("\r", " ").replace("\n", " ")[:500]


def _log(path, line):
    path = Path(path).parent / "fetcher.log"
    if path.exists() and path.stat().st_size > 1_000_000:
        path.replace(path.with_suffix(".log.1"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {line}\n")


def _safe_log(path, line, result):
    try:
        _log(path, line)
    except OSError as exc:
        result.warnings.append(f"fetch log unavailable: {sanitize_reason(exc)}")


def _previous_check(database, profile_id):
    try:
        with closing(Database(database)) as reader:
            return reader.last_checked_at(profile_id)
    except (OSError, sqlite3.Error, ValueError):
        return None


def _bad_replay(path, match, reason):
    with (Path(path).parent / "bad_replays.log").open("a", encoding="utf-8") as handle:
        handle.write(f"{match}: {reason}\n")


def _match_url(match, profile_id):
    from aoe2_replay.integrations.worlds_edge import replay_url
    return replay_url(
        match.external_match_id,
        profile_id,
        listed_pov=match.provider == "worlds_edge"
        and profile_id in match.available_replay_profile_ids,
    )


def collect_profiles(
    profile_ids,
    database,
    *,
    mode="1v1",
    limit=50,
    persistent=False,
    delay=1.5,
    opener=None,
    sleeper=time.sleep,
    should_continue: Callable[[], bool] | None = None,
    on_result: Callable[[int, str, str, str], None] | None = None,
    on_progress: Callable[[int, int, ProfileResult], None] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> CollectionResult:
    """Collect histories and import recordings, returning history status per profile."""
    ids = parse_profile_ids(profile_ids)
    if not ids:
        raise ValueError("Enter at least one numeric World's Edge profile ID")
    if limit < 1:
        raise ValueError("Limit must be positive")
    if mode not in {"all", "1v1", "team", "any"}:
        raise ValueError(f"Unknown match mode: {mode}")
    if delay < 0:
        raise ValueError("Delay cannot be negative")
    result = CollectionResult()
    db = MatchDatabase(database)
    _safe_log(database, f"session-start profiles={len(ids)} mode={mode} limit={limit}", result)
    if should_continue is not None and not should_continue():
        result.cancelled = True
        result.profiles = [
            ProfileResult(pid, history=HistoryOutcome("unattempted", False, "cancelled"),
                          last_checked_at=_previous_check(database, pid))
            for pid in ids
        ]
        _safe_log(database, f"session-summary imported=0 skipped=0 errors=0 cancelled=1", result)
        return result

    ranked = set()
    metadata_error = None
    if mode != "any":
        try:
            ranked = ranked_match_types(delay=delay, opener=opener, sleeper=sleeper)
        except Exception as exc:
            metadata_error = sanitize_reason(exc)
    if metadata_error is not None:
        result.failure = metadata_error
        _safe_log(database, f"leaderboard metadata error reason={metadata_error}", result)
        result.errors = 1
        result.profiles = [
            ProfileResult(pid, history=HistoryOutcome("unattempted", False, metadata_error),
                          last_checked_at=_previous_check(database, pid))
            for pid in ids
        ]
        _safe_log(database, f"session-summary imported=0 skipped=0 errors=1 cancelled=0", result)
        return result

    for index, profile_id in enumerate(ids, 1):
        if should_continue is not None and not should_continue():
            result.cancelled = True
            for unattempted in ids[index - 1:]:
                result.profiles.append(ProfileResult(
                    unattempted, history=HistoryOutcome("unattempted", False, "cancelled"),
                    last_checked_at=_previous_check(database, unattempted)
                ))
            break
        current = _collect_one(
            profile_id, db, mode=mode, limit=limit, persistent=persistent,
            ranked=ranked, delay=delay, opener=opener, sleeper=sleeper,
            should_continue=should_continue, on_result=on_result,
        )
        if current.history.successful:
            try:
                current = replace(
                    current, last_checked_at=db.record_profile_check(profile_id, clock()),
                    check_saved=True,
                )
            except (ValueError, OSError, sqlite3.Error) as exc:
                _safe_log(database, f"profile={profile_id} check-write-error reason={sanitize_reason(exc)}", result)
                previous = _previous_check(database, profile_id)
                current = replace(current, errors=current.errors + 1,
                                  last_checked_at=previous, check_saved=False)
                if on_result:
                    on_result(profile_id, "profile check", "error", sanitize_reason(exc))
        else:
            previous = _previous_check(database, profile_id)
            current = replace(current, last_checked_at=previous, check_saved=False)
        result.imported += current.imported
        result.skipped += current.skipped
        result.errors += current.errors
        result.profiles.append(current)
        if on_progress is not None:
            on_progress(index, len(ids), current)
        if current.history.status == "cancelled":
            result.cancelled = True
            for unattempted in ids[index:]:
                result.profiles.append(ProfileResult(
                    unattempted, history=HistoryOutcome("unattempted", False, "cancelled"),
                    last_checked_at=_previous_check(database, unattempted)
                ))
            break
    if persistent:
        result.shortfall = sum(
            max(0, limit - row.imported)
            for row in result.profiles
            if row.history.status not in {"target_met", "cancelled", "unattempted"}
        )
    _safe_log(database, f"session-summary imported={result.imported} skipped={result.skipped} errors={result.errors} cancelled={int(result.cancelled)}", result)
    return result


def _collect_one(profile_id, db, *, mode, limit, persistent, ranked, delay, opener,
                 sleeper, should_continue, on_result):
    imported = skipped = errors = 0
    control = {}
    def report(match, status, reason=""):
        reason = sanitize_reason(reason)
        try:
            _log(db.db_path, f"profile={profile_id} {match} {status}" + (f" reason={reason}" if reason else ""))
        except OSError as exc:
            detail = f"fetch log unavailable: {sanitize_reason(exc)}"
            if on_result:
                on_result(profile_id, "fetch log", "warning", detail)
        if on_result:
            on_result(profile_id, match, status, reason)

    try:
        if persistent:
            matches = paginated_matches(
                profile_id, delay=delay,
                opener=opener, sleeper=sleeper, should_continue=should_continue,
                target_reached=lambda: imported >= limit, control=control,
            )
        else:
            matches = fetch_history(profile_id, delay=delay, opener=opener, sleeper=sleeper)
            matches = sorted(matches, key=lambda match: match.sort_time or 0, reverse=True)
    except Exception as exc:
        reason = sanitize_reason(exc)
        report("match history", "error", reason)
        status = "malformed" if isinstance(exc, ValueError) else "failed"
        return ProfileResult(profile_id, errors=1, history=HistoryOutcome(status, False, reason))

    if not persistent:
        try:
            _log(db.db_path, f"profile={profile_id} history-received count={len(matches)}")
        except OSError:
            pass
    seen_ids = set()
    if should_continue is not None and not should_continue():
        return ProfileResult(profile_id, history=HistoryOutcome("cancelled", False))
    history = HistoryOutcome("completed", True)
    if persistent:
        history = None
    for match in matches:
        if should_continue is not None and not should_continue():
            control["stop_reason"] = "cancelled"
            break
        if imported >= limit:
            break
        if match.external_match_id in seen_ids:
            continue
        seen_ids.add(match.external_match_id)
        name = f"match {match.external_match_id}"
        if mode not in {"all", "any"} and match.mode != mode:
            if not persistent:
                skipped += 1
                report(name, "skipped", f"mode mismatch: requested {mode}, observed {match.mode}")
            continue
        if mode != "any" and match.match_type_id not in ranked:
            if not persistent:
                skipped += 1
                report(name, "skipped", "match type is not ranked")
            continue
        guid = match.expected_replay_guid
        if guid is None and not persistent:
            skipped += 1
            report(name, "skipped", "replay GUID unavailable in match metadata")
            continue
        if guid and db.match_id_for_uuid(guid) is not None:
            skipped += 1
            report(name, "skipped", "already imported")
            continue
        candidates = [profile_id, *(pid for pid in match.external_profile_ids if pid != profile_id)]
        try:
            archive = None
            used_pov = None
            last_404 = None
            for pov in candidates:
                if should_continue is not None and not should_continue():
                    control["stop_reason"] = "cancelled"
                    break
                try:
                    archive = http.request_bytes(_match_url(match, pov), delay=delay,
                                                 opener=opener, sleeper=sleeper)
                    used_pov = pov
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code != 404:
                        raise
                    last_404 = exc
            if control.get("stop_reason") == "cancelled":
                break
            if archive is None:
                if last_404:
                    raise last_404
                raise ValueError("replay URL unavailable")
            with tempfile.TemporaryDirectory(prefix="aoe2-fetch-") as folder:
                path = http.extract_record(archive, Path(folder), f"{profile_id}-{match.external_match_id}")
                imported_now = import_replay(path, db, expected_uuid=guid).status == "imported"
            if imported_now:
                imported += 1
                reason = f"downloaded POV profile {used_pov}"
                if persistent and guid is None:
                    reason += "; Companion listing has no replay GUID, using recording GUID"
                report(name, "imported", reason)
            else:
                skipped += 1
                report(name, "skipped", "duplicate UUID after download")
        except (UnsupportedReplay, AnomalousReplayError) as exc:
            try:
                _bad_replay(db.db_path, name, str(exc))
            except OSError as log_exc:
                if on_result:
                    on_result(profile_id, "bad replay log", "warning",
                              f"bad replay log unavailable: {sanitize_reason(log_exc)}")
            skipped += 1
            report(name, "skipped", f"replay rejected: {exc}")
        except urllib.error.HTTPError as exc:
            errors += 1
            report(name, "error", f"HTTP {exc.code}: {exc.reason}")
        except (zipfile.BadZipFile, EOFError, OSError, TimeoutError, ValueError,
                KeyError, TypeError, sqlite3.Error, zlib.error) as exc:
            errors += 1
            report(name, "error", str(exc))

    if persistent:
        stop = control.get("stop_reason", "history_exhausted")
        if should_continue is not None and not should_continue():
            stop = "cancelled"
        if stop in {"page_error", "malformed"}:
            errors += 1
            detail = sanitize_reason(control.get("error", "page request failed"))
            report("Companion pagination", "error", detail)
            history = HistoryOutcome("malformed" if stop == "malformed" else "failed", False, detail)
        elif stop == "cancelled":
            history = HistoryOutcome("cancelled", False)
        elif stop in {"page_bound", "no_progress_page"}:
            history = HistoryOutcome(stop, False)
        elif stop in {"history_exhausted", "target_met"}:
            history = HistoryOutcome(stop, True)
        if stop not in {"target_met", "cancelled"} and imported < limit:
            report("Companion pagination", "shortfall",
                   f"{stop}; {max(0, limit - imported)} short of target")
    elif history.successful and should_continue is not None and not should_continue():
        history = HistoryOutcome("cancelled", False)
    return ProfileResult(profile_id, imported, skipped, errors, history)
