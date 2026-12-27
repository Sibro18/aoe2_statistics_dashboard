"""Small read-only helpers for replay inspection and calibration tools."""

from pathlib import Path

import aoe2rec_py

from .catalog import TECH_CATALOG as _TECH_CATALOG
from .constants import BUILDING_FARM as _BUILDING_FARM


def technology(tech_id):
    """Return public technology name, category and nominal duration or None."""
    item = _TECH_CATALOG.get(tech_id)
    return None if item is None else (item[0], item[1], item[2])


def technology_records():
    """Return immutable technology records as ``(id, name, category, seconds)``."""
    return tuple((key, value[0], value[1], value[2]) for key, value in _TECH_CATALOG.items())


def is_farm_order(event):
    """Whether an event is a decoded farm construction order."""
    return event.cmd_type == "Build" and event.payload.get("building_id") == _BUILDING_FARM


def raw_recording(path):
    """Return the complete upstream decoded structure for evidence export."""
    return aoe2rec_py.parse_rec(Path(path).read_bytes())


def recorded_chat(path):
    """Return upstream chat summary entries for a recording."""
    with Path(path).open("rb") as stream:
        return aoe2rec_py.RecSummary(stream).get_chat()


__all__ = ["is_farm_order", "raw_recording", "recorded_chat", "technology", "technology_records"]
