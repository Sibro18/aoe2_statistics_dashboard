# Project instructions

Use the existing recordings, manual reviews and synthetic tests to finish the replay parser. The user will not provide additional manually reviewed replays. Continue with the available evidence and document any remaining uncertainty in `docs/UNRESOLVED_PROBLEMS.md`.

Use the `replay_worker` agent for focused implementation or review tasks. Coordinate its work and integrate and verify its results. Keep at most one worker active.

Preserve the distinction between observed events, estimates and unknown outcomes. Do not invent completion times, unit counts or validation results. Retain the agreed scope in `docs/TECHNICAL_SPECIFICATION.md` and the current task priorities in `docs/REWRITE_TASKS.md`.

Run relevant tests after changes and assess the plausibility of results against existing reviews. Do not overwrite the user's notes or unrelated changes. Development databases can be rebuilt from the recordings without migration.

- Stop only in five cases:
  3. Project reached its peak.
  4. The context/tool limit is running out.
  5. An ambiguity has arisen that requires a human solution.