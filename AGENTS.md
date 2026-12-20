# Project Instructions

This replay parser is feature-complete and verified against existing recordings, manual reviews, and synthetic tests. Future work focuses on experimental features, fun side additions, and connecting the parser output to an analytical dashboard.

# Core Principles

- Protect the working parser: Do not refactor or alter core parsing logic (farms.py, research.py, units.py, metrics.py) unless explicitly asked or fixing a confirmed bug.
- Preserve data honesty: Maintain the strict distinction between observed replay events, heuristic estimates, and unknown outcomes. Never invent completion times, unit counts, or validation results.
- Respect existing docs and notes: Do not overwrite manual review files (docs/aoe2_correct_replay_data.md) or user notes. Retain the core data contracts defined in docs/TECHNICAL_SPECIFICATION.md, and check docs/UNRESOLVED_PROBLEMS.md before attempting to fix known edge cases.

# Workflow & Database

- Safe database rebuilds: Local SQLite databases are disposable and can be rebuilt directly from the replay recordings without migrations when testing new schema fields or dashboard queries.
- Verification: Run existing tests after making changes to ensure parser accuracy does not regress.
- Scope & Communication: Complete the requested task cleanly and stop. Ask for confirmation before making breaking changes to database schemas or parser output contracts used by the dashboard.