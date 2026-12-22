"""Fetch and import recent AoE2 DE replays from the World's Edge match API."""
from __future__ import annotations

import argparse
import base64
import gzip
import io
import json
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
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
	sys.path.insert(0, str(ROOT))

from main import AnomalousReplayError, validate_analysis
from parser.analyzers import analyze
from parser.database import MatchDatabase
from parser.loader import UnsupportedReplay, load_replay

API_URL = "https://aoe-api.worldsedgelink.com/community/leaderboard/getRecentMatchHistory"
LEADERBOARDS_URL = "https://aoe-api.worldsedgelink.com/community/leaderboard/getAvailableLeaderboards"
REPLAY_URL = "https://api.ageofempires.com/api/GameStats/AgeII/GetMatchReplay/"
USER_AGENT = "aoe2-replay-parser/1.0 (replay analysis utility)"


def parse_ids(values: list[str] | None = None, ids_file: str | Path | None = None) -> list[int]:
	"""Parse command-line and file profile IDs, preserving order and removing duplicates."""
	ids: list[int] = []
	for value in values or []:
		try:
			ids.append(int(value))
		except (TypeError, ValueError) as exc:
			raise ValueError(f"Invalid profile ID: {value!r}") from exc
	if ids_file:
		for line_number, line in enumerate(Path(ids_file).read_text(encoding="utf-8").splitlines(), 1):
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


def request_bytes(url: str, *, delay: float, retries: int = 4, opener=None, sleeper=time.sleep) -> bytes:
	"""GET one URL, retrying rate limits and transient server failures."""
	open_url = opener or urllib.request.urlopen
	last_error: Exception | None = None
	for attempt in range(retries + 1):
		if delay > 0:
			sleeper(delay)
		request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
		try:
			with open_url(request, timeout=30) as response:
				return response.read()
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
	if not match_uuid:
		return False
	with db.connect() as conn:
		return conn.execute("SELECT 1 FROM matches WHERE match_uuid=?", (match_uuid,)).fetchone() is not None


def replay_url_for_profile(match: dict, profile_id: int) -> str | None:
	urls = match.get("matchurls")
	if not isinstance(urls, list):
		return None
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
	return None


def extract_record(archive: bytes, temp_dir: Path, stem: str) -> Path:
	"""Extract .aoe2record from ZIP/GZIP payloads into a caller-owned temp directory."""
	if archive.startswith(b"PK\x03\x04"):
		with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
			names = [name for name in zipped.namelist() if name.lower().endswith(".aoe2record")]
			if len(names) != 1:
				raise ValueError(f"Expected one .aoe2record in archive, found {len(names)}")
			data = zipped.read(names[0])
	elif archive.startswith(b"\x1f\x8b"):
		data = gzip.decompress(archive)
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


def import_record(path: Path, db: MatchDatabase, expected_uuid: str | None = None) -> bool:
	"""Run the same load/analyze/validate/save pipeline as main.py."""
	perspectives = load_replay(path)
	if expected_uuid is not None and any(replay.match_uuid != expected_uuid for replay in perspectives):
		raise ValueError("Replay GUID does not match the GUID in API match metadata")
	results = [(replay, analyze(replay)) for replay in perspectives]
	for replay, result in results:
		validate_analysis(replay, result)
	return db.save_participants(results) is not None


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
) -> dict[str, int]:
	stats = {"imported": 0, "skipped": 0, "errors": 0}
	if ranked_match_types is None:
		try:
			ranked_match_types = get_ranked_match_types(delay=delay, opener=opener, sleeper=sleeper)
		except Exception as exc:
			print(f"[ERR] profile {profile_id}: ranked match metadata: {exc}")
			stats["errors"] += 1
			return stats
	try:
		payload = json.loads(request_bytes(history_url(profile_id), delay=delay, opener=opener, sleeper=sleeper))
		matches = sorted(
			get_matches(payload),
			key=lambda match: (
				match.get("completiontime", match.get("startgametime", 0))
				if isinstance(match.get("completiontime", match.get("startgametime", 0)), (int, float))
				else 0
			),
			reverse=True,
		)
	except Exception as exc:
		print(f"[ERR] profile {profile_id}: match history: {exc}")
		stats["errors"] += 1
		return stats
	seen: set[object] = set()
	for match in matches:
		if stats["imported"] >= limit:
			break
		match_id = match.get("id")
		identity = match_id if match_id is not None else id(match)
		if identity in seen:
			continue
		seen.add(identity)
		name = f"match {match_id if match_id is not None else 'unknown'}"
		seconds = match_duration_seconds(match)
		if seconds is not None and seconds < 780:
			print(f"[SKIP-SHORT] profile {profile_id} {name}: {seconds}s")
			stats["skipped"] += 1
			continue
		if mode != "all" and match_mode(match) != mode:
			print(f"[SKIP] profile {profile_id} {name}: mode mismatch")
			stats["skipped"] += 1
			continue
		match_type_id = match.get("matchtype_id")
		if not isinstance(match_type_id, int) or match_type_id not in ranked_match_types:
			print(f"[SKIP] profile {profile_id} {name}: match type is not ranked")
			stats["skipped"] += 1
			continue
		match_uuid = match_uuid_metadata(match)
		if match_uuid is None:
			print(f"[SKIP] profile {profile_id} {name}: replay GUID unavailable in match metadata")
			stats["skipped"] += 1
			continue
		if already_imported(db, match_uuid):
			print(f"[SKIP-EXISTS] profile {profile_id} {name}: match_uuid={match_uuid}")
			stats["skipped"] += 1
			continue
		url = replay_url_for_profile(match, profile_id)
		if not url:
			print(f"[SKIP] profile {profile_id} {name}: no replay URL for requested profile")
			stats["skipped"] += 1
			continue
		try:
			archive = request_bytes(url, delay=delay, opener=opener, sleeper=sleeper)
			with tempfile.TemporaryDirectory(prefix="aoe2-fetch-") as temp_name:
				record = extract_record(archive, Path(temp_name), f"{profile_id}-{match_id or 'match'}")
				created = import_record(record, db, expected_uuid=match_uuid)
			if created:
				print(f"[OK] profile {profile_id} {name}: imported all participants")
				stats["imported"] += 1
			else:
				print(f"[SKIP-EXISTS] profile {profile_id} {name}: parser UUID already imported")
				stats["skipped"] += 1
		except (UnsupportedReplay, AnomalousReplayError) as exc:
			print(f"[SKIP-ANOMALY] profile {profile_id} {name}: {exc}")
			log_bad_replay(db.db_path, name, str(exc))
			stats["skipped"] += 1
		except urllib.error.HTTPError as exc:
			if exc.code == 404:
				print(f"[ERR] profile {profile_id} {name}: replay URL expired or unavailable (HTTP 404)")
			else:
				print(f"[ERR] profile {profile_id} {name}: HTTP {exc.code}: {exc.reason}")
			stats["errors"] += 1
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
	return stats


def main(argv: list[str] | None = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--ids", nargs="*", default=[], metavar="PROFILE_ID")
	parser.add_argument("--ids-file", type=Path)
	parser.add_argument("--limit", type=int, default=50)
	parser.add_argument("--db", type=Path, default=Path("data/pro_replays.db"))
	parser.add_argument("--mode", choices=("all", "1v1", "team"), default="1v1")
	parser.add_argument("--delay", type=float, default=1.5)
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
			ranked = get_ranked_match_types(delay=args.delay)
		except Exception as exc:
			print(f"[ERR] ranked match metadata: {exc}")
			print("Summary: Imported 0, Skipped 0, Errors 1")
			return 1
		all_stats = {"imported": 0, "skipped": 0, "errors": 0}
		for profile_id in ids:
			stats = fetch_for_player(
				profile_id, db, limit=args.limit, mode=args.mode, delay=args.delay,
				ranked_match_types=ranked,
			)
			for key in all_stats:
				all_stats[key] += stats[key]
		print(f"Summary: Imported {all_stats['imported']}, Skipped {all_stats['skipped']}, Errors {all_stats['errors']}")
		return int(all_stats["errors"] > 0)
	except (ValueError, OSError, sqlite3.Error) as exc:
		parser.error(str(exc))
	return 2


if __name__ == "__main__":
	raise SystemExit(main())
