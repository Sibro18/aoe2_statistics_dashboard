# AoE2 replay application

Start unified work from this repository root. Read [the project snapshot](docs/PROJECT_SNAPSHOT.md),
[the documentation index](docs/README.md) and [architecture and roadmap](docs/architecture.md). Implement features in
`src/aoe2_replay/` with tests in `tests/`. Use the root virtual environment.

## Team workflow

- The main thread is the team lead and reviewer. The project selects the
  lead model and reasoning effort in [.codex/config.toml](.codex/config.toml).
  Inspect both sides of any shared contract, define the smallest useful change,
  list owned paths and acceptance tests, and review the resulting diff.
- For feature implementation and fixes, delegate to **one** `replay_coder`
  (GPT-6 Luna, high) at a time. Give it the scope, constraints and test commands.
  The coder implements, tests and reports back without further delegation.
  For design, investigation and review, the lead can work directly.
- The lead verifies the result, checks both sides of integration changes and
  reports tests, skips and remaining risks. Never claim a model or test ran
  without evidence. If a custom role is unavailable, state the limitation.
- Check `git status --short`. The standalone checkouts are archived under
  `old_project/`; if present, also check
  `git -C old_project/aoe2_replay_parser status --short` and
  `git -C old_project/aoe2_replay_dashboard status --short`. Preserve existing changes.
  Leave those checkouts alone for unified work. For a standalone task read the
  corresponding checkout's AGENTS.md and follow its local role and rules.
  Keep shared orchestration outside the widgets.

## Boundaries for implementation

- Keep one headless workflow for file, folder, API and CLI imports. Decode once,
  check any expected GUID, analyze and validate every human perspective before
  saving a game atomically. Preserve duplicate handling and explicit reanalysis.
  Keep network calls and decoding off the Qt thread. Notify readers after commit.
- [Schema 8](src/aoe2_replay/storage/schema.sql) is the current write contract.
  Keep Schema 7 readable. Upgrade only through the explicit, backed-up
  `aoe2-replay --upgrade-db` command. Record successful profile checks by
  external ID, including empty results. Keep game dates independent.
  The ingestion writer alone may initialize or write an app-managed library.
  Dashboard queries and externally browsed databases stay read-only. Never use
  a user's library for tests or silently rebuild an incompatible database.
- Keep SQL, pure analytics and Qt presentation separate. Preserve chronological
  chart batches, selected table order, actual sample counts and nullable outcomes.
  Population counts player-games. Keep unrated observations out of Elo brackets.
- Preserve tested metric behavior. Farm orders estimate placement, queue amounts
  measure requests, and research finishes can be estimates. Never infer missing
  evidence from a timestamp. Preserve manual review notes unchanged.
- Keep recordings, chat exports, databases, logs and local environments out of
  version control. Update the relevant docs alongside contract or behavior changes.

## Verification

Install the desktop extra as described in [the quick start](README.md).
Run the combined suite from this directory for shared changes.

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests
```

For comparison during migration, run both standalone suites when present.

```bash
(cd old_project/aoe2_replay_parser && .venv/bin/python -m unittest discover -s tests)
(cd old_project/aoe2_replay_dashboard && QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests)
```

Use temporary SQLite files and mocked HTTP. For integration work, exercise the
real schema through the writer and read-only reader. Check duplicate import,
rollback on invalid participants, and refresh after commit. Report fixture
skips separately from passes. Check each repository's diff and new root files.
