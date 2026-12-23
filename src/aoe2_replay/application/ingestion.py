"""Headless replay import workflow shared by file and API commands."""

from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias
from uuid import UUID

from aoe2_replay.replay.analyzers import analyze
from aoe2_replay.replay.loader import load_replay, select_player
from aoe2_replay.replay.models import Analysis, ReplayData
from aoe2_replay.storage.writer import MatchDatabase

AnalysisPair: TypeAlias = tuple[ReplayData, Analysis]


class AnomalousReplayError(ValueError):
    """A decoded replay violates a required sanity check."""


def validate_analysis(replay: ReplayData, result: Analysis) -> None:
    if replay.initial_age != "dark":
        return
    finished = {}
    for row in result.researches:
        if row.category == "age" and row.finished_at_ms is not None:
            finished.setdefault(row.tech_name, []).append(row.finished_at_ms)
    finished = {name: min(times) for name, times in finished.items()}
    feudal, castle, imperial = (
        finished.get(name) for name in ("Feudal Age", "Castle Age", "Imperial Age")
    )
    slot, name = replay.target_player.replay_slot, replay.target_player.name
    if castle is not None and feudal is None:
        raise AnomalousReplayError(
            f"slot {slot} ({name}): Castle Age completed without Feudal Age completion"
        )
    if imperial is not None and (castle is None or feudal is None):
        raise AnomalousReplayError(
            f"slot {slot} ({name}): Imperial Age completed without Castle and Feudal Age completion"
        )
    if castle is not None and not feudal < castle:
        raise AnomalousReplayError(
            f"slot {slot} ({name}): Feudal and Castle Age completion times are not chronological"
        )
    if imperial is not None and (castle is None or not castle < imperial):
        raise AnomalousReplayError(
            f"slot {slot} ({name}): Castle and Imperial Age completion times are not chronological"
        )
    if result.apm.apm_median is None:
        raise AnomalousReplayError(f"slot {slot} ({name}): APM median is NULL")


@dataclass(frozen=True)
class ImportResult:
    status: str
    match_uuid: str | None = None
    match_id: int | None = None
    participants: int = 0
    reason: str | None = None
    analyses: tuple[AnalysisPair, ...] = ()


def import_replay(
    path: str | Path,
    writer: MatchDatabase,
    *,
    expected_uuid: str | UUID | None = None,
    player_name: str | None = None,
    reanalyze: bool = False,
) -> ImportResult:
    """Decode once, analyze and validate all human perspectives, then commit atomically."""
    perspectives = load_replay(Path(path))
    replay_uuid = perspectives[0].match_uuid
    if expected_uuid is not None and UUID(str(expected_uuid)) != UUID(str(replay_uuid)):
        raise ValueError(f"Replay GUID does not match: expected {expected_uuid}, got {replay_uuid}")
    if player_name is not None:
        select_player(perspectives[0].all_players, player_name)
    analyses = [(replay, analyze(replay)) for replay in perspectives]
    for replay, result in analyses:
        validate_analysis(replay, result)
    match_id = writer.save_participants(analyses, reanalyze=reanalyze)
    if match_id is None:
        return ImportResult(
            "duplicate",
            str(replay_uuid),
            writer.match_id_for_uuid(str(replay_uuid)),
            len(analyses),
            analyses=tuple(analyses),
        )
    return ImportResult(
        "imported", str(replay_uuid), match_id, len(analyses), analyses=tuple(analyses)
    )
