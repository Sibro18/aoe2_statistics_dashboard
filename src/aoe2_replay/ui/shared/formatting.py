"""Text formatting used by dashboard widgets and worker result rows."""


def format_time(ms):
    if ms is None:
        return "—"
    seconds = int(ms // 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def format_delta(ms):
    if ms is None:
        return "—"
    seconds = round(abs(ms) / 1000)
    sign = "+" if ms > 0 else "-" if ms < 0 else ""
    minutes, seconds = divmod(seconds, 60)
    return f"{sign}{minutes}m {seconds:02d}s" if minutes else f"{sign}{seconds}s"


def outcome(value):
    return {1: "WIN", 0: "LOSS", None: "UNKNOWN"}.get(value, "UNKNOWN")


def match_columns(m):
    opponent_elos = tuple(sorted((o.elo for o in m.opponents if o.elo is not None)))
    return [
        {"text": m.played_at, "sort": m.played_at},
        m.player.name,
        {"text": m.player.elo if m.player.elo is not None else "Unrated", "sort": m.player.elo},
        {"text": format_time(m.duration_ms), "sort": m.duration_ms},
        m.map_name,
        f"{m.player.civ} vs " + (", ".join(o.civ for o in m.opponents) or "Unknown"),
        {
            "text": ", ".join(str(o.elo) if o.elo is not None else "Unrated" for o in m.opponents)
            or "Unknown",
            "sort": opponent_elos if opponent_elos else None,
        },
        {"text": outcome(m.player.winner), "sort": m.player.winner},
    ]
