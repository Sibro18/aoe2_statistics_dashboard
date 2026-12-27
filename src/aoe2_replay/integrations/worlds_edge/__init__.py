"""World's Edge match history and replay download integration."""

import base64
import json
import time
import urllib.parse
import zlib
from uuid import UUID

from aoe2_replay.integrations import http
from aoe2_replay.integrations.models import RemoteMatch

API_URL = "https://aoe-api.worldsedgelink.com/community/leaderboard/getRecentMatchHistory"
LEADERBOARDS_URL = "https://aoe-api.worldsedgelink.com/community/leaderboard/getAvailableLeaderboards"
REPLAY_URL = "https://api.ageofempires.com/api/GameStats/AgeII/GetMatchReplay/"


def history_url(profile_id):
    query = urllib.parse.urlencode({"title": "age2", "profile_ids": json.dumps([profile_id])})
    return f"{API_URL}?{query}"


def get_matches(payload):
    if not isinstance(payload, dict):
        raise ValueError("Match history response is not a JSON object")
    result = payload.get("result")
    if isinstance(result, dict) and result.get("code") not in (None, 0):
        raise ValueError(f"Match history API error: {result.get('message', result.get('code'))}")
    if "matchHistoryStats" not in payload or not isinstance(payload["matchHistoryStats"], list):
        raise ValueError("Match history response has no matchHistoryStats list")
    rows = payload["matchHistoryStats"]
    if any(not isinstance(item, dict) for item in rows):
        raise ValueError("Match history response contains an invalid entry")
    return rows


def replay_guid(match):
    for key in ("match_uuid", "matchUuid", "guid"):
        value = match.get(key)
        if isinstance(value, str) and value.strip():
            try:
                return str(UUID(value.strip()))
            except ValueError:
                continue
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
        position = 1
        for _ in range(metadata[0]):
            if position + 4 > len(metadata):
                return None
            length = int.from_bytes(metadata[position:position + 4], "little")
            position += 4
            if not length or length > len(metadata) - position:
                return None
            field = metadata[position:position + length].decode("ascii")
            position += length
            key, separator, value = field.partition(":")
            if separator and key == "52":
                raw = base64.b64decode(value, validate=True)
                return str(UUID(bytes_le=raw)) if len(raw) == 16 and any(raw) else None
    except (ValueError, UnicodeDecodeError, zlib.error, json.JSONDecodeError):
        return None
    return None


def _profile_ids(raw):
    entries = raw.get("matchhistoryreportresults")
    if not isinstance(entries, list):
        raise ValueError("World's Edge match has no player list")
    ids = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("World's Edge match contains an invalid player")
        value = entry.get("profile_id", entry.get("profileId"))
        if isinstance(value, int) and value > 0 and value not in ids:
            ids.append(value)
    return tuple(ids)


def _mode(count):
    return "1v1" if count == 2 else "team" if count > 2 else None


def remote_match(raw):
    match_id = raw.get("id")
    if type(match_id) is not int or match_id <= 0:
        raise ValueError("World's Edge match has an invalid external match ID")
    ids = _profile_ids(raw)
    urls = raw.get("matchurls", [])
    replay_profile_ids = []
    if urls is not None:
        if not isinstance(urls, list):
            raise ValueError("World's Edge match has invalid replay URLs")
        for item in urls:
            if not isinstance(item, dict):
                raise ValueError("World's Edge match contains an invalid replay URL")
            profile_id = item.get("profile_id")
            if isinstance(profile_id, int) and profile_id > 0 and profile_id not in replay_profile_ids:
                replay_profile_ids.append(profile_id)
    match_type = raw.get("matchtype_id")
    return RemoteMatch("worlds_edge", match_id, ids, replay_guid(raw),
                       _mode(len(raw["matchhistoryreportresults"])),
                       match_type if isinstance(match_type, int) else None,
                       tuple(replay_profile_ids),
                       raw.get("completiontime", raw.get("startgametime"))
                       if isinstance(raw.get("completiontime", raw.get("startgametime")), (int, float))
                       else None)


def fetch_history(profile_id, *, delay=0, opener=None, sleeper=time.sleep):
    data = http.request_bytes(history_url(profile_id), delay=delay, opener=opener, sleeper=sleeper)
    payload = json.loads(data)
    return [remote_match(row) for row in get_matches(payload)]


def replay_url(match_id, profile_id, *, listed_pov=False):
    params = {"matchId": match_id, "profileId": profile_id}
    if listed_pov:
        params["gameId"] = match_id
    query = urllib.parse.urlencode(params)
    return f"{REPLAY_URL}?{query}"


def ranked_match_types(*, delay, opener=None, sleeper=time.sleep):
    query = urllib.parse.urlencode({"title": "age2"})
    data = http.request_bytes(f"{LEADERBOARDS_URL}?{query}", delay=delay, opener=opener, sleeper=sleeper)
    payload = json.loads(data)
    if not isinstance(payload, dict) or not isinstance(payload.get("leaderboards"), list):
        raise ValueError("Leaderboard metadata response has no leaderboards list")
    result = set()
    for board in payload["leaderboards"]:
        if not isinstance(board, dict) or board.get("isranked") not in (1, True):
            continue
        mapping = board.get("leaderboardmap", [])
        if not isinstance(mapping, list):
            raise ValueError("Leaderboard metadata contains invalid mapping")
        for row in mapping:
            if isinstance(row, dict) and isinstance(row.get("matchtype_id"), int):
                result.add(row["matchtype_id"])
    if not result:
        raise ValueError("Leaderboard metadata contained no ranked match types")
    return result
