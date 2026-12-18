# AoE2 DE replay parser

Analyze one player's performance in Age of Empires II Definitive Edition recordings. The CLI reads a file or a directory, prints a report and stores the results in SQLite.

## Quick start

Tested on Linux x86_64 with Python 3.11 and SQLite 3.40.1. Run these commands from the project root.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py replays --player "Sibro"
```

Place your own `.aoe2record` files in `replays/` and replace Sibro with your in-game name. With no arguments, the CLI scans that folder for Sibro. A directory import reads its immediate files only.

To recompute a previously imported game or use a separate database, run one of these commands.

```bash
.venv/bin/python main.py replays/4.aoe2record --player "Sibro" --reanalyze
.venv/bin/python main.py replays --player "Sibro" --db data/trial.db
```

The default database is `data/replays.db`. The parser skips duplicate match and player pairs. Reanalysis replaces their metrics in one transaction. If an older schema is incompatible, choose a fresh database path and import the original recordings again.

## Reading the report

- APM and eAPM use complete game minutes. Efficiency divides median eAPM by median APM.
- Age advancement times come from player-specific replay notifications. Other upgrade completion times use the last click plus the nominal research duration. Queues and bonuses can change actual timing.
- The first 15 farm orders include repeated locations. Military rankings use queue-command frequency for Feudal, Castle and Imperial Age.
- Walking time sums estimated villager-seconds. Experimental military and economic shares include classification coverage. Unclassified actions can materially affect the result.

### Replay identity

The CLI prints the replay slot and the color number separately. SQLite keeps the original slot in `matches.player_number` for command attribution and stores the derived value in `matches.color_number` (header color ID plus one). For example, slot 1 and color P6 can refer to the same player. Unknown colors remain empty.

## Project layout

| Path | Purpose |
| --- | --- |
| `main.py` | Command-line interface and reports |
| `parser/` | Decoding, analysis, game catalog and SQLite schema |
| `tests/` | Unit and replay regression tests |
| `docs/` | [Specification](docs/TECHNICAL_SPECIFICATION.md), [validation](docs/VALIDATION.md) and [tasks](docs/REWRITE_TASKS.md) |
| `replays/` | Local input recordings, ignored by Git |
| `data/` | Local SQLite databases, ignored by Git |

## Testing

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Tests use temporary databases. Checks for specific local recordings skip when those files are absent. The sample filenames refer to the original validation recordings. Use different names for unrelated games.

Replay decoding uses [aoe2rec-py](https://pypi.org/project/aoe2rec-py/). Catalog data comes from the [Siege Engineers AoE2 tech tree](https://github.com/SiegeEngineers/aoe2techtree).
