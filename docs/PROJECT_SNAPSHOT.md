# Project snapshot for future chats

This is a handoff updated after the profile collection and Games interface work.
It can become outdated. Start each new task by reading [AGENTS.md](../AGENTS.md), checking
`git status --short --branch` and inspecting the relevant source and tests.
The user's current instructions take precedence over this snapshot.

## Purpose and current state

AoE2 Replay combines an Age of Empires II DE replay parser and a PySide6
analytics dashboard in one Python 3.11+ package. A completed recording can be
dropped into the desktop app and analyzed in a background process. The CLI
can also import files and collect replays by World's Edge profile ID.
Dashboard profile collection is implemented. Automatic post-match monitoring is pending.

- Root package and tests are in [src/aoe2_replay](../src/aoe2_replay/) and
  [tests](../tests/). Installation and commands are in [README.md](../README.md).
- Schema 7 is shipped at [storage/schema.sql](../src/aoe2_replay/storage/schema.sql).
  File and API imports use [application/ingestion.py](../src/aoe2_replay/application/ingestion.py).
  [storage/writer.py](../src/aoe2_replay/storage/writer.py) commits each game
  atomically. [storage/reader.py](../src/aoe2_replay/storage/reader.py) is read-only.
- [desktop/import_queue.py](../src/aoe2_replay/desktop/import_queue.py) runs
  one import at a time in a separate process with a bounded queue. Cancelling
  pending work leaves the active import to finish. Dashboard query jobs use a
  separate pool.
- The desktop opens on **Games**, with filters grouped separately from the
  collapsible import and profile tools. The player list displays external ID
  and game count. Games shows filtered player-games, supports column sorting
  and opens a summary for the recorded roster from a selected row. Entering
  Games with All Players selected chooses the player with most games. Team average ratings cover the
  recorded human participants on exactly two identified sides and require
  known membership and ratings; unrecorded participants are not inferred. The summary compares
  participants across research, estimated farm placements,
  requested unit rankings and APM. Comparisons use rated player-games in an
  inclusive ±300 replay-derived starting Elo band; each tooltip gives its
  median, difference definition and observed sample count. Unrated records,
  missing metrics and missing Elo remain explicit. Replay-derived Elo has not
  been verified as pregame Elo against external ratings. See the
  [dashboard guide](dashboard/README.md). List and summary queries run in the
  background; old rows are cleared when filters or databases change.
- Desktop and CLI profile collection use the shared ingestion service. Normal
  mode uses World's Edge recent history; Persistent mode pages AoE2 Companion
  up to 50 pages to seek the requested number of new imports. Both retry another
  listed player's replay perspective on HTTP 404. Any match includes unranked
  games. Companion entries without an expected GUID use the replay GUID for
  deduplication but cannot independently verify the numeric match ID. See
  [import workflow](ingestion.md) for rate limits, cancellation and logging.
- The default managed library is `$XDG_DATA_HOME/aoe2-replay/replays.db`,
  normally `~/.local/share/aoe2-replay/replays.db`. Browsed or explicitly
  selected desktop databases are read-only. Switch to the managed library to
  import. Existing libraries are not automatically copied or merged.
- The root repository contains the two prior histories through merge commit
  `91e9c95`, with local branches `legacy/parser` and `legacy/dashboard`.
  The original checkouts are archived under `old_project/` and ignored by the
  root repository. Preserve their local changes and data. Check status before
  working in either checkout.
- The fresh parser database is `old_project/aoe2_replay_parser/data/replays.db`,
  with a matching copy at
  `old_project/aoe2_replay_dashboard/data_sources/replays_new.db`.
  Do not delete, overwrite or use either for tests. The former
  `replays/to_analyze/` collection was moved to Trash at the user's request.

## Evidence and limits

The latest full unified suite passed 177 tests with no
skips. The standalone parser suite passed 95 tests with 11 skips, and the
standalone dashboard suite passed 38 tests. These are historical results; rerun
the checks for new changes. The six root `replays/*.aoe2record`
symlinks point into the ignored `old_project/aoe2_replay_parser` fixture folder;
they are local validation inputs, not production dependencies. A clean checkout
can skip fixture-dependent checks. A separately installed wheel was compared with the standalone parser on
those six games. CLI reports and stored rows matched apart from creation times.
An offscreen drag-and-drop check and mocked API download also passed. These are
historical results. Run the relevant tests again for new changes.

Farm timings estimate placements from build commands. Unit rankings reflect
requested queue amounts, not confirmed production. Research finishes can be
estimates. Schema 7 does not preserve all provenance and incomplete-coverage
flags. Keep unknown values unknown and see [parser limitations](parser/UNRESOLVED_PROBLEMS.md).
The decoder requires a completed replay with a final `PostGame` record. English,
Russian and observed Simplified Chinese age notifications are recognized;
Traditional Chinese, Japanese and Brazilian Portuguese notices remain unverified.
In a 50-game temporary-library comparison, stored winners agreed with Companion
for all 100 perspectives, but 10 Elo values differed. The sampled replay
leaderboard contained the values the app stored; neither source establishes
which is the intended pre-match rating. Do not treat this sample as full metric
validation.

## Next stages

1. **Automatic post-match imports.** Add folder monitoring and, if requested,
   profile polling. Coalesce changes, handle growing or incomplete files with
   bounded retries, rescan after restart and prevent duplicate or partial games.
   Bound network and archive sizes, constrain download hosts and prevent
   overlapping profile requests before enabling automatic collection.
2. **In-progress analysis feasibility.** Investigate whether a growing recording
   exposes usable events and which metrics can be supported. Keep provisional
   results separate from committed historical metrics. Do not promise live
   in-game data based on the completed-replay parser.

The [architecture](architecture.md) and [import design](ingestion.md) contain
the fuller acceptance checks and current collection policy. Implement one
focused stage at a time and update this snapshot when behavior changes.

## Working and verification

Follow the lead and coder delegation rules in [AGENTS.md](../AGENTS.md). Use
the configured `replay_coder` for implementation when available. Run

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests
```

Use temporary SQLite files and mocked HTTP. For shared changes cover the real
schema, writer and read-only reader, atomic failure, duplicates and UI refresh.
Report skipped fixtures and untested behavior. Preserve manual review notes
in [docs/parser](parser/), local data and unrelated changes.
