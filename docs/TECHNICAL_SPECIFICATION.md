# AoE2 DE replay parser — personal performance metrics

**Status** · Specification v1.3 | **Target** · Python 3.11, aoe2rec-py 0.1.25, SQLite

See the [prioritized rewrite tasks](REWRITE_TASKS.md) for milestones and completion criteria. The [validation report](VALIDATION.md) covers tasks 15–20 and records remaining limitations.

## 1. Purpose and scope

Import an Age of Empires II Definitive Edition replay for a selected player. Store one player perspective per match so the player can compare execution, build orders and military queue preferences across games. Support a single `.aoe2record` file or a directory through the existing `main.py` workflow.

| Player question | Required output | Evidence |
| --- | --- | --- |
| How fast and consistent was I? | APM and eAPM minimum, maximum and median, plus efficiency | Recorded orders and a repeat filter |
| When did I upgrade? | Click and completion times for age, economic and military technologies | Clicks, age notifications and explicitly marked estimates |
| When did I add farms? | Time of each of the first 15 farm build commands | Recorded commands, including repeated locations |
| How long did my villagers walk? | Aggregate villager-seconds, coverage and method | Estimate from orders unless movement traces are available |
| Which military units did I queue most often? | Up to three ranked names per Feudal, Castle and Imperial Age | Queue commands at issue time |
| How military-focused was I? | Military and economic APM, shares and intensity by age | Experimental, deferred until classification is reliable |

**Confirmed choices.** EPM means effective actions per minute (eAPM). Rankings include military units only. The `farm_timings` table records when each of the first 15 farm build commands was issued. Development databases are disposable and require no migration. The remaining calculation rules below are proposed defaults for reproducible comparisons.

## 2. Input, identity and time

- Resolve the trimmed, case-insensitive player name to exactly one replay player. Fail that file on a missing or ambiguous match. Use the replay slot (`player_number`) for event attribution and the stable AoE profile ID for database identity when available.
- Prefer the platform match UUID, falling back to the file hash if missing. Preserve uniqueness on `(match_uuid, player_id)`. A renamed file must not create another record. An identical display name alone cannot establish that two different profiles are the same person.
- Use elapsed **game time** in integer milliseconds. Read action `world_time`, timestamp age notifications from the replay sync clock, and preserve replay order for ties. Keep `duration_sec = floor(duration_ms / 1000)` for compatibility. Display elapsed time as `MM:SS` by truncating only for display.
- Analyze the interval `[0, duration_ms)`. Allow an observed completion exactly at match end, with no new zero-length age. Keep other players' commands, chat, sync records and system notifications out of action counts.
- Validate the recording before analysis. Require a single chapter starting at zero, a positive sync duration and a postgame record. Skip partial, restored and multi-chapter recordings. Never combine a partial action stream with a full-match denominator.
- A measured zero means no occurrences in a known interval. Use SQL `NULL` for unknown or undefined quantities and show “unavailable” in reports. Keep observed values distinguishable from estimates.

## 3. Calculation rules

### 3.1 APM, eAPM and efficiency

Count one raw action per player-issued replay action, including orders with unknown subtypes. Selecting several units or queueing five units in one command still counts once. This measures recorded orders and cannot capture unrecorded mouse or keyboard activity.

1. Form `N = floor(duration_ms / 60000)` consecutive full minutes starting at zero. Minute `i` covers `[60000 × i, 60000 × (i + 1))`. Include idle minutes as zeroes and omit the final partial minute from these statistics only.
2. Count raw actions in each minute for APM. For eAPM, count the same stream after filtering repeated orders as specified below.
3. For each series, compute minimum, maximum and median. For even sample sizes average the two middle counts. If `N = 0`, return six null statistics.
4. Calculate **efficiency = median(eAPM) / median(APM)** using unrounded medians. Return null if the denominator is zero or missing. Store a fraction in [0, 1] and display it as a percentage.

**Repeat filter v1.** Compare each raw action to the immediately preceding raw action, even if the previous one was filtered or fell in the previous minute. Ignore system events for this comparison. Suppress the later action from eAPM only when all conditions hold.

- Both commands have the same type from `Move`, `Interact`, `Patrol`, `Guard`, and the elapsed time is less than 320 ms.
- The same nonempty set of acting unit IDs is explicitly decoded for both orders. Missing selection data does not establish a match.
- Both target the same valid object ID, or neither has a valid target ID and their complete destination coordinates are less than 2 tiles apart by Euclidean distance. Different valid targets always count separately.

Keep undecodable repeats. Keep repeat-filter diagnostics in development tools only. Filtering affects eAPM only. Farm, queue and research analyzers consume the original events.

### 3.2 Upgrade timings and age boundaries

Process every target-player `Research` command with its event sequence, technology ID, building ID when available and click time. Include age advances, economy, blacksmith, unit-line, siege, naval, monastery, unique and other upgrades. Maintain a versioned technology catalog. Preserve unknown IDs as `Tech #<id>` with category `other` and no assumed duration.

- Handle repeats in memory. Report one attempt per pending upgrade and retain its last click, even when the player switches buildings. All raw clicks still count toward APM. A fresh click after cancellation starts a new attempt.
- Use unambiguous cancellation evidence in memory to prevent false completions. Omit cancellation timestamps and repeat links from storage.
- For age advances use only valid target-player `SystemAge` events in `replay.events`. Use their timestamps for both completion and age boundaries. A notification without a click is valid. Without a notification, leave completion unknown. Never estimate an age transition.
- For non-age upgrades, estimate completion as the last click time plus the catalog research duration in game milliseconds. Label it estimated. Flag same-building overlaps because a queued technology may start later. Civilization bonuses and patch changes can affect duration. Leave completion null for missing durations, cancellations, ambiguous same-building unqueues inside the estimated interval or a finish later than match end.
- For each reached age, use `[reached_at_ms, next_reached_at_ms)`, ending the final interval at match end. Start at the replay's initial age at time zero. An order at the transition belongs to the new age. An age click alone does not move the boundary. If a transition cannot be placed reliably, withhold affected age statistics and retain match-wide metrics.

### 3.3 First 15 farms

Write farm commands to `farm_timings` only. Keep age boundaries in `match_epochs` and upgrade attempts in `researches`.

Decode `Build` with `parser/binary_decoder.py`. For building ID 50, record the first 15 commands in time and sequence order, numbered 1 through 15. Count once per command regardless of builder count, subsequent cancellation or reuse of coordinates. Ignore automatic reseed settings. Store only commands issued. If there are nine, return nine rows and no time for farm 15. Flag undecodable build payloads and stop assigning ordinals at the first missing building type.

### 3.4 Villager walking time

The current loader provides order destinations. A villager may be redirected before arrival, detour around obstacles or walk automatically while gathering. Report **estimated walking time** in accumulated villager-seconds. Two villagers walking for ten seconds each contribute twenty villager-seconds.

Proposed estimator `orders_v1`:

1. Track each known villager object separately. Prefer explicit unit identity. If only builder evidence is available, mark that inference and start tracking from its first qualifying build command. Do not classify all unidentified units as villagers.
2. For each villager's consecutive decoded `Move`, `Interact` or `Build` destinations, compute straight-line distance in tiles. The first point establishes a reference. Ignore missing coordinates and break the chain on known invalidation, death or ownership change.
3. For an order at time `t`, estimate seconds as `min(distance / speed, (next_interrupt_ms - t) / 1000)`. Use match end if there is no later interrupt. Use the known speed at issue time or the project's baseline of 0.8 tiles per game second, recording fallback use. Reset the reference after an interruption with unknown position.
4. Sum across villagers. Report distinct tracked villagers and usable segment count. With no usable segments return null time. Keep estimates separate from future measured movement traces. Do not interpret walking as idle time or lost resources.

### 3.5 Most frequently queued military units

Show up to three distinct military unit names in rank order for Feudal, Castle and Imperial only. Use the selected player's queue commands and the age at issue time. Include military land and naval units, siege, monks and unique military units. Exclude economic units. Flag unknown IDs.

The ranking gives each positive `DeQueue` command one occurrence regardless of batch size or selected buildings. Break ties by ascending numeric unit ID. Discard frequencies after ranking. Later cancellations do not erase the original order. Keep a shorter list when fewer types were queued. Report an unavailable age boundary separately from an age with no qualifying orders.

Do not infer creations, surviving units, population at a given minute or villager counts from queue commands. The walking estimator's tracked builder IDs describe evidence coverage only.

### 3.6 Experimental intensity

Defer the intensive/calm label until command classification has been tested. The old units-per-minute heuristic has been removed. The proposed metric measures the share of recorded actions devoted to military tasks. A high share can occur in a low-APM game.

Classify each raw action once. Infer builder IDs from Build commands and military IDs from exact-length Patrol, Stance and Formation payloads. Treat IDs with conflicting evidence as unknown. Use these sets for directed commands only when every selected actor has the same known role. This inference is experimental. Military examples include military training, military upgrades and orders to known combat units. Economic examples include villager training, gathering, farm placement and economic research. Classify mixed selections, unknown actors, ambiguous movement, age advances and unassigned commands as other.

For an age of `D` game minutes, let `M`, `E`, `U` be military, economic and other action counts. Include partial minutes using the exact age interval.

| Measure | Formula |
| --- | --- |
| Military APM and economic APM | `M / D` and `E / D` |
| Military share and economic share | `M / (M + E)` and `E / (M + E)` |
| Classification coverage | `(M + E) / (M + E + U)` |
| Feudal intensive | Military share ≥ 60%, equivalently economic share ≤ 40% |
| Castle intensive | Military share ≥ 70%, equivalently economic share ≤ 30% |

Use unrounded shares and inclusive thresholds. Undefined ratios are null. Return null for the label when no actions are classified, classification is disabled or no threshold is defined. Dark and Imperial have no proposed thresholds. Report coverage and sample size alongside the label. Validate a minimum coverage and sample size before enabling labels by default.

For the whole game, sum counts over the match and recompute the shares and rates using total duration. Do not average age percentages. Leave a game-wide binary label undefined pending calibration.

## 4. SQLite data contract

Reuse the table definitions for `players`, `maps` and `civs`. The new schema keeps `matches.id`, `match_uuid`, `played_at`, `duration_sec`, `player_id`, `map_id`, `civ_id`, `elo_start`, `winner`, `created_at`, `file_name`, `match_type` and `is_rated`. Preserve existing foreign keys and uniqueness. Add `duration_ms`, `analysis_version`, `game_build`, `player_number` and `color_number`. Derive the color number from valid header color IDs 0–7 by adding one. Keep it separate from the replay slot. Use the unique match UUID and player number pair to recognize a replay slot when profile identity is missing. Use `epoch_top_units` for rankings. The fresh schema omits the compatibility-only `units_per_min_json` field.

Check rating and result provenance before populating new matches. In the installed library, `rate_snapshot` is filled from a postgame leaderboard and `winner` is inferred from resignation. Verify whether a rating represents starting Elo. Keep the required columns and allow unknown values when evidence is insufficient. Never convert a missing result to a loss.

### Metric tables

All child tables reference `matches.id` through `match_id` with cascading deletes, directly or through the epoch key. Retain creation timestamps except on the ranked name rows. Use SQLite INTEGER for counts, IDs, elapsed milliseconds and booleans, REAL for fractional values and TEXT for names, versions and enumerations. Enforce nonnegative counts, valid time order and boolean values of 0 or 1 when present.

| Table | Unique key | Fields and constraints |
| --- | --- | --- |
| `apm` | `match_id` | `apm_min`, `apm_max`, `apm_median`, `eapm_min`, `eapm_max`, `eapm_median`, `apm_efficiency`, `created_at`. Medians are REAL. Keep diagnostics and experimental totals outside this table. |
| `researches` | `match_id, event_seq` | `tech_id`, `tech_name`, `category`, `building_id`, `clicked_at_ms`, `finished_at_ms`, `outcome`. Completion-only events may have a null click. |
| `farm_timings` | `match_id, farm_no` | One row per farm command. `farm_no` between 1 and 15, `event_seq`, `issued_at_ms`. Derive age timings from epoch boundaries to avoid duplicate values. |
| `villager_movement` | `match_id` | `method`, `tracked_villagers`, `segment_count`, `used_base_speed`, `estimated_walk_sec`, `measured_walk_sec`. Leave unsupported methods null. |
| `match_epochs` | `match_id, epoch_name` | `epoch_name` (dark, feudal, castle, imperial), `start_ms`, `end_ms`, `start_source` (initial, observed), nullable `military_actions`, `eco_actions`, `other_actions`, `is_intensive`. |
| `epoch_top_units` | `match_id, epoch_name, rank` | Composite foreign key to `match_epochs`. Limit ages to Feudal, Castle and Imperial. Rank 1–3, `unit_id`, `unit_name`. Unique unit ID per match and age. No quantities. |

Record per-match diagnostics in `analysis_warnings(match_id, message)`.

Use an index on `researches(match_id, tech_id, clicked_at_ms)` for technology comparisons. Compute shares and rates from counts and durations. Read ranked names in ascending rank order.

### Development database lifecycle

**No database migration is required.** Treat `data/replays.db` as disposable during development. The source recordings are the input for every rebuild. There is no requirement to copy old rows, retain generated IDs across rebuilds, archive tables or support earlier schemas.

1. For a schema change, close database connections, explicitly remove the development database and initialize an empty database from `parser/schema.sql` through `parser/database.py`. Reimport the desired recordings. Repeat as needed. Leave `.aoe2record` files and backups untouched.
2. On ordinary startup, create the database if absent and reuse it if compatible. If the schema is incompatible, report that a development rebuild is needed. Never trigger a reset on a normal import or a parsing error.
3. Enable foreign keys for every connection. Save one player perspective and all derived rows in a single transaction. Roll back the entire import on failure. Skip duplicates by default.
4. Within the current schema, explicit reanalysis replaces one match's derived rows atomically. Preserve that match's ID and creation time. If replacement fails, keep the previous analysis intact.
5. Report each file as imported, skipped or failed, with reasons and metric warnings. Continue with the next file after a failure. Display the measurement method next to estimated values and distinguish unavailable intensity from calm.

## 5. Acceptance tests

### Local replay regression

Use `4.aoe2record` for player `Sibro` with the pinned parser and a temporary database. The values below come from inspecting the event stream and applying the rules independently.

| Check | Expected value |
| --- | --- |
| Duration and full-minute sample | 2,631,447 ms and 43 full minutes |
| Raw actions in full minutes | 2,612 excluding three system age notifications |
| APM min / max / median | 26 / 93 / 60 |
| eAPM min / max / median | 26 / 91 / 57 with explicit selection IDs required |
| Efficiency | 57 / 60 = 95% |
| First Feudal click and repeat | 430,521 ms and 430,716 ms, one reported attempt with the latter timestamp |
| Feudal / Castle / Imperial reached | 560,508 / 1,200,693 / 2,289,955 ms |
| Farm commands 1 / 3 / 4 / 15 | 665,535 / 666,757 / 699,257 / 908,466 ms. Commands 3 and 4 share coordinates and both count. |
| Technology coverage | Process all 24 clicks, including IDs 197, 215, 429 and 96. Group repeats before persistence. |

### Synthetic and persistence tests

- **Minute boundaries.** In 125 seconds with raw counts `[0, 10]` and effective counts `[0, 8]`, ignore the last five seconds. Medians are 5 and 4, efficiency is 80%. A 59-second game has no complete sample. Three idle minutes have zero medians and null efficiency.
- **Repeats.** Identical moves at 59,900 and 60,100 ms count twice for APM and once for eAPM. A 320 ms gap, exactly two tiles, a different selection or missing actor IDs each retain the second order.
- **Research.** Cancel an upgrade and click it again. Ensure the cancelled attempt has no completion and the later click starts a fresh attempt. Verify that an unknown technology, another player's advancement and a click just before match end cannot fabricate an age boundary.
- **Walking.** A known villager ordered four tiles away at baseline speed contributes five estimated seconds when uninterrupted, or two if redirected after two seconds. A single known location gives no estimate.
- **Queue rankings.** Two separate Archer orders outrank one batch of five Knights under the queue-frequency rule. An order issued before Castle belongs to Feudal. Exclude Dark Age. Return up to three names with deterministic ties and no quantities.
- **Intensity.** For 60 military, 40 economic and 100 other actions, coverage is 50% and military share is 60%. Under the experimental thresholds this qualifies in Feudal only. A 70/30 split qualifies in Castle. Zero classified actions yield no label.
- **Farm storage.** For the sample replay, expect exactly 15 rows in `farm_timings`, numbered 1–15. Reject duplicate ordinals within a match and ordinals outside that range. A nine-command replay stores nine rows.
- **Clean rebuild.** Initialize two independent empty databases and import the same replay into each. Compare by match UUID and player identity, ignoring generated IDs and creation timestamps. Expect the same metrics and no rows returned by `PRAGMA foreign_key_check`.
- **Persistence.** Import twice, reanalyze once, then simulate a failed replacement. Expect one match, no duplicate children, the previous successful analysis intact and no foreign key violations.

## 6. Implementation order

Follow the [rewrite checklist](REWRITE_TASKS.md) in priority order. First prove that a fresh database and the replay event stream are correct. Then deliver the core metrics, validate movement estimates and queue rankings, and evaluate intensity separately.
