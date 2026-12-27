"""Public, headless API for completed Age of Empires II replay recordings."""

from heapq import merge
from typing import Iterable, Iterator

from .analyzers import analyze
from .loader import UnsupportedReplay, load_replay, select_player
from .models import (
    Analysis, Apm, Epoch, FarmTiming, GameEvent, PlayerInfo, RankedUnit,
    ReplayData, Research,
)


def _player_events(replay: ReplayData):
    return ((replay.target_player, event) for event in replay.events)


def iter_events(perspectives: Iterable[ReplayData]) -> Iterator[tuple[PlayerInfo, GameEvent]]:
    """Merge decoded player streams by time and operation sequence.

    Each yielded pair is ``(player, event)``. Equal time and sequence values
    are retained for every player. The function consumes existing perspectives
    and does not decode a recording again.
    """
    streams = (_player_events(replay) for replay in perspectives)
    yield from merge(*streams, key=lambda pair: (pair[1].time_ms, pair[1].seq))


__all__ = [
    "Analysis", "Apm", "Epoch", "FarmTiming", "GameEvent", "PlayerInfo",
    "RankedUnit", "ReplayData", "Research", "UnsupportedReplay", "analyze",
    "iter_events", "load_replay", "select_player",
]
