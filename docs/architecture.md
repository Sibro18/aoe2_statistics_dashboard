# Unified AoE2 replay application

The application is a modular monolith. One Python 3.11+ distribution provides
the PySide6 dashboard and headless commands. Decoding, storage, collection
and dashboard queries work without a Qt installation.
Schema 8 is the write contract. Readers also support Schema 7. The original
source histories are available locally as `legacy/parser` and `legacy/dashboard`.

## Where to make changes

| Package under [src/aoe2_replay](../src/aoe2_replay/) | Responsibility |
| --- | --- |
| [parser](../src/aoe2_replay/parser/) | Decode a completed recording, partition events by human slot, merge the timeline and calculate per-player metrics. |
| [application/ingestion.py](../src/aoe2_replay/application/ingestion.py) | Decode once, check GUID and participants, validate each perspective and commit one game. |
| [application/library.py](../src/aoe2_replay/application/library.py) | Initialize or validate the managed library and return a compact file import result for the desktop queue. |
| [application/collection](../src/aoe2_replay/application/collection/) | Run profile batches, filter history, select replay perspectives, check duplicates, call ingestion and report outcomes. |
| [application/queries](../src/aoe2_replay/application/queries/) | Load player, filter, game and research data from a read-only library and coordinate dashboard calculations. |
| [storage](../src/aoe2_replay/storage/) | Package the [schema](../src/aoe2_replay/storage/schema.sql), write through [MatchDatabase](../src/aoe2_replay/storage/writer.py) and query through the [read-only Database](../src/aoe2_replay/storage/reader.py). |
| [integrations](../src/aoe2_replay/integrations/) | Read World’s Edge and AoE2 Companion responses, map matches to [RemoteMatch](../src/aoe2_replay/integrations/models.py) and handle bounded HTTP and archive reads. |
| [analytics](../src/aoe2_replay/analytics/) | Compute chronological cohorts, batches, summaries and chart data. |
| [ui/shell](../src/aoe2_replay/ui/shell/) | Start Qt, choose the library and launch the dashboard. |
| [ui/features/dashboard](../src/aoe2_replay/ui/features/dashboard/) | Own navigation, filters, import controls, Games, the game summary, Farms, APM and Research. |
| [ui/workers](../src/aoe2_replay/ui/workers/) | Schedule queries, file imports and profile checks and deliver results to Qt. |
| [ui/shared](../src/aoe2_replay/ui/shared/) | Format values and build reusable tables, charts and popouts. |
| [cli](../src/aoe2_replay/cli/) | Parse command arguments and format results for file imports, [profile collection](../src/aoe2_replay/cli/fetch.py), calibration and evidence tools. |

## Parser boundary

The [public API](parser/API.md) is available from `aoe2_replay.parser`.
Ingestion calls `load_replay` once, checks the expected match identity and
any requested player, then calls `analyze` per perspective. Validation and
persistence stay in the application and storage layers. Reading events
directly has no database, network or Qt dependency.

The separate visualization project can call `iter_events` on those same
perspectives. The iterator merges the per-player streams by game time and
operation index. It keeps the player associated with each event, including
events with the same timestamp. The [example](../examples/replay_events.py)
shows the handoff. The recording supplies the event stream. A library match
row only identifies a game and its stored metrics.

Production callers import model types and operations from the package root.
The [inspection helpers](../src/aoe2_replay/parser/tools.py) serve calibration,
chat and full evidence export. Native decoding, catalog data and individual
metric implementations stay inside the parser.

## Storage and concurrency

Each accepted recording yields one match and one perspective per human.
Validate every perspective before starting the write. The writer checks for
existing participants under `BEGIN IMMEDIATE`. A failure rolls back the game.
Schema version and analysis version are independent. Changing a metric does
not automatically require a schema migration.

New libraries start at Schema 8. The [explicit upgrade](../README.md#upgrade-an-existing-library)
locks the Schema 7 library against concurrent writers, takes a SQLite backup
and adds the table and version change in one transaction. Browsing opens a
read-only connection and never upgrades the file.

`profile_checks(aoe_user_id, last_checked_at)` holds one UTC timestamp per
external profile ID. A profile can have zero imported games, so a check has
no dependency on a local player row. The reader can look up an external ID
directly. Its player list left joins the check time to the existing game
counts. Missing checks and Schema 7 both yield `None`.

Each process opens its own SQLite connections. The query pool in
[ui/workers/jobs.py](../src/aoe2_replay/ui/workers/jobs.py) discards stale results
by channel and generation. The [import queue](../src/aoe2_replay/ui/workers/import_queue.py)
runs one recording at a time in a separate worker process. It passes paths,
identifiers and compact results across process boundaries and keeps full
event streams in the decoder.

The [desktop profile worker](../src/aoe2_replay/ui/workers/profile_collection.py)
runs the shared collection service on a background thread. The CLI calls the
same service synchronously. Each reports progress by requested profile. The
desktop refreshes its read-only view after successful game and check commits.
See the [import workflow](ingestion.md) for user-facing behavior.

### Profile collection results

`collect_profiles` returns a `CollectionResult` with aggregate counts and one
`ProfileResult` per distinct external ID, in input order. The service uses
`profile.history.successful` to decide whether to save the check time.
The writer keeps the newest time if two checks finish out of order.
Replay and timestamp write errors contribute to the error count independently
of the history outcome. A check write has its own transaction so that a
failure cannot undo a game or an earlier profile's check.

`profile.check_saved` indicates that the writer committed the check.
`profile.last_checked_at` is the latest known UTC time, including the
previous saved value when a new check fails or is cancelled. The fetch CLI
prints UTC. The dashboard converts it to local time and includes the zone.

| History status | Meaning |
| --- | --- |
| `completed` | Normal mode processed the requested history. |
| `target_met`, `history_exhausted` | Persistent mode reached the import target or the end of valid history. |
| `failed`, `malformed` | The provider request failed or the response was invalid. |
| `page_bound`, `no_progress_page` | Collection stopped at a safety limit or a repeated page. |
| `cancelled`, `unattempted` | An active check was interrupted or the batch stopped before this profile. |

## Dashboard boundaries

The [desktop launcher](../src/aoe2_replay/ui/shell/main.py) starts the
dashboard, the only UI feature in this repository. UI code requests reads,
imports and profile checks through application services. Only the collection
service needs to know which provider supplies a match history.

The [query service](../src/aoe2_replay/application/queries/service.py)
opens a reader for each request. The reader applies the
filters and returns player-games in the requested table order. Analytics
groups each metric chronologically and counts its available observations.
Unknown outcomes stay out of win rates and missing Elo stays out of Elo
brackets. The UI formats time, result labels and table cells while preserving
the raw sort keys. See the [dashboard guide](dashboard/README.md) for examples.

To inspect a library from Python without starting Qt, call
`run_query(path, operation, payload)`. For example, this loads all the
stored perspectives for the player with local ID 1, oldest first.

```python
from dataclasses import asdict
from aoe2_replay.application.queries import Filters, run_query

filters = Filters(player_id=1, descending=False)
matches = run_query("replays.db", "matches", {"filters": asdict(filters)})
```

The path must already exist. `player_id` is the local key in `players.id`.
Use `None` for the population or `run_query(path, "players", {})` to look
up local keys and external profile IDs.

The [architecture tests](../tests/architecture/) check dependency direction.
The [implementation checklist](TODO.md) records the migration and its
acceptance checks.

## Deferred monitoring and scaling

Automatic post-match imports remain future work. Before enabling monitoring,
test growing files and overlapping profile histories. Require zero partial
matches and one final commit per game. See the [deferred work](PROJECT_SNAPSHOT.md#next-stages)
for the distinction between completed imports and in-progress analysis.

For larger collections measure queue depth, peak memory, parse and commit time,
and filter latency. If parsing dominates, add a bounded pool returning compact
participant and metric records to one writer. If reads dominate, page the match
table and fetch details on demand. Retain the full cohort for statistics.
