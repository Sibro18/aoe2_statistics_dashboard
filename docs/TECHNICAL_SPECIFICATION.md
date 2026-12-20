# AoE2 DE replay parser — personal performance metrics

**Status** · Specification v1.11 · SQLite schema 7 | **Target** · Python 3.11, aoe2rec-py 0.1.25, SQLite

See the [prioritized rewrite tasks](REWRITE_TASKS.md) for milestones and completion criteria. The [validation report](VALIDATION.md) records the current evidence and limitations. The calibration covers five detailed reviews on DE build 188329. Independent accuracy remains unverified.

## 1. Purpose and scope

Decode each Age of Empires II Definitive Edition recording once. Store a single game with one participant row per human player. Compare opponents, civilizations, upgrades and military queue preferences without duplicating the game. Support a single `.aoe2record` file or a directory through the existing `main.py` workflow.

| Player question | Required output | Evidence |
| --- | --- | --- |
| How fast and consistent was I? | APM and eAPM minimum, maximum and median, plus efficiency | Recorded orders and a repeat filter |
| When did I upgrade? | Click, estimated start and finish for each upgrade | Clicks, age notifications and explicitly marked estimates |
| When did I add farms? | Estimated times for up to 15 farm placements | Build commands grouped by location and timing |
| Who played in this match? | Latest known name, profile, team, color, civilization, Elo and outcome when available | Replay header and postgame data |
| Which military units did I queue most often? | Up to three ranked names per Dark, Feudal, Castle and Imperial Age | Queue commands at issue time |

**Confirmed choices.** EPM means effective actions per minute (eAPM). Rankings include military units only. The `farm_timings` table records the first command time for each of the first 15 retained farm candidates. The candidates are estimates, not confirmed foundations. Development databases are disposable and require no migration. Villager walking distance, walking time, intensity labels and military/economic action totals are outside the release scope. Do not persist age intervals separately.

## 2. Input, identity and time

- With `--player NAME`, require exactly one case-insensitive, trimmed match in the replay header. Print the roster and that player's metrics. With `--all-players`, skip the name filter and print every human player's report. Both modes save all human participants for each accepted replay.
- Partition commands and age notices by replay slot. Never use color or display name to attribute commands. Preserve the stable profile ID where known. Without a profile ID, keep the identity local to its game and slot.
- Prefer the platform match UUID and fall back to a file hash. Renaming a file never creates another game. Store names exclusively in `players.current_name`. Compare the incoming UTC game timestamp with `players.last_seen_at` for the same profile. Only a strictly newer game updates both fields. Keep the existing name on ties. Resolve the names of all participants through `players`, including for older games.
- In ranked duels, read starting Elo by matching the zero-based leaderboard index to the one-based player slot. Leave missing, conflicting or unsupported data null. Infer the winner of a duel only from a single known resignation. Do not infer team results from individual resignations.
- Use elapsed **game time** in integer milliseconds. Read action `world_time`, timestamp age notifications from the replay sync clock, and preserve replay order for ties. Keep `duration_sec = floor(duration_ms / 1000)` for compatibility. Display elapsed time as `MM:SS` by truncating only for display.
- Analyze the interval `[0, duration_ms)`. Allow an observed completion exactly at match end, with no new zero-length age. Keep other players' commands, chat, sync records and system notifications out of action counts.
- Validate the recording before analysis. Require a single chapter starting at zero, a positive sync duration and a postgame record. Skip partial, restored and multi-chapter recordings. Never combine a partial action stream with a full-match denominator.
- A measured zero means no occurrences in a known interval. Use SQL `NULL` for unknown or undefined quantities and show “unavailable” in reports. In CLI output distinguish observed values from estimates. SQLite research rows no longer record their source or status.

## 3. Calculation rules

### 3.1 APM, eAPM and efficiency

Count one raw action per player-issued replay action, including orders with unknown subtypes. Selecting several units or queueing five units in one command still counts once. This measures recorded orders and cannot capture unrecorded mouse or keyboard activity.

1. Form `N = floor(duration_ms / 60000)` consecutive full minutes starting at zero. Minute `i` covers `[60000 × i, 60000 × (i + 1))`. Include idle minutes as zeroes and omit the final partial minute from these statistics only.
2. Count raw actions in each minute for APM. For eAPM, count the same stream after filtering repeated orders as specified below.
3. For each series, compute minimum, maximum and median. For even sample sizes average the two middle counts. If `N = 0`, return six null statistics.
4. Calculate **efficiency = median(eAPM) / median(APM)** using unrounded medians. Return null if the denominator is zero or missing. SQLite generates the stored fraction in [0, 1] directly from both medians. Omit the generated column from writes. Display the result as a percentage.

**Repeat filter v1.** Compare each raw action to the immediately preceding raw action, even if the previous one was filtered or fell in the previous minute. Ignore system events for this comparison. Suppress the later action from eAPM only when all conditions hold.

- Both commands have the same type from `Move`, `Interact`, `Patrol`, `Guard`, and the elapsed time is less than 320 ms.
- The same nonempty set of acting unit IDs is explicitly decoded for both orders. Missing selection data does not establish a match.
- Both target the same valid object ID, or neither has a valid target ID and their complete destination coordinates are less than 2 tiles apart by Euclidean distance. Different valid targets always count separately.

Keep undecodable repeats. Keep repeat-filter diagnostics in development tools only. Filtering affects eAPM only. Farm, queue and research analyzers consume the original events.

### 3.2 Upgrade timings and age boundaries

Process each participant's `Research` command with its event sequence, technology ID, building ID when available and click time. Include age advances, economy, blacksmith, unit-line, siege, naval, monastery, unique and other upgrades. Maintain a versioned technology catalog. Preserve unknown IDs as `Tech #<id>` with category `other` and no assumed duration.

- Handle repeats in memory. Report one attempt per pending upgrade and retain its last click, even when the player switches buildings. All raw clicks still count toward APM. A fresh click after cancellation starts a new attempt.
- Permit one completed row per participant and technology under standard rules. The catalog shares ID 408 between Spies and [Treason](https://liquipedia.net/ageofempires/Treason), which can repeat in Regicide. Exempt that ID from the unique index. Treat a subsequent click after its estimated finish as a separate attempt. The parser cannot distinguish the two variants by ID alone. Custom rules that enable repeated purchases of other technologies fall outside this model.
- Use unambiguous cancellation evidence in memory to prevent false completions. Omit cancellation timestamps and repeat links from storage.
- For age advances use only valid target-player `SystemAge` events in `replay.events`. Use their timestamps for both completion and age boundaries. A notification without a click is valid. Without a notification, leave completion unknown. Never estimate an age transition.
- Estimate ordinary upgrades in a second pass over the retained clicks. For a known building object, start after the previous queued work ends or at the last click, whichever is later. Add the technology catalog duration. Different building IDs operate independently. For a group selection, leave the object ID null and use the nominal click estimate. A shared primary ID alone cannot establish one queue.
- Use the actual observed age finish to establish when that Town Center becomes available. For the reviewed standard Franks, Japanese, Slavs and Bohemians, allow 25 seconds per villager ordered during the advance at that single Town Center. For Bohemians, allow 51 seconds per monk at a single monastery. These are limited estimates. Do not accumulate all villager orders since game start. Failed orders, idle time, population limits, speed modifiers and most production queues remain unresolved. See [villager timing](https://idletc.com/fundamentals) and [monk timing](https://liquipedia.net/ageofempires/Monk).
- A manual deletion of a uniquely identified building interrupts active and queued estimates there. If that building is only a possible location, withhold an overlapping finish. An unqueue without a technology ID normally leaves affected estimates unknown. On build 188329 a positive `unknown5` and evidence of later queued units can indicate removal behind the active research. This interpretation is provisional. Enemy destruction cannot be reliably inferred from the reviewed orders.
- For standard random-map games without custom datasets, cheats, all technologies, turbo or handicap settings, use observed age transitions to add the reviewed automatic grants. Franks receive Horse Collar, Heavy Plow and Crop Rotation at Feudal, Castle and Imperial. Bohemians receive both mining upgrades at Feudal and both shaft upgrades at Castle. Leave event sequence, building object and click absent. Set start and finish to the age timestamp. Skip any technology already present.
- Leave completion null for missing durations, cancellations, unresolved interruptions or an estimated finish beyond match end. A queued upgrade projected to start after the game has no start time either.
- For each reached age, use `[reached_at_ms, next_reached_at_ms)`, ending the final interval at match end. Start at the replay's initial age at time zero. An order at the transition belongs to the new age. An age click alone does not move the boundary. If a transition cannot be placed reliably, withhold affected age statistics and retain match-wide metrics.

### 3.3 First 15 farms

Read the full player stream once for APM, farm collection and extraction of research and queue events. Process the smaller research and queue subset afterward because final age boundaries and research outcomes depend on later events. For farm collection, a payload with an explicit different player ID is ignored. The other analyzers require the loader’s player-partitioned stream. Events without player IDs must come from an already partitioned player stream. Sort valid farm commands by time and sequence before applying the supplied heuristic. Decode each command with `parser/binary_decoder.py`. Require the documented 28-byte header and finite coordinates. Skip invalid commands and continue. The CLI marks estimates incomplete because a skipped command could have been a farm. This flag is not stored in SQLite.

Maintain candidates with coordinates, first and last command time, first event sequence and number of clicks. For each farm command, scan candidates in insertion order. A candidate matches at distance strictly below two tiles.

- If the command is less than 15 seconds after the last click, add it to that candidate and update the last-click time.
- If it is between 15 and 360 seconds inclusive, ignore it unless the candidate has at least three clicks. In that case replace the candidate with the new click as a fresh candidate.
- If no candidate meets either time rule, add a new candidate.

After processing all commands, discard candidates with three or more clicks. Sort the rest by first command time and sequence and store up to 15 in `farm_timings`. Read the entire match because a later click can change an earlier candidate. A candidate time is an observed command time, while its interpretation as a successful farm placement is an estimate. The grouping can discard legitimate nearby shift orders or keep a failed order. It does not prove that a foundation was created.

### 3.4 Most frequently queued military units

Show up to three distinct military unit names in rank order for Dark, Feudal, Castle and Imperial. Use each participant's queue commands and the age at issue time. Include military land and naval units, siege, monks and unique military units. Exclude economic units and unknown IDs.

The ranking sums the positive requested `amount` in each `DeQueue` command once, including batches. It does not multiply by selected buildings. Combine IDs that have the same catalog name, using the smallest ID encountered as the representative. Break ties by that representative ID. Discard frequencies after ranking. Ambiguous unqueues and building deletions do not erase recorded requests. The available fields do not reliably identify which units were canceled or finished. Do not remove rapid queue orders based on time alone. Record each order in the age when it was issued, including during an age-up. Keep a shorter list when fewer types were queued. Report an unavailable age boundary separately from an age with no qualifying orders.

Do not infer creations, surviving units, population at a given minute or villager counts from queue commands.

## 4. SQLite contract

The authoritative DDL is [parser/schema.sql](../parser/schema.sql). All elapsed times use integer game milliseconds. IDs inside the database and game object IDs have different purposes.

```text
maps ── matches ── match_players ── players
                       ├── civs
                       ├── apm
                       ├── farm_timings
                       ├── researches
                       └── epoch_top_units
```

| Table | Row meaning and constraints |
| --- | --- |
| `matches` | One game per unique `match_uuid`. File name, timestamp, duration, map FK, match type, rated flag, starting age, build and creation time. Generate whole seconds from milliseconds. |
| `players` | Reusable profile identity, current name and latest game timestamp. A missing profile ID creates a game-local identity. |
| `maps`, `civs` | Reusable map and civilization lookups. Keep game IDs separate from SQLite IDs. |
| `match_players` | One row per participant in a game. Unique on both `(match_id, player_id)` and `(match_id, player_number)`. Store replay slot, color, resolved team when assigned, civ FK, starting Elo, winner, analysis version and creation time. |
| `apm` | One row per `match_player_id`. APM and eAPM minimum, maximum, median and generated efficiency. |
| `farm_timings` | One row per `(match_player_id, farm_no)`. Store the first contributing event sequence and its issue time for each retained placement estimate. Ordinals 1–15 only. |
| `epoch_top_units` | One row per `(match_player_id, epoch_name, rank)`. Store unit ID and name with no quantities. Allow Dark, Feudal, Castle and Imperial, ranks 1–3, no duplicate types in an age. |

Technology and unit names remain inline with their IDs. Keep the existing Python catalogs. Import failures and unsupported recordings remain visible in the CLI. Analysis warnings are neither collected nor stored.

### 4.1 Research attempts

| Field | Meaning |
| --- | --- |
| `id`, `match_player_id` | Attempt identifier and participant FK. Obtain the match ID by joining `match_players`. |
| `tech_id`, `tech_name`, `category` | Technology catalog identity. Category is age, eco, military or other. |
| `clicked_at_ms` | Last recorded research command for the attempt. Absent for automatic grants and advancement notices without a click. |
| `started_at_ms` | Estimated or observed start. Leave unknown for an age notification without start evidence. |
| `finished_at_ms` | Only present for completed attempts. Known click, start and finish times must be chronological. |
| `created_at` | SQLite insertion timestamp. |

For a nominal finish beyond match end, store no finish. An ambiguous unqueue during the projected interval also yields no finish. A confirmed cancellation has no claimed completion. The five removed fields remain available in memory for analysis and CLI output. SQLite alone cannot distinguish a cancelled attempt from an unfinished or unknown attempt, nor directly identify whether a finish is observed, automatic or estimated. A non-null ordinary finish may be an estimate.

### 4.2 Import lifecycle

- Enable SQLite foreign keys on every connection. Save the game, participants, lookups and all derived rows in one transaction. Failure anywhere rolls back the entire import. Continue with the next file.
- Skip existing participants by default. Insert missing participants without duplicating the game. With `--reanalyze`, replace derived rows for all imported participants while preserving the game and participation IDs. Update the participant civilization in the same transaction. An ordinary duplicate with conflicting civilization is rejected. Never merge contradictory identities.
- Deleting a game cascades to its participants and metrics. Keep shared profiles, maps and civilizations. Reconstruct temporary age intervals from the starting age, observed research completions and game end only.
- Create `data/replays.db` if absent. For incompatible development schemas, report the error and explicitly rebuild from recordings. No migration or destructive reset on ordinary startup.

## 5. Acceptance tests

### Local replay regression

Use `replays/4.aoe2record` for player `Sibro` with the pinned parser and a temporary database. The values below come from inspecting the event stream and applying the rules independently.

| Check | Expected value |
| --- | --- |
| Duration and full-minute sample | 2,631,447 ms and 43 full minutes |
| Raw actions in full minutes | 2,612 excluding three system age notifications |
| APM min / max / median | 26 / 93 / 60 |
| eAPM min / max / median | 26 / 91 / 57 with explicit selection IDs required |
| Efficiency | 57 / 60 = 95% |
| First Feudal click and repeat | 430,521 ms and 430,716 ms, one reported attempt with the latter timestamp |
| Feudal / Castle / Imperial reached | 560,508 / 1,200,693 / 2,289,955 ms |
| Farm estimates 1 / 3 / 4 / 15 | 665,535 / 666,757 / 700,271 / 922,077 ms under the supplied heuristic. |
| Technology coverage | Process all 24 clicks, including IDs 197, 215, 429 and 96. Group repeats before persistence. Expect 22 command-based attempts and four automatic mining upgrades. |

### Synthetic and persistence tests

- **Minute boundaries.** In 125 seconds with raw counts `[0, 10]` and effective counts `[0, 8]`, ignore the last five seconds. Medians are 5 and 4, efficiency is 80%. A 59-second game has no complete sample. Three idle minutes have zero medians and null efficiency.
- **Repeats.** Identical moves at 59,900 and 60,100 ms count twice for APM and once for eAPM. A 320 ms gap, exactly two tiles, a different selection or missing actor IDs each retain the second order.
- **Research.** Cancel an upgrade and click it again. Ensure the cancelled attempt has no completion and the later click starts a fresh attempt. Verify that an unknown technology, another player's advancement and a click just before match end cannot fabricate an age boundary.
- **Queue rankings.** A batch requesting five Knights outranks two single Archer orders under the requested-quantity rule. An order issued before Castle belongs to Feudal. Include Dark Age. Return up to three names with deterministic ties and no quantities.
- **Farm storage.** Test the distance, 15-second and 360-second boundaries, three-click exclusion, later candidate replacement and changes caused by commands after the first 15. Check repeated coordinates and incomplete builds. The sample stores 15 estimates.
- **Clean rebuild.** Initialize two independent empty databases and import the same replay into each. Compare by match UUID and player identity, ignoring generated IDs and creation timestamps. Expect the same metrics and no rows returned by `PRAGMA foreign_key_check`.
- **Persistence.** Import twice, reanalyze once, then simulate a failed replacement. Expect one match, no duplicate children, the previous successful analysis intact and no foreign key violations.
- **Multiple participants.** A duel yields one game and two participants. A synthetic team game yields four separate analyses from one decoding. Identical event sequences and farm ordinals from different players must coexist. A failed second participant rolls back the first.
- **Profile chronology.** Import games out of order and reanalyze an older match. Confirm that every participant query displays the latest known name. Preserve the existing name on equal timestamps.
- **Generated efficiency.** Check zero and missing medians, recomputation after a median change and rejection of direct writes to the generated column.
- **Research uniqueness.** Reject duplicate ordinary completions on insert and update. Allow cancellations, retries, completions by another participant and repeated purchases of ID 408.
- **Research storage.** Verify click, start and finish, and keep status and timing source only in memory. Reject out-of-order times. Reject stale advancement messages that skip ages without supporting evidence.

## 6. Release criteria

See [current tasks](REWRITE_TASKS.md). Compare manually reviewed recordings with the stored rows and describe the absence of unseen reviewed games. Report both missed upgrades and false completions. A successful database test alone cannot establish gameplay accuracy.
