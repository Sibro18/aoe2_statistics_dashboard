# Project snapshot for future chats

This handoff covers the modular monolith, public parser API, dashboard,
shared profile collection and Schema 8.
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
- The [public parser API](parser/API.md) lives in
  [`aoe2_replay.parser`](../src/aoe2_replay/parser/). Use `load_replay` once
  per recording, `iter_events` to merge the human perspectives and `analyze`
  for per-player metrics. The separate visualization project can use the
  [example](../examples/replay_events.py) without Qt, HTTP or SQLite. Retain
  the original recording for visualization. Downloaded files are temporary.
- Schema 8 is shipped at [storage/schema.sql](../src/aoe2_replay/storage/schema.sql).
  Existing Schema 7 libraries remain readable. To enable writes, use the
  [explicit upgrade command](../README.md#upgrade-an-existing-library), which
  saves a SQLite backup beside the library before updating the schema.
  File and API imports use [application/ingestion.py](../src/aoe2_replay/application/ingestion.py).
  [storage/writer.py](../src/aoe2_replay/storage/writer.py) commits each game
  atomically. [storage/reader.py](../src/aoe2_replay/storage/reader.py) is read-only.
- The [Qt shell](../src/aoe2_replay/ui/shell/main.py) starts the
  [dashboard](../src/aoe2_replay/ui/features/dashboard/). Reinstall the
  editable desktop extra after updating an older checkout to refresh the
  launcher. The command remains `aoe2-replay-desktop`.
- [Dashboard queries](../src/aoe2_replay/application/queries/) work without
  Qt. The [reader](../src/aoe2_replay/storage/reader.py) applies filters and
  table order. [Analytics](../src/aoe2_replay/analytics/) computes statistics
  for chronological batches and Elo brackets. [Shared UI helpers](../src/aoe2_replay/ui/shared/)
  format values for display. The [query worker](../src/aoe2_replay/ui/workers/jobs.py)
  discards results from superseded requests.
- The [file import queue](../src/aoe2_replay/ui/workers/import_queue.py) runs
  one import at a time in a separate process with a bounded queue. Cancelling
  pending work leaves the active import to finish. Dashboard query jobs use a
  separate pool.
- The desktop opens on **Games**, with filters grouped separately from the
  collapsible import and profile tools. The player list displays external ID
  and game count. **Last checked** shows the selected player's latest successful
  history check in local time. It is hidden for All Players. Games shows
  filtered player-games, supports column sorting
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
- The desktop and CLI use the same headless
  [profile collection service](../src/aoe2_replay/application/collection/).
  It reports the outcome of each profile history check separately from replay
  imports. Completed checks update `profile_checks.last_checked_at` in UTC
  by requested external ID, even when no new games were imported. A check
  can exist before a player has any games. Missing check times stay unknown.
  `players.last_seen_at` still tracks the latest game played. The service
  passes downloaded recordings to shared ingestion.
  The [integrations package](../src/aoe2_replay/integrations/) owns provider
  response parsing, HTTP and archive handling. Both providers return typed
  match metadata. Normal mode uses World's Edge recent history.
  Persistent mode pages AoE2 Companion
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
  The original checkouts were archived under `old_project/` and are ignored by
  the root repository. If present, preserve their local changes and data.
  Check status before working in either checkout.
- The archived parser database was at `old_project/aoe2_replay_parser/data/replays.db`,
  with a matching copy recorded at
  `old_project/aoe2_replay_dashboard/data_sources/replays_new.db`.
  Do not delete, overwrite or use either for tests. The former
  `replays/to_analyze/` collection was moved to Trash at the user's request.

## Evidence and limits

The Phase 5 unified suite ran 218 tests with no failures. Missing recordings
accounted for 11 skips, including six subtests. The archived checkouts were
absent in this workspace, so the standalone suites were unavailable.

The installed wheel ran 136 dashboard requests against a temporary library
without Qt. With Qt installed, all 136 worker results matched the previous
dashboard. The comparison covered individual and population filters, team
games, both table orders, missing metrics and ratings, repeated research
and unknown outcomes. Offscreen checks exercised the five views, process
startup and shutdown, and a synthetic drop through the import queue using
mocked decoder output. Real recording imports still need the local fixtures.

Phase 4 verification used a wheel installed without Qt. The example and
guide snippet ran with SQLite, HTTP and application imports blocked. With
the native decoder mocked, the previous and current parser returned the
same perspectives, evidence flags, metrics and stored rows apart from
creation times for a ranked duel, a team game and a game without a GUID.
These checks do not replace decoding the six real recordings.

Schema 8 verification used temporary libraries. A populated Schema 7
library retained every row in both rollback journal and WAL modes. Tests
covered backup readability, failure after creating the new table, retry and
repeated upgrades. The installed wheel ran both collection modes without Qt
using mocked HTTP and decoding. Tests covered fallback recording perspectives,
duplicate handling and a failed timestamp write after a successful import.
Offscreen desktop checks covered a zero-import refresh, restart, overlapping
refreshes, local time zones and switching libraries during a check.

Before the migration, the full unified suite passed 177 tests with no
skips when the local recordings were available. The standalone parser suite
passed 95 tests with 11 skips, and the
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
estimates. Schema 8 does not preserve all provenance and incomplete-coverage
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

The [implementation checklist](TODO.md) covers the five migration phases.
Keep the [architecture tests](../tests/architecture/) up to date as the
modules evolve. Game visualization remains a separate project.
The following investigations are deferred beyond the migration.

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
