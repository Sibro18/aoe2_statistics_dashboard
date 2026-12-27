"""Pure dashboard statistics over read-only match models."""

from dataclasses import asdict
from statistics import median

from .analytics import (
    apm_buckets,
    batches,
    elo_bracket_groups,
    farm_batch_winrates,
    farm_value,
    farm_win_loss_values,
    research_quartiles,
    win_loss_metric,
)


def farm_statistics(matches):
    """Return each farm's median timing and observed sample count in one pass."""
    values = {number: [] for number in range(1, 16)}
    for match in matches:
        for number, timing in match.farms.items():
            if number in values:
                values[number].append(timing)
    return {
        number: (median(timings) if timings else None, len(timings))
        for number, timings in values.items()
    }


def research_timing_value(match, tech_id, tech_name, category, timing_key):
    """Return one per-game median for the fully selected research identity."""
    values = [
        row[timing_key]
        for row in match.researches
        if row.get("tech_id") == tech_id
        and row.get("tech_name") == tech_name
        and (category is None or row.get("category") == category)
        and row.get(timing_key) is not None
    ]
    return median(values) if values else None


def _farm_analytics(matches, payload):
    size = payload["size"]
    farm_number = payload["farm_no"]
    metric = lambda match: farm_value(match, farm_number)
    return {
        "trend": [asdict(batch) for batch in batches(matches, size, metric)],
        "brackets": elo_bracket_groups(matches, metric),
        "winrate": [asdict(batch) for batch in farm_batch_winrates(matches, size, farm_number)],
        "winloss": farm_win_loss_values(matches, farm_number),
        "farm_stats": farm_statistics(matches),
        "matches": matches,
    }


def _apm_analytics(matches, payload):
    size = payload["size"]
    keys = payload["metrics"]
    series = {
        key: [
            asdict(batch)
            for batch in batches(
                [match for match in matches if match.apm.get(key) is not None],
                size,
                lambda match, metric=key: (
                    match.apm[metric] * (100 if metric == "apm_efficiency" else 1)
                ),
            )
        ]
        for key in keys
    }
    brackets = {
        key: elo_bracket_groups(
            matches,
            lambda match, metric=key: (
                None
                if match.apm.get(metric) is None
                else match.apm[metric] * (100 if metric == "apm_efficiency" else 1)
            ),
        )
        for key in keys
    }
    return {
        "series": series,
        "brackets": brackets,
        "buckets": apm_buckets(matches, payload["bucket"]),
        "winloss": {key: win_loss_metric(matches, key) for key in ("apm_median", "eapm_median")},
        "matches": matches,
    }


def _research_analytics(matches, payload):
    size = payload["size"]
    tech_id = payload["tech_id"]
    tech_name = payload["tech"]
    category = payload.get("category")
    timing_key = payload["timing"]
    value = lambda match: research_timing_value(match, tech_id, tech_name, category, timing_key)
    quartiles, winloss = research_quartiles(matches, tech_id, category, timing_key, tech_name)
    return {
        "trend": [asdict(batch) for batch in batches(matches, size, value)],
        "brackets": elo_bracket_groups(matches, value),
        "quartiles": [asdict(quartile) for quartile in quartiles],
        "winloss": winloss,
        "matches": matches,
    }


def calculate(kind, matches, payload):
    """Calculate selected dashboard data while retaining its source matches."""
    calculators = {
        "farm": _farm_analytics,
        "apm": _apm_analytics,
        "research": _research_analytics,
    }
    calculator = calculators.get(kind)
    if calculator is None:
        return {"empty": True, "matches": matches}
    return calculator(matches, payload)
