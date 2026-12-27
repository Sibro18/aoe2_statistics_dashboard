"""Read-only query coordination for dashboard and headless callers."""

from dataclasses import asdict
from dataclasses import replace

from aoe2_replay.analytics.dashboard import calculate
from aoe2_replay.analytics.match_summary import game_summary
from aoe2_replay.storage.reader import Database, Filters, Match, Person


def _options(db, payload):
    matches = db.matches(Filters(payload["player_id"]))
    return {
        "maps": sorted({match.map_name for match in matches}, key=str.casefold),
        "civs": sorted({match.player.civ for match in matches}, key=str.casefold),
        "opponents": sorted({match.opponent_civ for match in matches}, key=str.casefold),
    }


def _research_options(db, payload):
    base = Filters(**payload["filters"])
    unit_scope = replace(
        base,
        unit_name=None,
        unit_rank=payload.get("suggestion_rank"),
    )
    scoped = replace(base, unit_name=payload.get("unit_name"))
    unit_matches = db.matches(unit_scope, include_research=False)
    tech_matches = db.matches(scoped, include_research=True)
    units = {
        unit["unit_name"]
        for match in unit_matches
        for unit in match.units
        if (base.unit_epoch is None or unit.get("epoch_name") == base.unit_epoch)
        and (
            base.unit_rank is None
            or unit.get("rank") == 1
            or (base.unit_rank == 3 and unit.get("rank") in (1, 2, 3))
        )
    }
    techs = {
        (research["tech_id"], research["tech_name"], research["category"])
        for match in tech_matches
        for research in match.researches
    }
    return {
        "units": sorted(units, key=str.casefold),
        "techs": sorted(techs, key=lambda tech: (tech[1].casefold(), tech[2], tech[0])),
    }


def _attach_selected_research(db, matches, filters, tech_id):
    by_id = {match.match_player_id: match for match in matches}
    for row in db.selected_research(filters.player_id, tech_id):
        match = by_id.get(row["match_player_id"])
        if match is not None:
            match.researches.append(dict(row))


def _read(db, operation, payload):
    if operation == "players":
        return [dict(row) for row in db.players()]
    if operation == "game_summary":
        return db.game_summary_rows(payload["match_id"])
    if operation == "matches":
        return [asdict(match) for match in db.matches(Filters(**payload["filters"]))]
    if operation == "games":
        return db.game_list_rows(Filters(**payload["filters"]))
    if operation == "options":
        return _options(db, payload)
    if operation == "research_options":
        return _research_options(db, payload)
    if operation == "analytics":
        filters = Filters(**payload["filters"])
        matches = db.matches(filters, include_research=False)
        if payload["kind"] == "research":
            _attach_selected_research(db, matches, filters, payload["tech_id"])
        return matches
    raise ValueError(f"Unknown query: {operation}")


def run_query(db_path, operation, payload):
    """Read query data, closing SQLite before calculating dashboard statistics."""
    db = Database(db_path)
    try:
        result = _read(db, operation, payload)
    finally:
        db.close()
    if operation == "analytics":
        return calculate(payload["kind"], result, payload)
    if operation == "game_summary":
        return game_summary(result)
    return result


def match_from_dict(data):
    """Restore a pickled match dictionary to its typed reader models."""
    values = dict(data)
    values["player"] = Person(**values["player"])
    values["opponents"] = [Person(**person) for person in values["opponents"]]
    return Match(**values)
