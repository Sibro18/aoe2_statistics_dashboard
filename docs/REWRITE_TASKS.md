# AoE2 DE replay parser — next tasks

Tasks 15–20 are complete. See the [technical specification](TECHNICAL_SPECIFICATION.md) and [validation results](VALIDATION.md). Task 14 remains open for calibration against annotated gameplay.

## P0 — Use replay evidence and simplify the statistics

- [x] **15 · Use replay events for age timings.** In `parser/research.py`, use the selected player's valid `SystemAge` events from `replay.events` for both age completion and epoch boundaries. Retain the research click separately. Remove duration-based age estimates.
  - **Pass when** replay 4 reaches Feudal at 560,508 ms, Castle at 1,200,693 ms and Imperial at 2,289,955 ms. Missing notifications give unknown completion even with a known research duration. Ignore other players and the stale Castle message in replay 3.
- [x] **16 · Simplify research storage.** Remove `cancelled_at_ms` and `repeat_of_seq` from the saved model, SQL, inserts and output. Keep any necessary duplicate or cancellation handling in memory. Store the last click per pending technology. Estimate ordinary completion from that click and the catalog duration. Flag overlapping research at a building.
  - **Pass when** a repeated age click gives one reported attempt, a cancelled attempt cannot produce a completion, and neither removed field appears in SQLite.
- [x] **17 · Rank military queue commands.** Replace production reconstruction in `parser/units.py` with the top three distinct military unit types for Feudal, Castle and Imperial. Use the age at order time. Exclude Dark Age, villagers, trade and fishing units. Do not simulate spawns, deaths or population at a given minute.
  - **Ranking rule** · Rank by frequency of queue commands. Each positive `DeQueue` contributes one occurrence regardless of batch size. Break ties by ascending unit ID. Discard temporary frequencies after ranking.
  - **Pass when** two single Archer orders outrank one batch of five Knights. A command at Castle advancement belongs to Castle. Ages with fewer than three types have no filler entries.
- [x] **18 · Persist and display ranked names only.** Replace `epoch_unit_counts` with `epoch_top_units`. Remove production methods, quantities and `production_status` from the schema, models, writer and CLI. Keep only match, age, rank, unit ID and name for each ranked entry.
  - **Pass when** there are at most three unique ranked entries per eligible age. The report shows ordered names without quantities. No unit totals or per-minute population snapshots are saved.

## P1 — Clean the release build and verify it

- [x] **19 · Strip APM diagnostics before release.** Keep the repeat filter. Limit `apm` to the match key, six min/max/median values, efficiency and creation timestamp. Remove `filter_version`, `repeat_candidates`, `explicit_selections`, `full_minutes` and experimental action totals from persistent APM results. Keep necessary intermediate calculations in memory. Hide diagnostic output by default.
  - **Pass when** a schema allowlist test passes and replay 4 still yields APM 26/93/60, eAPM 26/91/57 and 95% efficiency.
- [x] **20 · Rebuild and assess plausibility.** Update synthetic and integration tests, rebuild a fresh temporary database without migration, run the six recordings, and compare SQLite rows with the CLI and raw replay events. Repeat duplicate, rollback, reanalysis and foreign-key tests. Update the validation report.
  - **Pass when** the sample rankings below match, removed columns and tables are absent, all tests pass, and the CLI makes no claims about units created or alive.

### Replay 4 reference for task 20

Verified against Sibro’s raw queue commands, CLI output and SQLite rows.

| Age | Most frequently queued military types in rank order |
| --- | --- |
| Feudal | Scout Cavalry, Spearman |
| Castle | Hand Cannoneer, Battering Ram, Monk |
| Imperial | Spearman, Bombard Cannon |

## Follow-up

- [ ] **21 · Verify displayed player numbers.** Compare a new recording with a screenshot or in-game number from the same match. Check profile identity, replay slot and color independently before changing event attribution.

## Deferred

- [ ] **14 · Calibrate intensity** using independently reviewed gameplay. Keep labels disabled while classification coverage remains low. This work does not block the release cleanup.

## Previous implementation history

<details>
<summary>Completed tasks 01–13 under the earlier specification</summary>

## P0 — Make the input and storage reliable

- [x] **01 · Establish regression tests.** Add a test suite under `tests/` with small synthetic event builders, temporary SQLite files and a local integration case for `4.aoe2record` / `Sibro`. Keep the expected values from [specification §5](TECHNICAL_SPECIFICATION.md#5-acceptance-tests) independent of analyzer output.
  - **Pass when** the suite runs with `.venv/bin/python -m unittest discover -s tests` without opening the project's `data/replays.db` for writing. Report missing local replay fixtures as skipped.
- [x] **02 · Normalize replay events and identity.** Update `parser/models.py` and `parser/loader.py` to carry player identity, duration in milliseconds, event sequence and event source. Separate system notifications from player actions. Check chapter coverage, starting age, Elo and winner evidence.
  - **Pass when** the sample yields 2,631,447 ms and three target-player age notifications. Equal timestamps preserve replay order. Ambiguous player names and unsupported recordings produce clear diagnostics.
- [x] **03 · Define analyzer results.** In `parser/models.py` define typed results for APM, research attempts, age intervals, farm commands, movement and production. Keep missing values, estimated values and measured zeroes distinct. Replace the combined macro result with named outputs that persistence and reporting can share.
  - **Pass when** synthetic results represent zero farms, an unfinished upgrade, an unavailable walking estimate and an unclassified age without fabricated values.
- [x] **04 · Create the fresh SQLite schema.** In `parser/database.py` implement [specification §4](TECHNICAL_SPECIFICATION.md#4-sqlite-data-contract) from scratch. Create `farm_timings` with a unique `(match_id, farm_no)` key and a 1–15 range check. Add the composite epoch foreign key for `epoch_unit_counts`. Document how to reset the development database explicitly.
  - **Pass when** an empty database initializes twice safely, invalid farm numbers, duplicate farm numbers and orphan rows fail, and ordinary startup leaves an incompatible database untouched.

**P0 milestone** · Replay decoding and schema tests pass independently. No migration or existing database is needed.

## P1 — Deliver a working import with core metrics

- [x] **05 · Rewrite APM and eAPM.** Update `ApmAnalyzer` and filter constants. Count full minutes including idle ones, compare consecutive raw orders across minute boundaries and handle undefined efficiency. Run the filter only on the eAPM stream.
  - **Pass when** the sample yields 43 full minutes, APM min/max/median of 26/93/60, eAPM of 26/91/57 and 95% efficiency. Cover the 320 ms and two-tile boundaries.
- [x] **06 · Extract the farm analyzer.** Decode build commands once in `parser/binary_decoder.py` and share the decoded data with analyzers. Count the first 15 farm orders, including repeated locations. Replace the old JSON list and generic timing payload with `farm_timings` rows.
  - **Pass when** the sample keeps both orders 3 and 4 and records order 15 at 908,466 ms. A game with fewer than 15 commands has no placeholder rows.
- [x] **07 · Separate research attempts and age intervals.** Split these responsibilities out of `MacroAndEpochsAnalyzer`. Review the technology catalog in `parser/constants.py`. Track repeats, cancellations, unknown IDs and uncertain completion times. Build age intervals from the initial age and advancement evidence.
  - **Pass when** all 24 sample research commands remain auditable, the two Feudal clicks produce one reported attempt, and Feudal, Castle and Imperial start at 560,508, 1,200,693 and 2,289,955 ms. Test cancelled attempts and missing notifications.
- [x] **08 · Connect the core import.** Update `main.py` and `MatchDatabase` together. Save the match, lookup rows and analyzer outputs atomically. Support duplicate skips and explicit reanalysis within the current schema. Remove reads and writes of the old `timings` table. Display upgrade and farm timings separately. Mark pending metrics unavailable.
  - **Pass when** importing the same replay twice creates one match and 15 farm rows. Reanalysis preserves match identity. A failed write rolls back and the directory import continues with the next file.

**P1 milestone** · A single-file or directory import reports and stores the core metrics in a newly created database.

## P2 — Complete movement and military production

- [x] **09 · Verify unit evidence.** Inspect decoded actor selections, object IDs, unit types, queue quantities and cancellations in the local recordings. Add fixtures for missing selections and ambiguous orders. Document which events support direct measurement and which require estimates.
  - **Pass when** tests prevent an unidentified object from automatically becoming a military unit or villager, and prevent a queue order from being counted as a confirmed creation.
- [x] **10 · Implement villager walking estimates.** Update `VillagerMovementAnalyzer`, persistence and reporting. Track destinations per villager, cap each segment at interruption or match end and store coverage and speed fallback information.
  - **Pass when** four tiles at 0.8 tiles/second yield five villager-seconds, interruption at two seconds caps the estimate at two, and insufficient evidence returns null.
- [x] **11 · Implement military rankings.** Use the age intervals from task 07 and evidence from task 09. Save per-type counts by method in `epoch_unit_counts`. Show the top three military units for each reached age, including Dark Age. Label fallback order counts explicitly.
  - **Pass when** cancellations, starting units, conversions and upgrades cannot inflate confirmed production. A unit trained across an age boundary counts at creation. Equal counts sort by numeric unit ID.
- [x] **12 · Validate the complete rewrite.** Run the synthetic tests and import the sample into two independently created databases. Exercise a directory containing valid, duplicate and invalid inputs. Compare metrics using stable player and match identities.
  - **Pass when** both databases agree on metrics, `PRAGMA foreign_key_check` returns no rows, errors leave no partial matches and the console agrees with stored values.

**P2 milestone** · All required metrics pass the acceptance tests. The report identifies estimates, missing evidence and order-only rankings.

- [x] **13 · Classify actions.** Assign each raw command to military, economic or other using verified unit and technology evidence. Calculate per-age and whole-match rates, shares and classification coverage.
  - **Pass when** each action is counted once, ambiguous actions remain visible, and whole-game shares use summed counts.

</details>
