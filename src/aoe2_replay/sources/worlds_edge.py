"""Fetch and import recent AoE2 DE replays from the World's Edge match API."""

from __future__ import annotations

import argparse
import base64
import gzip
import io
import json
import re
import sqlite3
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from uuid import UUID
from pathlib import Path

from aoe2_replay.application.ingestion import import_replay, AnomalousReplayError
from aoe2_replay.storage.writer import MatchDatabase, DEFAULT_DB
from aoe2_replay.replay.loader import UnsupportedReplay

API_URL = "https://aoe-api.worldsedgelink.com/community/leaderboard/getRecentMatchHistory"
COMPANION_URL = "https://data.aoe2companion.com/api/matches"
LEADERBOARDS_URL = (
	"https://aoe-api.worldsedgelink.com/community/leaderboard/getAvailableLeaderboards"
)
REPLAY_URL = "https://api.ageofempires.com/api/GameStats/AgeII/GetMatchReplay/"
USER_AGENT = "aoe2-replay-parser/1.0 (replay analysis utility)"
MAX_RESPONSE_BYTES = 100 * 1024 * 1024


def parse_ids(values: list[str] | None = None, ids_file: str | Path | None = None) -> list[int]:
	"""Parse command-line and file profile IDs, preserving order and removing duplicates."""
	ids: list[int] = []
	for value in values or []:
		try:
			ids.append(int(value))
		except (TypeError, ValueError) as exc:
			raise ValueError(f"Invalid profile ID: {value!r}") from exc
	if ids_file:
		for line_number, line in enumerate(
			Path(ids_file).read_text(encoding="utf-8").splitlines(), 1
		):
			value = line.split("#", 1)[0].strip()
			if not value:
				continue
			try:
				ids.append(int(value))
			except ValueError as exc:
				raise ValueError(f"Invalid profile ID on line {line_number}: {value!r}") from exc
	if any(value <= 0 for value in ids):
		raise ValueError("Profile IDs must be positive integers")
	return list(dict.fromkeys(ids))


def request_bytes(
	url: str, *, delay: float, retries: int = 4, opener=None, sleeper=time.sleep
) -> bytes:
	"""GET one URL, retrying rate limits and transient server failures."""
	open_url = opener or urllib.request.urlopen
	last_error: Exception | None = None
	for attempt in range(retries + 1):
		if delay > 0:
			sleeper(delay)
		request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
		try:
			with open_url(request, timeout=30) as response:
				data = response.read(MAX_RESPONSE_BYTES + 1)
				if len(data) > MAX_RESPONSE_BYTES:
					raise ValueError("response exceeds 100 MiB safety limit")
				return data
		except urllib.error.HTTPError as exc:
			last_error = exc
			if exc.code != 429 and not 500 <= exc.code <= 599:
				raise
			if attempt >= retries:
				raise
			sleeper(min(30.0, 1.0 * (2**attempt)))
		except (urllib.error.URLError, TimeoutError, OSError) as exc:
			last_error = exc
			if attempt >= retries:
				raise
			sleeper(min(30.0, 1.0 * (2**attempt)))
	if last_error:
		raise last_error
	raise RuntimeError("Request did not run")


def history_url(profile_id: int) -> str:
	query = urllib.parse.urlencode({"title": "age2", "profile_ids": json.dumps([profile_id])})
	return f"{API_URL}?{query}"


def companion_matches(profile_id: int, *, mode: str, ranked_match_types: set[int],
					  delay: float, opener=None, sleeper=time.sleep, max_pages: int = 50,
					  should_continue=None, target_reached=None, control=None):
	"""Yield the player's paginated AoE2 Companion matches in newest-first order."""
	seen: set[int] = set()
	for page in range(1, max_pages + 1):
		if should_continue is not None and not should_continue():
			if control is not None: control["stop_reason"] = "cancelled"
			return
		if target_reached is not None and target_reached():
			if control is not None: control["stop_reason"] = "target_met"
			return
		query = urllib.parse.urlencode({"profile_ids": profile_id, "use_enums": "true",
									   "page": page, "per_page": 50})
		try:
			payload = json.loads(request_bytes(f"{COMPANION_URL}?{query}", delay=delay,
										   opener=opener, sleeper=sleeper))
			if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
				raise ValueError(f"Companion match response malformed on page {page}")
		except Exception as exc:
			if control is not None:
				control["stop_reason"] = "page_error"
				control["error"] = sanitize_fetch_reason(exc)
			return
		items = payload["matches"]
		fresh = []
		for item in items:
			if not isinstance(item, dict):
				continue
			mid = item.get("matchId")
			if isinstance(mid, int) and mid > 0 and mid not in seen:
				seen.add(mid)
				fresh.append(item)
		if not fresh:
			if control is not None: control["stop_reason"] = "history_exhausted" if not items else "no_progress_page"
			return
		for item in fresh:
			if should_continue is not None and not should_continue():
				if control is not None: control["stop_reason"] = "cancelled"
				return
			if target_reached is not None and target_reached():
				if control is not None: control["stop_reason"] = "target_met"
				return
			match_type = item.get("internalLeaderboardId")
			players = [p for team in item.get("teams", []) if isinstance(team, dict)
					   for p in team.get("players", []) if isinstance(p, dict)]
			if mode == "1v1" and len(players) != 2 or mode == "team" and len(players) <= 2:
				continue
			if mode != "any" and match_type not in ranked_match_types:
				continue
			normalized = {**item, "id": item["matchId"], "matchtype_id": match_type,
					  "matchhistoryreportresults": players, "companion": item}
			yield normalized
		if len(items) < 50:
			if control is not None: control["stop_reason"] = "history_exhausted"
			return
	if control is not None: control["stop_reason"] = "page_bound"


def companion_participant_ids(match: dict) -> list[int]:
	item = match.get("companion", {})
	ids = []
	for team in item.get("teams", []) if isinstance(item, dict) else []:
		for player in team.get("players", []) if isinstance(team, dict) else []:
			pid = player.get("profileId") if isinstance(player, dict) else None
			if isinstance(pid, int) and pid > 0 and pid not in ids:
				ids.append(pid)
	return ids


def get_ranked_match_types(*, delay: float, opener=None, sleeper=time.sleep) -> set[int]:
	"""Read the current ranked matchtype IDs from the official leaderboard metadata."""
	query = urllib.parse.urlencode({"title": "age2"})
	payload = json.loads(
		request_bytes(f"{LEADERBOARDS_URL}?{query}", delay=delay, opener=opener, sleeper=sleeper)
	)
	if not isinstance(payload, dict) or not isinstance(payload.get("leaderboards"), list):
		raise ValueError("Leaderboard metadata response has no leaderboards list")
	ranked: set[int] = set()
	for leaderboard in payload["leaderboards"]:
		if not isinstance(leaderboard, dict) or leaderboard.get("isranked") not in (1, True):
			continue
		for mapping in leaderboard.get("leaderboardmap", []):
			if isinstance(mapping, dict) and isinstance(mapping.get("matchtype_id"), int):
				ranked.add(mapping["matchtype_id"])
	if not ranked:
		raise ValueError("Leaderboard metadata contained no ranked match types")
	return ranked


def get_matches(payload: object) -> list[dict]:
	if not isinstance(payload, dict):
		raise ValueError("Match history response is not a JSON object")
	result = payload.get("result")
	if isinstance(result, dict) and result.get("code") not in (None, 0):
		raise ValueError(f"Match history API error: {result.get('message', result.get('code'))}")
	matches = payload.get("matchHistoryStats", [])
	if not isinstance(matches, list):
		raise ValueError("Match history response has no matchHistoryStats list")
	return [match for match in matches if isinstance(match, dict)]


def match_duration_seconds(match: dict) -> int | None:
	start, end = match.get("startgametime"), match.get("completiontime")
	if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
		return None
	return int(end - start)


def match_mode(match: dict) -> str | None:
	"""Classify by observed report-result player count."""
	players = match.get("matchhistoryreportresults")
	if not isinstance(players, list):
		return None
	if len(players) == 2:
		return "1v1"
	if len(players) > 2:
		return "team"
	return None


def match_uuid_metadata(match: dict) -> str | None:
	"""Decode the replay GUID from observed match options, or return an explicit UUID field."""
	for key in ("match_uuid", "matchUuid", "guid"):
		value = match.get(key)
		if isinstance(value, str) and value.strip():
			try:
				return str(UUID(value.strip()))
			except ValueError:
				continue
	# Current matchHistoryStats have a numeric `id`, which is not the replay GUID.
	# The `options` blob contains the GUID in length-prefixed key 52 metadata.
	options = match.get("options")
	if not isinstance(options, str) or len(options) > 2_000_000:
		return None
	try:
		compressed = base64.b64decode(options, validate=True)
		decoder = zlib.decompressobj()
		decoded = decoder.decompress(compressed, 1_000_000)
		if decoder.unconsumed_tail or not decoder.eof:
			return None
		text = json.loads(decoded.decode("utf-8"))
		if not isinstance(text, str):
			return None
		metadata = base64.b64decode(text, validate=True)
		if not metadata:
			return None
		field_count = metadata[0]
		position = 1
		for _ in range(field_count):
			if position + 4 > len(metadata):
				return None
			length = int.from_bytes(metadata[position : position + 4], "little")
			position += 4
			if length == 0 or length > len(metadata) - position:
				return None
			field = metadata[position : position + length].decode("ascii")
			position += length
			key, separator, value = field.partition(":")
			if separator and key == "52":
				raw_guid = base64.b64decode(value, validate=True)
				if len(raw_guid) != 16 or not any(raw_guid):
					return None
				return str(UUID(bytes_le=raw_guid))
	except (ValueError, UnicodeDecodeError, zlib.error, json.JSONDecodeError):
		return None
	return None


def already_imported(db: MatchDatabase, match_uuid: str | None) -> bool:
	return bool(match_uuid) and db.match_id_for_uuid(match_uuid) is not None


def replay_url_for_profile(match: dict, profile_id: int) -> str | None:
	urls = match.get("matchurls")
	if not isinstance(urls, list):
		urls = []
	for item in urls:
		if not isinstance(item, dict) or item.get("profile_id") != profile_id:
			continue
		# matchurls URLs can be public storage (.gz) links that return HTTP 409.
		# World's Edge's official replay endpoint provides the ZIP archive the game
		# client downloads. Preserve the target profile to get its replay perspective.
		match_id = match.get("id")
		if isinstance(match_id, int) and match_id > 0:
			query = urllib.parse.urlencode(
				{"matchId": match_id, "profileId": profile_id, "gameId": match_id}
			)
			return f"{REPLAY_URL}?{query}"
		url = item.get("url")
		if isinstance(url, str) and url.startswith(("https://", "http://")):
			return url
	match_id = match.get("id")
	if isinstance(match_id, int) and match_id > 0:
		query = urllib.parse.urlencode({"matchId": match_id, "profileId": profile_id})
		return f"{REPLAY_URL}?{query}"
	return None


def extract_record(archive: bytes, temp_dir: Path, stem: str) -> Path:
	"""Extract .aoe2record from ZIP/GZIP payloads into a caller-owned temp directory."""
	if len(archive) > MAX_RESPONSE_BYTES:
		raise ValueError("replay archive exceeds 100 MiB safety limit")
	if archive.startswith(b"PK\x03\x04"):
		with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
			names = [name for name in zipped.namelist() if name.lower().endswith(".aoe2record")]
			if len(names) != 1:
				raise ValueError(f"Expected one .aoe2record in archive, found {len(names)}")
			info = zipped.getinfo(names[0])
			if info.file_size > MAX_RESPONSE_BYTES:
				raise ValueError("expanded replay exceeds 100 MiB safety limit")
			data = zipped.read(names[0])
	elif archive.startswith(b"\x1f\x8b"):
		with gzip.GzipFile(fileobj=io.BytesIO(archive)) as zipped:
			data = zipped.read(MAX_RESPONSE_BYTES + 1)
		if len(data) > MAX_RESPONSE_BYTES:
			raise ValueError("expanded replay exceeds 100 MiB safety limit")
	else:
		# Some replay endpoints return the recording directly.
		data = archive
	if not data:
		raise ValueError("Replay archive contained an empty recording")
	path = temp_dir / f"{stem}.aoe2record"
	path.write_bytes(data)
	return path


def log_bad_replay(db_path: Path, filename: str, reason: str) -> None:
	with (db_path.parent / "bad_replays.log").open("a", encoding="utf-8") as handle:
		handle.write(f"{filename}: {reason}\n")


def sanitize_fetch_reason(reason: object) -> str:
	"""Remove URL credentials, query strings and fragments from diagnostics."""
	value = re.sub(r"https?://[^\s'\"<>]+", "<url-redacted>", str(reason))
	return value.replace("\r", " ").replace("\n", " ")[:500]


def log_fetch_event(db_path: Path, line: str) -> None:
	"""Append one bounded diagnostic line beside the selected database."""
	path = Path(db_path).parent / "fetcher.log"
	# Keep the diagnostic log bounded while retaining the latest outcomes.
	if path.exists() and path.stat().st_size > 1_000_000:
		path.replace(path.with_suffix(".log.1"))
	line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {line}"
	with path.open("a", encoding="utf-8") as handle:
		handle.write(line + "\n")


def log_fetch_result(db_path: Path, profile_id: int, match: str, status: str, reason: str) -> None:
	"""Append a compact collection outcome beside the selected database."""
	line = f"profile={profile_id} {match} {status}"
	if reason:
		line += f" reason={sanitize_fetch_reason(reason)}"
	log_fetch_event(db_path, line)


def safe_log_fetch_event(db_path: Path, line: str) -> bool:
	try:
		log_fetch_event(db_path, line)
		return True
	except OSError as exc:
		print(f"[WARN] fetch log unavailable: {sanitize_fetch_reason(exc)}")
		return False


def import_record(path: Path, db: MatchDatabase, expected_uuid: str | None = None) -> bool:
	"""Run the same load/analyze/validate/save pipeline as main.py."""
	return import_replay(path, db, expected_uuid=expected_uuid).status == "imported"


def fetch_for_player(
	profile_id: int,
	db: MatchDatabase,
	*,
	limit: int = 50,
	mode: str = "1v1",
	delay: float = 1.5,
	opener=None,
	sleeper=time.sleep,
	ranked_match_types: set[int] | None = None,
	should_continue=None,
	on_result=None,
	persistent: bool = False,
) -> dict[str, int]:
	stats = {"imported": 0, "skipped": 0, "errors": 0}
	control = {}
	db_path = getattr(db, "db_path", None)
	def log(message: str) -> None:
		if db_path is None:
			return
		try:
			log_fetch_event(db_path, message)
		except OSError as exc:
			print(f"[WARN] profile {profile_id}: fetch log unavailable: {sanitize_fetch_reason(exc)}")
	log(f"session-start mode={mode} limit={limit}")
	def report(match: str, status: str, reason: str = "") -> None:
		if db_path is not None:
			try:
				log_fetch_result(db_path, profile_id, match, status, reason)
			except OSError as exc:
				print(f"[WARN] profile {profile_id}: fetch log unavailable: {sanitize_fetch_reason(exc)}")
		if on_result:
			on_result(profile_id, match, status, sanitize_fetch_reason(reason))
	if ranked_match_types is None:
		if mode == "any":
			ranked_match_types = set()
		else:
			try:
				ranked_match_types = get_ranked_match_types(delay=delay, opener=opener, sleeper=sleeper)
			except Exception as exc:
				print(f"[ERR] profile {profile_id}: ranked match metadata: {exc}")
				report("leaderboard metadata", "error", str(exc))
				stats["errors"] += 1
				log(f"session-summary imported=0 skipped=0 errors=1")
				return stats
	try:
		if persistent:
			matches = companion_matches(profile_id, mode=mode, ranked_match_types=ranked_match_types,
										delay=delay, opener=opener, sleeper=sleeper,
										should_continue=should_continue,
										target_reached=lambda: stats["imported"] >= limit,
										control=control)
		else:
			payload = json.loads(
				request_bytes(history_url(profile_id), delay=delay, opener=opener, sleeper=sleeper)
			)
			matches = sorted(
				get_matches(payload),
				key=lambda match: match.get("completiontime", match.get("startgametime", 0))
				if isinstance(match.get("completiontime", match.get("startgametime", 0)), (int, float)) else 0,
				reverse=True,
			)
	except Exception as exc:
		print(f"[ERR] profile {profile_id}: match history: {sanitize_fetch_reason(exc)}")
		stats["errors"] += 1
		report("match history", "error", str(exc))
		log("session-summary imported=0 skipped=0 errors=1")
		return stats
	if not persistent:
		log(f"history-received count={len(matches)}")
	seen: set[object] = set()
	for match in matches:
		if should_continue is not None and not should_continue():
			stats["cancelled"] = 1
			break
		if stats["imported"] >= limit:
			break
		match_id = match.get("id")
		identity = match_id if match_id is not None else id(match)
		if identity in seen:
			continue
		seen.add(identity)
		name = f"match {match_id if match_id is not None else 'unknown'}"
		# API timestamps describe elapsed wall time and can include pauses/loading.
		# Do not compare them with the loader's 13-minute in-game threshold; the
		# completed replay loader makes that decision from replay operations.
		if mode not in {"all", "any"} and match_mode(match) != mode:
			print(f"[SKIP] profile {profile_id} {name}: mode mismatch")
			stats["skipped"] += 1
			report(name, "skipped", f"mode mismatch: requested {mode}, observed {match_mode(match)}")
			continue
		match_type_id = match.get("matchtype_id")
		if mode != "any" and (not isinstance(match_type_id, int) or match_type_id not in ranked_match_types):
			print(f"[SKIP] profile {profile_id} {name}: match type is not ranked")
			stats["skipped"] += 1
			report(name, "skipped", "match type is not ranked")
			continue
		match_uuid = match_uuid_metadata(match)
		if match_uuid is None and not persistent:
			print(f"[SKIP] profile {profile_id} {name}: replay GUID unavailable in match metadata")
			stats["skipped"] += 1
			report(name, "skipped", "replay GUID unavailable in match metadata")
			continue
		if already_imported(db, match_uuid):
			print(f"[SKIP-EXISTS] profile {profile_id} {name}: match_uuid={match_uuid}")
			stats["skipped"] += 1
			report(name, "skipped", "already imported")
			continue
		url = replay_url_for_profile(match, profile_id)
		candidates = [profile_id]
		if persistent:
			candidates.extend(pid for pid in companion_participant_ids(match) if pid != profile_id)
		else:
			candidates.extend(
				pid for player in match.get("matchhistoryreportresults", [])
				if isinstance(player, dict)
				for pid in [player.get("profile_id", player.get("profileId"))]
				if isinstance(pid, int) and pid > 0 and pid != profile_id
			)
		candidates = list(dict.fromkeys(candidates))
		if not url:
			print(f"[SKIP] profile {profile_id} {name}: no replay URL for requested profile")
			stats["skipped"] += 1
			report(name, "skipped", "replay URL unavailable for profile")
			continue
		try:
			last_404 = None
			used_pov = None
			for pov in candidates:
				if should_continue is not None and not should_continue():
					stats["cancelled"] = 1
					break
				url = replay_url_for_profile(match, pov)
				if not url:
					continue
				try:
					archive = request_bytes(url, delay=delay, opener=opener, sleeper=sleeper)
					used_pov = pov
					break
				except urllib.error.HTTPError as exc:
					if exc.code != 404:
						raise
					last_404 = exc
			else:
				if last_404:
					raise last_404
				raise ValueError("replay URL unavailable")
			if stats.get("cancelled"):
				break
			with tempfile.TemporaryDirectory(prefix="aoe2-fetch-") as temp_name:
				record = extract_record(
					archive, Path(temp_name), f"{profile_id}-{match_id or 'match'}"
				)
				created = import_record(record, db, expected_uuid=match_uuid)
			if created:
				print(f"[OK] profile {profile_id} {name}: imported all participants")
				stats["imported"] += 1
				reason = f"downloaded POV profile {used_pov}"
				if persistent and match_uuid is None:
					reason += "; Companion listing has no replay GUID, using recording GUID"
				report(name, "imported", reason)
			else:
				print(f"[SKIP-EXISTS] profile {profile_id} {name}: parser UUID already imported")
				stats["skipped"] += 1
				report(name, "skipped", "duplicate UUID after download")
		except (UnsupportedReplay, AnomalousReplayError) as exc:
			print(f"[SKIP-ANOMALY] profile {profile_id} {name}: {exc}")
			log_bad_replay(db.db_path, name, str(exc))
			stats["skipped"] += 1
			report(name, "skipped", f"replay rejected: {exc}")
		except urllib.error.HTTPError as exc:
			if exc.code == 404:
				print(
					f"[ERR] profile {profile_id} {name}: replay URL expired or unavailable (HTTP 404)"
				)
			else:
				print(f"[ERR] profile {profile_id} {name}: HTTP {exc.code}: {exc.reason}")
			stats["errors"] += 1
			report(name, "error", f"HTTP {exc.code}: {exc.reason}")
		except (
			zipfile.BadZipFile,
			EOFError,
			OSError,
			TimeoutError,
			ValueError,
			KeyError,
			TypeError,
			sqlite3.Error,
			zlib.error,
		) as exc:
			print(f"[ERR] profile {profile_id} {name}: {exc}")
			stats["errors"] += 1
			report(name, "error", str(exc))
	if persistent:
		reason = control.get("stop_reason") or (
			"cancelled" if stats.get("cancelled") else "history_exhausted"
		)
		stats["stop_reason"] = reason
		if control.get("error"):
			stats["errors"] += 1
			report("Companion pagination", "error", control["error"])
		elif reason not in {"target_met", "cancelled"} and stats["imported"] < limit:
			report("Companion pagination", "shortfall", reason)
		stats["cancelled"] = int(reason == "cancelled")
		stats["shortfall"] = 0 if stats["cancelled"] else max(0, limit - stats["imported"])
	log(f"session-summary imported={stats['imported']} skipped={stats['skipped']} errors={stats['errors']} cancelled={stats.get('cancelled', 0)}")
	return stats


def main(argv: list[str] | None = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--ids", nargs="*", default=[], metavar="PROFILE_ID")
	parser.add_argument("--ids-file", type=Path)
	parser.add_argument("--limit", type=int, default=50)
	parser.add_argument("--db", type=Path, default=DEFAULT_DB)
	parser.add_argument("--mode", choices=("all", "1v1", "team", "any"), default="1v1")
	parser.add_argument("--delay", type=float, default=1.5)
	parser.add_argument("--persistent", action="store_true", help="page Companion history until the import target is met or history ends")
	args = parser.parse_args(argv)
	try:
		ids = parse_ids(args.ids, args.ids_file)
		if not ids:
			parser.error("Provide --ids and/or --ids-file")
		if args.limit < 1:
			parser.error("--limit must be at least 1")
		if args.delay < 0:
			parser.error("--delay cannot be negative")
		db = MatchDatabase(args.db)
		# The API's current matchtype IDs change over time. Fetch ranked mappings
		# once per batch instead of hard-coding a list or guessing from match count.
		try:
			ranked = set() if args.mode == "any" else get_ranked_match_types(delay=args.delay)
		except Exception as exc:
			print(f"[ERR] ranked match metadata: {exc}")
			safe_log_fetch_event(args.db, f"session-start ids={len(ids)} mode={args.mode} limit={args.limit}")
			safe_log_fetch_event(args.db, f"metadata-error reason={sanitize_fetch_reason(exc)}")
			safe_log_fetch_event(args.db, "session-summary imported=0 skipped=0 errors=1")
			print("Summary: Imported 0, Skipped 0, Errors 1")
			return 1
		all_stats = {"imported": 0, "skipped": 0, "errors": 0, "shortfall": 0}
		safe_log_fetch_event(args.db, f"session-start profiles={len(ids)} mode={args.mode} limit={args.limit}")
		for profile_id in ids:
			stats = fetch_for_player(
				profile_id,
				db,
				limit=args.limit,
				mode=args.mode,
				delay=args.delay,
				ranked_match_types=ranked,
				persistent=args.persistent,
			)
			for key in ("imported", "skipped", "errors"):
				all_stats[key] += stats[key]
			all_stats["shortfall"] += stats.get("shortfall", 0)
			if args.persistent:
				reason = stats.get("stop_reason", "history_exhausted")
				reasons = {"target_met": "target reached", "history_exhausted": "available history ended",
						   "no_progress_page": "page had no new match IDs", "page_bound": "50-page safety limit reached",
						   "page_error": "history page request failed", "cancelled": "cancelled"}
				print(f"Profile {profile_id}: {reasons.get(reason, reason)}; "
					  f"{stats.get('shortfall', 0)} short of target")
		print(
			f"Summary: Imported {all_stats['imported']}, Skipped {all_stats['skipped']}, Errors {all_stats['errors']}"
			+ (f", Target shortfall {all_stats['shortfall']}" if all_stats["shortfall"] else "")
		)
		safe_log_fetch_event(args.db, f"session-summary imported={all_stats['imported']} skipped={all_stats['skipped']} errors={all_stats['errors']}")
		return int(all_stats["errors"] > 0)
	except (ValueError, OSError, sqlite3.Error) as exc:
		parser.error(str(exc))
	return 2


if __name__ == "__main__":
	raise SystemExit(main())
