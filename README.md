# AoE2 DE replay parser

Compare human players in Age of Empires II Definitive Edition replays. The CLI decodes each game once and saves a shared match and separate player metrics in SQLite.

## Quick start

Tested on Linux x86_64 with Python 3.11 and SQLite 3.40.1. Run these commands from the project root.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py replays --player "Sibro"
```

Place your own `.aoe2record` files in `replays/` and replace Sibro with your in-game name. With no arguments, the CLI scans that folder for Sibro. A directory import reads its immediate files only.

Use `--player` to require a specific player and print their report alongside the roster. Use `--all-players` to accept any roster and print every human player's report. Both modes save all human participants. Use `--reanalyze` to recompute an existing game for everyone.

```bash
.venv/bin/python main.py replays --all-players
.venv/bin/python main.py replays/4.aoe2record --player "Sibro" --reanalyze
.venv/bin/python main.py replays --player "Sibro" --db data/trial.db
```

The default database is `data/replays.db`. Schema 7 skips existing participants, adds missing ones and commits each game in one transaction. Duplicate games print a skip message. If an older schema is incompatible, choose a fresh database path and import the original recordings again.

## Reading the report

- APM and eAPM use complete game minutes. SQLite generates efficiency from median eAPM divided by median APM. A zero or missing denominator gives NULL.
- Age advancement times come from player-specific replay notifications. Other upgrade estimates account for work at the same building and selected unit-training delays. Automatic Frankish farm and Bohemian mining upgrades use observed age transitions.
- Farm timings are placement estimates based on nearby repeated build commands. They are not confirmed placements. The CLI flags incomplete coverage if a build command cannot be decoded, and continues processing later commands. Military rankings use requested queue amounts for Dark, Feudal, Castle and Imperial Age. They do not claim units were created.
- The CLI shows research status and source during analysis. SQLite stores only click, start and finish times, so it cannot distinguish cancelled, unfinished and unknown attempts or directly label estimated finishes.

### Replay identity

The only stored player name is `players.current_name`. The most recent game timestamp for a profile determines its name. Older games display the same current name. The `--player` filter checks names recorded in the input file before import. Use `--all-players` to include replays recorded under different names.

The CLI prints the replay slot and the color number separately. SQLite keeps the original slot in `match_players.player_number` for command attribution and stores the derived value in `match_players.color_number` (header color ID plus one). For example, slot 1 and color P6 can refer to the same player. Unknown colors remain empty.

### Compare the participants in SQLite

Join shared games to participants by `match_id` and metrics to participants by `match_player_id`. This query includes players who queued no military units.

```sql
SELECT m.file_name, p.current_name, c.civ_name, mp.elo_start, mp.winner,
       a.apm_median, a.eapm_median, u.epoch_name, u.rank, u.unit_name
FROM matches AS m
JOIN match_players AS mp ON mp.match_id = m.id
JOIN players AS p ON p.id = mp.player_id
JOIN civs AS c ON c.id = mp.civ_id
JOIN apm AS a ON a.match_player_id = mp.id
LEFT JOIN epoch_top_units AS u ON u.match_player_id = mp.id
ORDER BY m.id, mp.player_number,
         CASE u.epoch_name WHEN 'dark' THEN 0 WHEN 'feudal' THEN 1 WHEN 'castle' THEN 2 ELSE 3 END,
         u.rank;
```

## Inspect chat and check reviewed games

Run these commands from the project root. The chat tool lists the messages exposed by `aoe2rec_py.RecSummary.get_chat()`. The six reviewed files contain age announcements and player messages. The perspective-specific creation and research log was absent.

```bash
.venv/bin/python -m tools.inspect_chat replays/1.aoe2record
.venv/bin/python main.py replays --all-players --reanalyze
.venv/bin/python -m tools.calibrate --verbose --replays replays
```

The comparison tool reads the SQLite database and `docs/aoe2_correct_replay_data.md`. Use `--notes` for another review in the same format, `--player` for a different profile or append recording filenames to select a subset. Without `--replays`, it compares only stored farm orders. The optional scan checks for timing matches beyond order 15. It leaves the database and notes unchanged.

To export every value returned by `aoe2rec-py` for a recording and inspect its fields, see [replay evidence and accuracy](docs/REPLAY_EVIDENCE.md). The export can include player names and chat.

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
