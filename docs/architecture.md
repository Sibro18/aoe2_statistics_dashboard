# Unified AoE2 replay application

One Python 3.11+ distribution provides the PySide6 desktop app and headless
commands. The decoder and SQLite writer work without a Qt installation.
Schema 7 remains the common contract. The original source histories are
available locally as `legacy/parser` and `legacy/dashboard`.

## Where to make changes

| Package under [src/aoe2_replay](../src/aoe2_replay/) | Responsibility |
| --- | --- |
| [replay](../src/aoe2_replay/replay/) | Decode, partition events by player slot and calculate metrics. The decoder requires a completed game. |
| [application](../src/aoe2_replay/application/) | Share the import sequence, GUID and participant checks, validation and results across sources. |
| [storage](../src/aoe2_replay/storage/) | Package the [schema](../src/aoe2_replay/storage/schema.sql), write through [MatchDatabase](../src/aoe2_replay/storage/writer.py) and query through the [read-only Database](../src/aoe2_replay/storage/reader.py). |
| [sources](../src/aoe2_replay/sources/) | Resolve World’s Edge profiles, filter history, download recordings and pass them to ingestion. |
| [analytics](../src/aoe2_replay/analytics/) | Compute chronological cohorts, batches, summaries and chart data. |
| [desktop](../src/aoe2_replay/desktop/) | Manage windows, views, user actions, signals and background workers. |
| [cli](../src/aoe2_replay/cli/) | Format reports, import paths and run calibration and evidence tools. |

## Storage and concurrency

Each accepted recording yields one match and one perspective per human.
Validate every perspective before starting the write. The writer checks for
existing participants under `BEGIN IMMEDIATE`. A failure rolls back the game.
Schema version and analysis version are independent. Changing a metric does
not automatically require a schema migration.

Each process opens its own SQLite connections. The query pool in
[desktop/jobs.py](../src/aoe2_replay/desktop/jobs.py) discards stale results
by channel and generation. The [import queue](../src/aoe2_replay/desktop/import_queue.py)
runs one recording at a time in a separate worker process. It passes paths,
identifiers and compact results across process boundaries and keeps full
event streams in the decoder.
See the [import workflow](ingestion.md) for user-facing behavior.

## Roadmap and acceptance checks

The package, shared ingestion and desktop import are the first three stages.
Profile collection is available through the CLI. Its desktop controls and
automatic post-match monitoring are future work.

| Stage | Acceptance check |
| --- | --- |
| 1. Unified package | Build a wheel, install without Qt, load the packaged SQL and compare all stored metrics with the standalone parser. |
| 2. Shared ingestion | Exercise the file and profile paths against the same schema. Verify one decode, atomic validation, GUID mismatch, duplicate handling, reanalysis and a read-only refresh. |
| 3. Desktop import | Drop a completed file into an empty library, open the match, repeat the drop and keep counts stable. Test mixed batches, cancellation, stale reads and switching databases. |
| 4. Profile collection in the UI | Use mocked history to check filters, retries, expired links, progress and cancellation. |
| 5. Automatic post-match imports | Test growing files and overlapping profile histories. Require zero partial matches and one final commit per game. |

For larger collections measure queue depth, peak memory, parse and commit time,
and filter latency. If parsing dominates, add a bounded pool returning compact
participant and metric records to one writer. If reads dominate, page the match
table and fetch details on demand. Retain the full cohort for statistics.
