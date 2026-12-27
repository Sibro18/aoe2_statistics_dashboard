"""AoE2 Companion paginated match history integration."""

import json
import time
import urllib.parse

from aoe2_replay.integrations import http
from aoe2_replay.integrations.models import RemoteMatch

MATCHES_URL = "https://data.aoe2companion.com/api/matches"


def _remote(item):
    match_id = item.get("matchId")
    if type(match_id) is not int or match_id <= 0:
        raise ValueError("AoE2 Companion match has an invalid external match ID")
    teams = item.get("teams", [])
    if not isinstance(teams, list) or any(not isinstance(team, dict) for team in teams):
        raise ValueError("AoE2 Companion match has invalid teams")
    players = []
    participant_count = 0
    for team in teams:
        members = team.get("players", [])
        if not isinstance(members, list):
            raise ValueError("AoE2 Companion match has invalid team players")
        for player in members:
            if not isinstance(player, dict):
                continue
            participant_count += 1
            profile_id = player.get("profileId")
            if isinstance(profile_id, int) and profile_id > 0 and profile_id not in players:
                players.append(profile_id)
    mode = "1v1" if participant_count == 2 else "team" if participant_count > 2 else None
    urls = item.get("matchurls", [])
    replay_urls = []
    if urls is not None:
        if not isinstance(urls, list):
            raise ValueError("AoE2 Companion match has invalid replay URLs")
        for entry in urls:
            if not isinstance(entry, dict):
                raise ValueError("AoE2 Companion match contains an invalid replay URL")
            profile_id = entry.get("profileId")
            if isinstance(profile_id, int) and profile_id > 0:
                replay_urls.append(profile_id)
    leaderboard = item.get("internalLeaderboardId")
    return RemoteMatch("aoe2_companion", match_id, tuple(players), None, mode,
                       leaderboard if isinstance(leaderboard, int) else None,
                       tuple(replay_urls))


def fetch_page(profile_id, page, *, delay=0, opener=None, sleeper=time.sleep):
    query = urllib.parse.urlencode({"profile_ids": profile_id, "use_enums": "true",
                                    "page": page, "per_page": 50})
    data = http.request_bytes(f"{MATCHES_URL}?{query}", delay=delay, opener=opener, sleeper=sleeper)
    payload = json.loads(data)
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
        raise ValueError(f"Companion match response malformed on page {page}")
    result = payload.get("result")
    if isinstance(result, dict) and result.get("code") not in (None, 0):
        raise ValueError(f"Companion match API error: {result.get('message', result.get('code'))}")
    items = payload["matches"]
    if any(not isinstance(item, dict) for item in items):
        raise ValueError(f"Companion match response contains invalid entry on page {page}")
    return [_remote(item) for item in items]


def paginated_matches(profile_id, *, delay, opener=None,
                      sleeper=time.sleep, max_pages=50, should_continue=None,
                      target_reached=None, control=None):
    """Yield typed, unique matches and preserve explicit pagination stop reasons."""
    seen = set()
    for page in range(1, max_pages + 1):
        if should_continue is not None and not should_continue():
            if control is not None:
                control["stop_reason"] = "cancelled"
            return
        if target_reached is not None and target_reached():
            if control is not None:
                control["stop_reason"] = "target_met"
            return
        try:
            matches = fetch_page(profile_id, page, delay=delay, opener=opener, sleeper=sleeper)
        except Exception as exc:
            if control is not None:
                control["stop_reason"] = "malformed" if isinstance(exc, ValueError) else "page_error"
                control["error"] = str(exc)
            return
        if should_continue is not None and not should_continue():
            if control is not None:
                control["stop_reason"] = "cancelled"
            return
        fresh = []
        for match in matches:
            if match.external_match_id not in seen:
                seen.add(match.external_match_id)
                fresh.append(match)
        if not fresh:
            if control is not None:
                control["stop_reason"] = "history_exhausted" if not matches else "no_progress_page"
            return
        for match in fresh:
            if should_continue is not None and not should_continue():
                if control is not None:
                    control["stop_reason"] = "cancelled"
                return
            if target_reached is not None and target_reached():
                if control is not None:
                    control["stop_reason"] = "target_met"
                return
            yield match
        if should_continue is not None and not should_continue():
            if control is not None:
                control["stop_reason"] = "cancelled"
            return
        if target_reached is not None and target_reached():
            if control is not None:
                control["stop_reason"] = "target_met"
            return
        if len(matches) < 50:
            if control is not None:
                control["stop_reason"] = "history_exhausted"
            return
    if control is not None:
        control["stop_reason"] = "page_bound"
