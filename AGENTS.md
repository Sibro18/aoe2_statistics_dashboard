# Project Instructions

The core metric calculations of this AoE2 DE replay parser are verified and locked against regression tests. Active development now focuses on **ingestion pipelines, sanity validation, incremental imports, and cloud/batch tooling** (`tools/`) to feed the analytical dashboard (`replays.db`).

## Core Principles

- **Protect core metric logic & DB contract:** Do not refactor `farms.py`, `research.py`, `units.py`, `metrics.py`, or alter existing columns in `parser/schema.sql` unless fixing a confirmed bug, as the external analytics dashboard depends on SQLite Schema 7.
- **Enforce data sanity before DB writes:** Reject physically impossible or corrupted replay analyses (e.g., Dark Age starts reaching Feudal Age at `0:00` or inverted timestamps) via `AnomalousReplayError`, logging rejected filenames and reasons without polluting SQLite.
- **Preserve data honesty:** Maintain the strict distinction between observed replay events, heuristic estimates, and unknown outcomes. Never invent completion times, unit counts, or validation results.
- **Respect existing docs and notes:** Do not overwrite manual review files (`docs/aoe2_correct_replay_data.md`) or user notes.

## Active Development Scope

- **CLI & Ingestion (`main.py`, `parser/loader.py`):** Implement plausibility/sanity validation, error logging (`bad_replays.log`), and fast incremental imports (`--since-last` / timestamp filtering) for local and shared folders.
- **Batch & Cloud Tooling (`tools/`):** Build standalone scripts for fetching external replays, compressing valid batches into `.tar.zst`, syncing with cloud storage (`rclone`), and reanalyzing archived batches.

## Workflow & Verification

- **Worker Delegation:** Use `replay_worker` (if configured in `.codex/`) for focused implementation and unit testing tasks, keeping at most one worker active.
- **Safe database rebuilds:** Local test databases are disposable and can be rebuilt from recordings without migrations.
- **Verification:** Always run the existing test suite (`unittest`) plus new unit tests for validation/CLI changes before finishing. Complete the requested task cleanly and stop.
