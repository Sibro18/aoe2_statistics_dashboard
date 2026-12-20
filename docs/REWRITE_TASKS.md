# AoE2 DE replay parser — current tasks

The first calibration pass is complete. Finish with the available recordings, manual reviews and synthetic tests. The user will not provide additional manually reviewed replays. See [replay evidence and accuracy](REPLAY_EVIDENCE.md) for decoded data and potential improvements. See [unresolved problems](UNRESOLVED_PROBLEMS.md) for the current blockers. See the [technical specification](TECHNICAL_SPECIFICATION.md) for calculation rules and [validation report](VALIDATION.md) for the current baseline.

## P0 — Evidence and comparisons

- [x] **26 · Collect the first reviewed sample.** Replays 1–4 informed the first changes. Check replay 5 separately and use replay 6 for metadata and eAPM only. Preserve the manual notes.
- [ ] **27 · Fill evidence gaps.** Game 2 Bodkin Arrow is confirmed complete with finish time unknown. Game 3 Elite Boyar finished about 64:24. Capture click, actual queue start, finish, interruptions and building identity separately. Use existing recordings and synthetic examples for two blacksmiths, a busy Town Center and interrupted upgrades. Document unresolved evidence gaps.
- [x] **28 · Build repeatable comparisons.** Run `python -m tools.calibrate --replays replays` after import. Compare finish errors by source, flag inconsistent observations and separate farm order numbers from time-only matches. Inspect recorded messages with `python -m tools.inspect_chat replays`.

## P1 — Improve the remaining estimates

- [ ] **29 · Extend building queues.** Single-building research serialization, independent buildings, group selections and selected training delays now have tests. Investigate Loom, Wheelbarrow, Hand Cart and the Bombard Cannon orders before Capped Ram in game 4. Check which queue requests actually succeed.
- [ ] **30 · Resolve interruptions.** Game 1 Blast Furnace now ends unfinished. Explicit cancellation, manual deletion and ambiguous group orders have tests. Confirm the meaning of the unqueue position field, especially game 3 Pikeman. Look for independent evidence of enemy destruction before inferring it.
- [ ] **31 · Extend verified civilization rules.** Frankish farm grants and Bohemian mining grants are implemented. Verify additional civilizations and build-specific durations against independent recordings.
- [ ] **32 · Audit eAPM.** Full-minute counts were independently recomputed for both players in each file, and the repeat filter was reviewed against its documented rules. Review labeled repeat pairs with missing selections, changed targets and shifted commands before changing the filter. Keep AoE Insights as a separate reference.
- [ ] **33 · Verify farms and rankings.** Preserve the first 15 raw farm orders. The supplied location and repeated-click heuristic has been integrated and tested against the reviewed timings. It is an estimate and can exclude legitimate shift orders. Identical catalog names with different IDs now share one rank. Investigate base unit IDs after upgrades, especially Spearman versus Halberdier. Keep ranked queue names without counts.
- [ ] **34 · Verify multiplayer metadata.** Sibro’s six records agree with the notes. Check available opponent metadata and synthetic team cases. Record any results that cannot be independently verified.

## P2 — Validate and release

- [ ] **35 · Evaluate on unseen matches.** Freeze the rules before the final test. Report results per player, technology and timing source using the available recordings and synthetic cases. Report sample sizes and mark independent accuracy as unverified where evidence is insufficient.
- [ ] **36 · Run release checks.** Rebuild a fresh database from recordings, run unit and integration tests and compare CLI output with SQLite. Check duplicate import, reanalysis, rollback, participant isolation, foreign keys and integrity. Publish limitations and validation results.

### Proposed targets for review

These are provisional goals for task 35. The current six recordings are part of development and regression testing. Independent accuracy remains unverified where these recordings do not provide evidence.

| Metric | Proposed check |
| --- | --- |
| Identity, starting Elo and outcome | Exact agreement wherever independently verified |
| Age advancements | Within 1 game second of the reviewed notification |
| Other completed upgrades | At least 95% of predicted completions correct and at least 90% of real completions found |
| Matched upgrade finish times | Median absolute error at most 3 seconds and 90th percentile at most 10 seconds |
| Farm orders | Correct ordinal and within 2 seconds of the reviewed order |
| Military rankings | At least 90% agreement on ordered lists across reviewed player-ages |
| APM and eAPM | Exact agreement with independently counted minutes under the documented rules |

## Completed through schema 7

- [x] **01–20 · Establish the parser and tests.** Retain full-minute APM and eAPM, observed age advances, last-click research, farm estimates and military queue rankings including Dark Age. Tasks 10, 13 and 14 for walking and intensity are retired.
- [x] **21 · Check displayed player numbers.** The six manual reviews confirm Sibro’s color P5 or P6. Attribute commands by replay slot.
- [x] **22 · Normalize storage.** Store shared games in `matches` and participants in `match_players`. Key every metric by `match_player_id`. Rebuild without migration.
- [x] **23 · Simplify metrics.** Remove `match_epochs`, villager movement, intensity classification and per-age action totals. Derive temporary age boundaries from research events.
- [x] **24 · Separate research evidence.** Analyze building, status and timing source in memory. Schema 6 persists click, start and finish only.
- [x] **25 · Import all human participants.** Decode once per game and write all participants atomically. Verify six local duels, a synthetic four-player game, duplicate handling, rollback and reanalysis.
- [x] **37 · Refine schema 5.** Generate APM efficiency in SQLite. Use `players.current_name` as the sole name and update it by game time. Remove analysis warnings. Enforce one completed upgrade per participant and technology except the shared Spies/Treason ID. Keep the current Python catalogs and inline technology and unit names.

- [x] **38 · Simplify research storage.** Remove event sequence, building ID, building type, status and timing source from SQLite. Preserve the analyzer and CLI distinctions in memory.
- [x] **39 · Count requested military queue amounts.** Rank the summed positive amounts from queue commands across all four ages. Store ranked unit names and IDs without counts.
- [x] **40 · Apply the supplied farm heuristic.** Group close-in-time orders at nearby locations and filter repeated attempts. Store the first contributing command for up to 15 candidates. See the limitations and comparison in the validation report.


## After release

Consider a separate analytics application for comparing timings across similar games and external benchmarks. Evaluate simulation for idle Town Center and economy metrics separately. Neither project blocks the parser release.
