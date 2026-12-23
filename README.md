# AoE2 Replay

Analyze Age of Empires II Definitive Edition recordings in a PySide6 dashboard
or from the command line. The package includes the parser, SQLite schema,
World’s Edge collector and charts for farm timings, APM and research.

## Install

Use Python 3.11 or newer. From the repository root on Linux, run

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[desktop]'
.venv/bin/aoe2-replay-desktop
```

For CLI-only use, install with `.venv/bin/python -m pip install -e .`.
The original repositories and their virtual environments are unnecessary.

## Use the desktop

Drop completed `.aoe2record` files on the window or choose **Import files**.
The app analyzes each human participant in the background. The dashboard
refreshes after the game is saved. Dropping the same game again keeps the
existing metrics.

Select an import result and choose **Open match** to see its map, duration,
players, outcomes, median APM and first farm estimates. **Cancel pending**
leaves the active recording to finish. The queue holds up to 128 files,
including the active one.

The managed library starts empty on a new installation. On Linux it lives
at `$XDG_DATA_HOME/aoe2-replay/replays.db`, normally
`~/.local/share/aoe2-replay/replays.db`. Use **Browse** to inspect an existing
schema 7 database read-only. Switch back to the managed library to import.
Existing databases are never automatically copied, rebuilt or merged.
Both command-line importers use this same library unless you specify `--db`.
Desktop imports log filenames and outcomes in `imports.log` beside the library.

## Import and inspect recordings

```bash
.venv/bin/aoe2-replay replays/ --all-players --db data/trial.db
.venv/bin/aoe2-replay-desktop --db data/trial.db
```

Pass a file or a directory containing `.aoe2record` files. Repeated imports
skip existing participants. Use `--player NAME` to require a player in the
recording, and `--reanalyze` to deliberately replace existing metrics.
The CLI writes to its `--db` target. The desktop opens a `--db` target read-only.

## Collect recent ranked games

```bash
.venv/bin/aoe2-replay-fetch --ids 271202 --mode 1v1 --limit 5 --db data/trial.db
```

Replace the example with a World’s Edge profile ID. This command uses the
network. It imports all human perspectives for each accepted replay. The
limit counts successful imports per profile. Use `--help` for file input,
other modes and request pacing.

## Tests and documentation

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests
```

Tests use temporary databases and mocked HTTP. Some regression checks skip
when the six private recordings are unavailable. See the [documentation index](docs/README.md)
for [metric limitations](docs/parser/UNRESOLVED_PROBLEMS.md), the
[dashboard guide](docs/dashboard/README.md) and [architecture](docs/architecture.md).
