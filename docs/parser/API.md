# Reading a completed replay from another Python project

Use [`aoe2_replay.parser`](../../src/aoe2_replay/parser/__init__.py) to read
a local `.aoe2record` file. The base package needs Python 3.11 or newer and
installs the pinned native decoder. The parser runs without Qt, SQLite, HTTP
or a running dashboard.

## Try the example

From the visualization project's virtual environment, install this repository
and run the [timeline example](../../examples/replay_events.py). Replace the
two paths with your checkout and a completed recording.

```bash
AOE2=/path/to/aoe2
python -m pip install -e "$AOE2"
python "$AOE2/examples/replay_events.py" /path/to/match.aoe2record
```

In your application, decode the file once and reuse the perspectives.

```python
from aoe2_replay.parser import iter_events, load_replay

views = load_replay("match.aoe2record")
game = views[0]
print(game.match_uuid, game.played_at, game.duration_ms)
for player in game.all_players:
    print(player.replay_slot, player.name, player.aoe_user_id)

for player, event in iter_events(views):
    if event.cmd_type == "Build":
        building = event.payload.get("building_id")
        x, y = event.payload.get("x"), event.payload.get("y")
        if None not in (building, x, y):
            print(event.time_ms, event.seq, player.replay_slot, building, x, y)
```

This prints construction orders. A visualization can mark where a player
issued an order. It cannot infer whether a foundation appeared or when the
building finished from that order alone.

## Match and player identity

`load_replay(path)` accepts a string or `pathlib.Path` and returns a nonempty
list of `ReplayData` objects, one per recorded human in header order. Each
view carries the match metadata, a shared `all_players` roster, its
`target_player` and that player's sorted `events`. Treat the returned data
as read-only. A human with no commands can have an empty stream.

| Field | How to use it |
| --- | --- |
| `match_uuid` | Replay GUID as text, or the file's SHA-256 hex digest if the GUID is absent or invalid. Treat the identity as an opaque string. |
| `played_at`, `duration_ms` | UTC ISO 8601 start time and elapsed game duration in milliseconds. Use elapsed time for playback. |
| `game_build`, `game_map_id`, `map_name`, `initial_age` | Recorded or mapped metadata. IDs and age can be missing. The name can be a fallback. |
| `PlayerInfo.replay_slot` | Player identity within this recording. Slots can have gaps. Use this value to associate events with people. |
| `aoe_user_id`, `color_number`, `team_id` | Optional external profile, display color and team. None of these is a slot index. |
| `name`, `civilization`, `civ_name`, `elo`, `winner` | Recorded player details. Elo and outcome can be unknown. Preserve `winner is None` separately from a loss. |

Use `select_player(game.all_players, name)` for a unique name match after
trimming whitespace and folding case. It raises `ValueError` on missing or
ambiguous names. For a known slot, select its view directly.

## Event order and payloads

`iter_events(views)` yields `(PlayerInfo, GameEvent)` pairs from one recording
in ascending `(time_ms, seq)` order. Pass all views once, or a subset for
specific players. The iterator merges existing streams without a second
decode. For one player, `view.events` already has that order.

- `time_ms` is elapsed game time. Actions use recorded world time. System
  notices use the sync clock. Actions outside `0 <= time_ms < duration_ms`
  are omitted. A system notice can occur exactly at the end.
- `seq` is the zero-based operation index in the decoded chapter. Indices can
  have gaps or be shared by multiple events. Keep ties and preserve iterator
  order. A timestamp or sequence number alone is insufficient as a unique key.
- `source` is `"action"` or `"system"`. `cmd_type` names the command.
  `payload` is a dictionary. Read optional fields defensively and tolerate
  unfamiliar commands. Skip unsupported details without discarding the
  rest of the timeline.

| Command | Useful payload fields and limits |
| --- | --- |
| `Move`, `Interact` | `x`, `y`, `target_id`, `unit_ids` when available. Missing selection data leaves the actors uncertain. |
| `Build` | Decoded orders can include `building_id`, `x`, `y`, `selected` and `unit_ids`. An undecodable order is retained with `building_id=None`. |
| `DeQueue` | `unit_id`, `amount` and sometimes `building_ids`. A positive amount is the number requested. Production and survival are unknown. |
| `Research` | `technology_type`, optional `building_id` or `building_ids`. This is a click. Multiple selected buildings can make the actual queue ambiguous. |
| `Order` | An `order_type` of `"Unqueue"` can include `object_ids` and `technology_type`. The specific item may be unknown. |
| `Stop`, `Delete`, `Stance`, `Formation`, `Patrol` | Selected `unit_ids` for recognized layouts. A decoded single-waypoint patrol can include `x` and `y`. |
| `SystemAge` | A recognized age notification with `source="system"` and `age` equal to `"feudal"`, `"castle"` or `"imperial"`. Analysis applies additional consistency checks. |

## Optional metrics and diagnostics

`analyze(view)` computes an `Analysis` from the decoded perspective. It
includes APM summary statistics over full minutes, estimated `farm_timings`,
`farm_incomplete`, `researches`, age `epochs` and ranked unit requests in
`units`. Keep `Research.status` and `timing_source` alongside any displayed
finish time. Timing sources include `observed`, `automatic`, `estimated` and
`None`. See [metric limitations](UNRESOLVED_PROBLEMS.md).

The [inspection helpers](../../src/aoe2_replay/parser/tools.py) in
`aoe2_replay.parser.tools` serve calibration and diagnostics.
`is_farm_order(event)` recognizes a decoded farm order. `technology(id)`
looks up name, category and nominal duration in seconds, returning `None`
for unknown IDs. `technology_records()` includes the ID with each entry.
`raw_recording(path)` and `recorded_chat(path)` each read the file separately
and can expose private data. Keep [raw evidence](REPLAY_EVIDENCE.md) local.

## Inputs and limits

Handle `UnsupportedReplay` before its parent `ValueError`. The parser rejects
restored or multi-chapter recordings, missing or duplicate human slots,
recordings shorter than 13 game minutes and incomplete or inconsistent
end-of-game data. A file read can raise `OSError`. Invalid decoder input
can raise `ValueError`.

The loader reads a complete file into memory. The event stream excludes
ordinary chat, nonhuman actions and many raw operations. It cannot provide
an authoritative simulation of positions, production, visibility or damage.
The dashboard database holds selected metrics and downloaded replays are
temporary. A database match ID alone cannot reconstruct the timeline. Keep
the original recording available to the separate visualization project.
Recording retention and a cross-language exchange format remain undecided.
