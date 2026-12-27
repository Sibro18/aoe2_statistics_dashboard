# Parser and validation

See the [public parser API](API.md) for a Python walkthrough, event payloads
and limitations when building a separate visualization. The
[example](../../examples/replay_events.py) reads a completed file directly.

The [file CLI](../../src/aoe2_replay/cli/main.py) accepts a recording or a
directory. Directory imports examine immediate `.aoe2record` files. Use
`--all-players` for general collection. The legacy `--player` filter checks
the name recorded in the replay and limits the printed reports. Both modes
save all human players in each accepted game.

## Interpreting a result

- A game is identified by the replay GUID, with a file hash fallback. Commands
  belong to the replay slot. The displayed player color can differ from it.
  The newest known name for a profile appears across its history.
- The [loader](../../src/aoe2_replay/parser/loader.py) rejects restored,
  multi-chapter and incomplete recordings and games shorter than 13 minutes.
  See the [metric specification](TECHNICAL_SPECIFICATION.md) for calculation rules.
- APM and eAPM cover full minutes only. Farm timings estimate placements from
  commands. Unit rankings measure requested queue amounts. A stored research
  finish can be estimated. Schema 8 omits timing source, attempt status and the
  incomplete farm flag. See [decoded evidence](REPLAY_EVIDENCE.md) and
  [known limitations](UNRESOLVED_PROBLEMS.md).
- Reimporting a match can add missing participants. Use `--reanalyze` deliberately
  to replace existing metrics. A failure during the write rolls back the game.

## Reproducing the baseline

The [recording regressions](../../tests/test_recordings.py) look for six reviewed
files named `1.aoe2record` through `6.aoe2record` directly under `replays/`.
These private files are excluded from Git. Fixture checks can skip in a fresh
checkout. Never substitute unrelated recordings under those names.

From the repository root, use a separate test database for calibration.

```bash
trial=$(mktemp -d)
.venv/bin/aoe2-replay replays --all-players --db "$trial/trial.db"
.venv/bin/python -m aoe2_replay.cli.calibrate --db "$trial/trial.db" --replays replays
```

Compare with the [validation baseline](VALIDATION.md) and
[manual reviews](aoe2_correct_replay_data.md). The calibration sample measures
agreement on those recordings. Accuracy on other builds or modes can differ.
