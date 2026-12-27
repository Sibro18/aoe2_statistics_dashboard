"""Managed library lifecycle and single replay import service."""

from aoe2_replay.application.ingestion import AnomalousReplayError, import_replay
from aoe2_replay.parser import UnsupportedReplay
from aoe2_replay.storage.writer import (
    DEFAULT_DB,
    MatchDatabase,
    SchemaUpgradeRequired,
)

__all__ = ["DEFAULT_DB", "SchemaUpgradeRequired", "initialize_managed_library", "import_one"]


def initialize_managed_library(path=DEFAULT_DB):
    """Initialize or validate the managed writer library."""
    MatchDatabase(path)


def import_one(library, replay_path):
    """Decode and atomically import one replay through the application workflow."""
    try:
        writer = MatchDatabase(library)
        result = import_replay(replay_path, writer)
    except UnsupportedReplay as exc:
        return {"status": "unsupported", "reason": str(exc)}
    except AnomalousReplayError as exc:
        return {"status": "rejected", "reason": str(exc)}
    except Exception as exc:
        return {"status": "failed", "reason": str(exc)}
    summary = {}
    if result.match_id is not None:
        try:
            summary = writer.match_summary(result.match_id)
        except Exception as exc:
            summary = {"summary_error": str(exc)}
    return {
        "status": result.status,
        "match_id": result.match_id,
        "match_uuid": result.match_uuid,
        "summary": summary,
    }
