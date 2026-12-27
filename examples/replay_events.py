"""Print a small chronological event view from a completed recording."""

import argparse
from pathlib import Path

from aoe2_replay.parser import iter_events, load_replay


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("recording", type=Path)
    path = cli.parse_args().recording
    try:
        perspectives = load_replay(path)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    first = perspectives[0]
    print(f"Match {first.match_uuid} | {first.played_at} | {first.duration_ms} ms")
    for player in first.all_players:
        print(f"Player slot {player.replay_slot}: {player.name} ({player.civ_name})")
    for player, event in iter_events(perspectives):
        detail = ""
        if event.cmd_type == "Build":
            building_id = event.payload.get("building_id")
            detail = f" building={'unknown' if building_id is None else building_id}"
        elif event.cmd_type == "DeQueue":
            detail = (f" unit={event.payload.get('unit_id', 'unknown')}"
                      f" requested={event.payload.get('amount', 'unknown')}")
        elif event.cmd_type == "SystemAge":
            detail = f" age={event.payload.get('age', 'unknown')}"
        print(f"{event.time_ms:>8} ms seq={event.seq:>5} slot={player.replay_slot} "
              f"{event.cmd_type}{detail}")


if __name__ == "__main__":
    main()
