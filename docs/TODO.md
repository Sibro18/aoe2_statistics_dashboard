# AoE2 Replay implementation checklist

For the team lead and reviewer configured in [.codex/config.toml](../.codex/config.toml).
Start with [AGENTS.md](../AGENTS.md) and the [project snapshot](PROJECT_SNAPSHOT.md). The
[current architecture](architecture.md) describes the running application.

## Scope

Keep one repository, one Python distribution and the existing CLI commands.
Organize the application as a modular monolith. The current dashboard owns
Games, match summaries, APM, Farms, Research, filters and import controls.
Game visualization is a separate project. This repository provides a documented
way to consume completed replay data. Keep rendering and playback in that project.

| Target package under `src/aoe2_replay/` | Owns |
| --- | --- |
| `parser` | Decode a recording, expose events and compute per-player metrics |
| `integrations` | World’s Edge and AoE2 Companion clients, HTTP and provider data mapping |
| `storage` | Versioned schema, ingestion writer and read-only queries |
| `analytics` | Pure calculations across player-games |
| `application` | Ingestion, profile collection and dashboard queries shared across entry points |
| `ui` | Qt shell, workers, reusable widgets and the dashboard feature |
| `cli` | Arguments, output and exit codes |

## Work in order

Each checkbox is a reviewable change. Paths below are relative to the package
unless stated otherwise. The lead should inspect callers and implementations, name
the exact files and tests for one `replay_coder` at a time, then review the diff
and verify the acceptance checks before marking a task complete.

### 1. Establish the baseline

- [x] **Protect existing behavior.** The baseline ran 177 tests with 11 skips
  for missing recordings. The two new regression tests brought the count to
  179 with the same skips. They cover rollback, retry and duplicate imports
  through a pre-opened reader, plus CLI and desktop agreement on partial
  failure and refresh after commit. All three commands accepted `--help`.
  A wheel installed without Qt initialized and queried a temporary library.

### 2. Share profile collection between desktop and CLI

- [x] **Separate provider clients.** [World’s Edge](../src/aoe2_replay/integrations/worlds_edge/)
  and [AoE2 Companion](../src/aoe2_replay/integrations/aoe2_companion/) use
  shared HTTP helpers and return typed match data with distinct external IDs
  and optional expected replay GUIDs. Both work independently of SQLite and
  Qt. Mocked tests cover empty and malformed responses, pagination limits,
  retries, bounded extraction and URL redaction.
- [x] **Share profile collection.** The [desktop worker](../src/aoe2_replay/ui/workers/profile_collection.py)
  and [fetch CLI](../src/aoe2_replay/cli/fetch.py) call
  [collect_profiles](../src/aoe2_replay/application/collection/__init__.py).
  The service owns filters, import targets, perspective fallback and counters.
  The Companion client handles page traversal. Both modes use shared ingestion.
  Each `ProfileResult.history.successful` records whether the history check
  completed independently of download errors or the number of new imports.
  See the [collection rules](ingestion.md#profile-collection).

### 3. Show when a profile was last checked

**Last checked** means the most recent successful profile-history check, even
when zero new games were imported. Keep `players.last_seen_at` as the latest
game played. Never infer a previous check from game, import or creation dates.

- [x] **Add persistence.** [Schema 8](../src/aoe2_replay/storage/schema.sql)
  stores one UTC check time per external ID in `profile_checks`. The writer
  keeps the latest successful time. `Database.last_checked_at(profile_id)`
  works even before a game exists. The player list joins checks without
  changing game counts or sort order. A missing row means unknown.
- [x] **Provide an explicit, transactional 7 → 8 upgrade.** The
  [upgrade command](../README.md#upgrade-an-existing-library) makes a private
  SQLite backup and upgrades the selected library once. Checks covered
  rollback, repeat runs, incompatible databases and data preservation with
  both rollback journals and WAL. Schema 7 remains readable with unknown
  check times.
- [x] **Record each completed check.** The [collection service](../src/aoe2_replay/application/collection/)
  applies these rules to both CLI and desktop. It accepts a clock for tests,
  writes only the requested external profile ID and reports timestamp write
  failures without losing prior game commits.

  | Scenario | Expected check time |
  | --- | --- |
  | Valid history with new, duplicate, filtered or zero games | Advance |
  | Persistent collection reaches its target or exhausts valid history | Advance |
  | Valid history completes but a recording download or import fails | Advance and report the recording failure separately |
  | History request fails, response is malformed, collection is cancelled, or pagination stops early on a safety limit or repeated page | Preserve previous value |
  | Local file import, reanalysis or appearance as another player’s opponent | Preserve previous value |
  | Profile A completes and profile B fails | Advance A only |

- [x] **Display the timestamp.** The [dashboard](dashboard/README.md) shows
  **Last checked** for the selected player and each collection result, including
  profiles with no games. It displays local time with a zone or **Unknown**
  and hides the field for All Players. Offscreen checks covered zero imports,
  restart, selection and filter preservation, overlapping refreshes and a
  library switch during collection.

### 4. Separate the parser and define the visualization handoff

- [x] **Expose a headless parser API.** The [parser package](../src/aoe2_replay/parser/)
  exposes loading, chronological iteration, analysis and model types.
  Ingestion, storage, the desktop worker and CLI tools use public imports.
  Checks covered one decode per import, GUID mismatch, invalid participants,
  duplicates, reanalysis and comparison with the previous parser on synthetic
  decoder output. The metric implementations and evidence flags are unchanged.
- [x] **Document the external interface.** The [API guide](parser/API.md)
  and [tested example](../examples/replay_events.py) cover player slots,
  match identity, timestamps, ordering, payloads and limits without Qt,
  SQLite or HTTP. Visualization needs the original recording. File retention
  and a cross-language exchange format remain separate decisions.

### 5. Finish the dashboard boundaries

- [x] **Extract query workflows.** The [query service](../src/aoe2_replay/application/queries/)
  reads through storage and calls [dashboard analytics](../src/aoe2_replay/analytics/dashboard.py).
  The UI formats the returned data. All 136 results matched the previous
  worker on a temporary library covering both sort directions, population
  and player filters, missing values, repeated research and Elo boundaries.
  The service also ran without Qt.
- [x] **Split the window.** The [Qt shell](../src/aoe2_replay/ui/shell/main.py)
  opens the [dashboard](../src/aoe2_replay/ui/features/dashboard/), which owns
  the import and profile controls. [Workers](../src/aoe2_replay/ui/workers/)
  keep network calls and decoding off the Qt thread. Offscreen checks covered
  all five views, drag and drop, cancellation, duplicate imports, switching
  libraries during a check and closing the window with pending work.
- [x] **Enforce boundaries and finish the handoff.** The [architecture tests](../tests/architecture/)
  check headless modules, provider isolation, UI access through application
  services and separation of the reader and writer. The wheel contains the
  new UI and all three entry points. The [snapshot](PROJECT_SNAPSHOT.md),
  [architecture](architecture.md), [dashboard guide](dashboard/README.md)
  and [import guide](ingestion.md) describe the completed migration.

## Verification for each change

Use the root virtual environment, mocked HTTP and temporary SQLite libraries.
Run focused tests first, then the combined suite from the repository root.

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests
```

Exercise the real writer and read-only reader together for storage changes.
Run migration comparisons from AGENTS.md when the archived checkouts are
available. Report failures, fixture skips and unverified behavior separately.
Review changed and untracked files with `git status --short` and `git diff --check`.
