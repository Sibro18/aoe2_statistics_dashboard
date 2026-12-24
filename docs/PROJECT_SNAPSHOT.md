# Project snapshot for future chats

This is a handoff, recorded on 2026-12-23 at commit `62e1345`. It can become
outdated. Start each new task by reading [AGENTS.md](../AGENTS.md), checking
`git status --short --branch` and inspecting the relevant source and tests.
The user's current instructions take precedence over this snapshot.

## Purpose and current state

AoE2 Replay combines an Age of Empires II DE replay parser and a PySide6
analytics dashboard in one Python 3.11+ package. A completed recording can be
dropped into the desktop app and analyzed in a background process. The CLI
can also import files and collect recent ranked replays by World's Edge profile ID.
Dashboard controls for profile collection and automatic monitoring are pending.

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

The last full unified suite at this snapshot passed 140 tests with all six
private recording fixtures available. The six root `replays/*.aoe2record`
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
The decoder requires a completed replay with a final `PostGame` record.

## Next stages

1. **Profile collection in the desktop (implemented).** The desktop accepts
   external profile IDs, ranked mode and per-profile successful import limit,
   and reports progress and aggregate failures without blocking Qt. Cancellation
   takes effect between profile requests; an active request/import finishes.
   Collection uses the shared ingestion service and refreshes the managed view
   after imports when that database remains open. Follow-up verification should
   cover mocked retries, expired links, GUID mismatch, duplicates, all-participant
   imports and switching databases.
   Build on
   [sources/worlds_edge.py](../src/aoe2_replay/sources/worlds_edge.py) and the
   shared ingestion service. Accept profile IDs and expose mode, limit, progress,
   failures and cancellation without blocking Qt. The database's
   `players.id` is a local key, while `players.aoe_user_id` is the external ID.
   Verify rate limits, retries, expired links, GUID mismatch, duplicate handling,
   all-participant imports, refresh and database switching with mocked HTTP and
   temporary databases. Keep the existing CLI working.
2. **Automatic post-match imports.** Add folder monitoring and, if requested,
   profile polling. Coalesce changes, handle growing or incomplete files with
   bounded retries, rescan after restart and prevent duplicate or partial games.
   Bound network and archive sizes, constrain download hosts and prevent
   overlapping profile requests before enabling automatic collection.
3. **In-progress analysis feasibility.** Investigate whether a growing recording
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
