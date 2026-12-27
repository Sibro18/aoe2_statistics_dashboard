import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import aoe2rec_py

from .binary_decoder import decode_build, interrupt_ids, tactical_selection
from .constants import CIV_NAMES, MAPS_CATALOG
from .models import GameEvent, PlayerInfo, ReplayData


class UnsupportedReplay(ValueError):
	"""Recording lacks a continuous, complete time base."""


AGE_LABELS = {
	"Feudal": "feudal", "Castle": "castle", "Imperial": "imperial",
	"Феодальная": "feudal", "Замковая": "castle", "Имперская": "imperial",
	"封建": "feudal", "城堡": "castle", "帝王": "imperial",
}
AGE_MESSAGE = re.compile(
	r"(?:<player_id,(\d+),\d+> advanced to the (Feudal|Castle|Imperial) Age\.|"
	r"Игрок <player_id,(\d+),\d+> перешел в новую эпоху: (Феодальная|Замковая|Имперская) эпоха\.|"
	r"<player_id,(\d+),\d+>升级至(封建|城堡|帝王)时代。)"
)


def select_player(players: list[PlayerInfo], name: str) -> PlayerInfo:
	matches = [p for p in players if p.name.strip().casefold() == name.strip().casefold()]
	if len(matches) != 1:
		reason = "Ambiguous" if matches else "Unknown"
		raise ValueError(f"{reason} player {name!r}. Available: {[p.name for p in players]}")
	return matches[0]


def _partition_events(ops, slots, initial_age=None):
	"""Route one decoded stream by replay slot using the shared sync clock."""
	events = {slot: [] for slot in slots}
	clock = 0
	resigned = set()
	for seq, op in enumerate(ops):
		if "Sync" in op:
			delta = op["Sync"]["time_increment"]
			if delta < 0:
				raise UnsupportedReplay("Non-monotonic sync clock")
			clock += delta
		elif "Chat" in op and clock > 0:
			# Some files begin with stray chat from outside the game at time zero.
			try:
				chat = json.loads(op["Chat"]["text"])
			except (ValueError, KeyError, TypeError):
				continue
			if not isinstance(chat, dict) or chat.get("player") not in events:
				continue
			match = AGE_MESSAGE.fullmatch(str(chat.get("message")))
			if match:
				player_id = int(match[1] or match[3] or match[5])
				age_label = match[2] or match[4] or match[6]
				if player_id != chat["player"] or (initial_age == "dark" and clock < 60_000):
					continue
				events[chat["player"]].append(
					GameEvent(clock, "SystemAge", {"age": AGE_LABELS[age_label]}, seq, "system")
				)
		elif "Action" in op:
			action = op["Action"]
			t = action["world_time"]
			for kind, payload in action["action_data"].items():
				if not isinstance(payload, dict):
					continue
				actor = payload.get("player_id")
				if kind == "Resign":
					resigned.add(actor)
				if actor not in events:
					continue
				if kind in ("Stance", "Formation", "Patrol") and "data" in payload:
					payload = {**payload, **tactical_selection(kind, payload["data"])}
				if kind in ("Stop", "Delete") and "data" in payload:
					payload = {**payload, "unit_ids": interrupt_ids(kind, payload["data"])}
				if kind == "Build":
					try:
						payload = {**payload, **decode_build(payload["data"])}
					except (KeyError, ValueError, TypeError):
						# Preserve the order for APM. The farm analyzer will mark coverage incomplete and continue.
						payload = {**payload, "building_id": None}
				events[actor].append(GameEvent(t, kind, payload, seq))
	if clock <= 0 or not ops or "PostGame" not in ops[-1]:
		raise UnsupportedReplay("Incomplete recording (missing duration or postgame)")
	for block in ops[-1]["PostGame"].get("blocks", []):
		end = block.get("WorldTime", {}).get("world_time")
		if end is not None and end != clock:
			raise UnsupportedReplay("Postgame time disagrees with sync clock")
	for slot, stream in events.items():
		events[slot] = sorted(
			(
				e
				for e in stream
				if 0 <= e.time_ms < clock or (e.time_ms == clock and e.source == "system")
			),
			key=lambda e: (e.time_ms, e.seq),
		)
	return events, clock, resigned


def extract_events(ops, replay_slot):
	streams, duration, resigned = _partition_events(ops, {replay_slot})
	return streams[replay_slot], duration, resigned


def _duel_ratings(postgame):
	"""The DE leaderboard uses zero-based slots. All six manual duel checks agree."""
	boards = [
		board
		for block in postgame.get("blocks", [])
		for board in block.get("Leaderboards", {}).get("leaderboards", [])
	]
	if len(boards) != 1:
		return {}
	ratings = {}
	for player in boards[0].get("players", []):
		index, elo = player.get("player_number"), player.get("elo")
		if not isinstance(index, int) or index < 0 or not isinstance(elo, int) or elo <= 0:
			continue
		ratings.setdefault(index + 1, set()).add(elo)
	return {slot: next(iter(values)) for slot, values in ratings.items() if len(values) == 1}


def load_replay(rec_path: str | Path) -> list[ReplayData]:
	path = Path(rec_path)
	raw = path.read_bytes()
	try:
		chapters = aoe2rec_py.parse_rec(raw)["chapters"]
	except BaseException as exc:
		# The native decoder can raise PyO3 PanicException on truncated data.
		if type(exc).__name__ != "PanicException" and not isinstance(exc, Exception):
			raise
		raise ValueError("Invalid replay data") from exc
	if not chapters:
		raise ValueError("Invalid recording (no chapters)")
	if len(chapters) != 1:
		raise UnsupportedReplay("Expected exactly one chapter")
	chapter = chapters[0]
	header = chapter["zheader"]
	if header["replay"]["world_time"] or header.get("initial", {}).get("restore_time"):
		raise UnsupportedReplay("Restored recording")
	settings = header["game_settings"]
	humans = [p for p in settings["players"] if p["player_type"] == 2]
	players = []
	teams = set()
	for p in humans:
		civ = p["civ_id"]
		slot = p["player_number"]
		color = p.get("color_id")
		profile = p.get("profile_id") or 0
		team = p["resolved_team_id"]
		players.append(
			PlayerInfo(
				p["name"],
				slot,
				civ,
				CIV_NAMES.get(civ, f"Civ #{civ}"),
				profile if profile > 0 else None,
				team_id=team if team > 1 else None,
				color_number=color + 1 if isinstance(color, int) and 0 <= color < 8 else None,
			)
		)
		teams.add(team if team > 1 else -slot)
	if not players or len({p.replay_slot for p in players}) != len(players):
		raise UnsupportedReplay("Missing or duplicate human player slots")
	slots = {p.replay_slot for p in players}
	initial_age = {2: "dark", 3: "feudal", 4: "castle", 5: "imperial"}.get(
		settings.get("starting_age_id")
	)
	streams, duration, resigned = _partition_events(chapter["operations"], slots, initial_age)
	if duration < 780_000:
		raise UnsupportedReplay("Match shorter than 13 minutes")
	match_type = "undefined"
	if len(teams) == 2 and len(humans) == len(settings["players"]):
		if len(players) == 2:
			match_type = "1v1"
			# A lone resignation resolves a duel. Team games require stronger evidence.
			if len(resigned) == 1 and resigned <= {p.replay_slot for p in players}:
				for p in players:
					p.winner = p.replay_slot not in resigned
		else:
			match_type = "team"
	if match_type == "1v1" and settings.get("ranked"):
		ratings = _duel_ratings(chapter["operations"][-1]["PostGame"])
		for player in players:
			player.elo = ratings.get(player.replay_slot)
	guid = bytes(settings.get("guid") or [])
	match_uuid = (
		str(UUID(bytes_le=guid))
		if len(guid) == 16 and any(guid)
		else hashlib.sha256(raw).hexdigest()
	)
	map_id = settings.get("resolved_map_id") or settings.get("selected_map_id")
	meta = MAPS_CATALOG.get(map_id, {})
	return [
		ReplayData(
			match_uuid=match_uuid,
			file_name=path.name,
			played_at=datetime.fromtimestamp(settings["timestamp"], UTC).isoformat(),
			duration_ms=duration,
			target_player=target,
			all_players=players,
			events=streams[target.replay_slot],
			initial_age=initial_age,
			game_build=header.get("build"),
			standard_rules=settings.get("game_type", 0) == 0
			and not any(
				settings.get(key)
				for key in ("all_techs", "modded_dataset", "cheats", "turbo_enabled", "handicap")
			),
			game_map_id=map_id,
			map_name=meta.get("name", f"Map #{map_id}" if map_id is not None else "Unknown"),
			map_openness=meta.get("openness", "unknown"),
			map_water_type=meta.get("water_type", "unknown"),
			match_type=match_type,
			is_rated=bool(settings.get("ranked")),
		)
		for target in players
	]


def load_replay_for_player(rec_path: str | Path, player_name: str) -> ReplayData:
	perspectives = load_replay(rec_path)
	target = select_player(perspectives[0].all_players, player_name)
	return next(r for r in perspectives if r.target_player == target)
