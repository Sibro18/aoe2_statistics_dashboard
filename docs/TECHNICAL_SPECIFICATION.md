AoE2 DE Replay Parser — Technical Specification

**Status:** Released (v1.0 · Analysis 1.11 · SQLite Schema 7)  
**Target Environment:** Python 3.11+, `aoe2rec-py` 0.1.25, SQLite 3.40+  
**Reference:** See [Validation Report](https://www.google.com/VALIDATION.md) for baseline accuracy and [Known Limitations](https://www.google.com/UNRESOLVED_PROBLEMS.md) for edge-case boundaries.

---

# 1. Purpose and Scope

Decode each Age of Empires II: Definitive Edition (`.aoe2record`) replay file once and persist a normalized match record with one participant row per human player. Support single-file and batch directory imports via `main.py`.

The parser computes and stores strictly four analytical metric groups per participant:

| Metric Group           | Output                                                                      | Evidence Source                                           |
| ---------------------- | --------------------------------------------------------------------------- | --------------------------------------------------------- |
| **Action Speed**       | APM and eAPM (min, max, median) + generated efficiency                      | Player-issued action commands + repeat filter             |
| **Upgrades & Ages**    | Click, estimated start, and observed/estimated finish per upgrade           | `Research` commands, `SystemAge` notices, civ grants      |
| **First 15 Farms**     | Estimated placement timestamps for up to 15 farms                           | `Build` commands grouped by spatial-temporal heuristic    |
| **Top Military Units** | Up to 3 ranked military unit names per age (Dark, Feudal, Castle, Imperial) | Positive `DeQueue` requests bucketed by age at issue time |

1. Purpose and Scope

Экспортировать в Таблицы

**Out of Scope:** Villager walking distance/time, intensity labels, military/economic action splits, standalone age-interval tables, and full game-state resource/population simulation. Development SQLite databases are disposable and rebuilt from recordings without schema migrations.

---

# 2. Input, Identity, and Time

- **CLI Modes:**
    - `--player NAME`: Requires an exact, case-insensitive, trimmed match in the replay header; prints the roster and that player's report while saving all human participants to SQLite.
    - `--all-players`: Skips name filtering and prints reports for all human participants.
- **Attribution:** Partition commands and `SystemAge` notices strictly by `replay_slot`. Never attribute events by color or display name.
- **Deduplication & Profiles:** Identify games by platform `match_uuid` (falling back to file hash). Store player names exclusively in `players.current_name`, updating `current_name` and `last_seen_at` only when a strictly newer UTC match is imported.
- **Ratings & Outcomes:** In ranked 1v1 duels, map zero-based leaderboard indices to one-based player slots for starting Elo, and infer winner/loser from a single known resignation. Leave unsupported or conflicting metadata as `NULL`.
- **Time Representation:** Store all elapsed game times as integer milliseconds (`[0, duration_ms)`). Truncate to whole seconds (`floor(ms / 1000)`) for `MM:SS` CLI display and generated SQLite second columns.
- **Validation:** Require a single-chapter recording starting at `0 ms` with positive sync duration and postgame data. Reject partial, restored, or multi-chapter files.

---

# 3. Calculation Rules

## 3.1 APM, eAPM, and Efficiency

Count one raw action per player-issued command (`source == "action"`), regardless of selection size or batch queue count.

1. Partition `[0, duration_ms)` into \(N = \lfloor \text{duration\_ms} / 60000 \rfloor\) consecutive full minutes, including idle minutes as `0` and excluding the trailing partial minute.
2. Compute `min`, `max`, and `median` across all N full minutes for both raw APM and filtered eAPM (returning `NULL` for all six metrics if N = 0).
3. Store `apm_efficiency = median(eAPM) / median(APM)` as a SQLite generated column in `[0, 1]` (`NULL` when median APM is `0` or `NULL`).

**Repeat Filter:** Suppress a raw action from eAPM only if all of the following hold against the immediately preceding raw action:

- Both share the same command type in `{"Move", "Interact", "Patrol", "Guard"}` and occur `< 320 ms` apart.
- Both contain identical, non-empty explicit acting `unit_ids`.
- Both target the same valid `target_id` (≥ 0), or neither has a valid target and their `(x, y)` coordinates are `< 2.0` tiles apart.

## 3.2 Upgrade Timings and Age Boundaries

- **Age Transitions:** Derived exclusively from valid player-attributed `SystemAge` chat notifications. Never fabricate an age completion from a click alone. Age intervals follow `[reached_at_ms, next_reached_at_ms)`, starting from the replay's initial age at `0 ms` and ending at `duration_ms`.
- **Command-Based Upgrades:** Deduplicate repeated clicks per pending upgrade in memory, retaining the final click timestamp. Estimate completion by serializing queued work per unique building object (`max(prev_finish, click) + catalog_duration`), or using `click + catalog_duration` when multiple buildings are selected.
- **Town Center & Monastery Queue Offsets:** Account for villager orders queued during an age advance (`25 s` per villager at a single TC for reviewed civs) and Bohemian monk orders (`51 s` per monk at a single monastery).
- **Interruptions & Boundaries:** Clear projected completions when a unique building is manually deleted, when unambiguous cancellation occurs, or when projected completion exceeds `duration_ms`.
- **Automatic Civilization Grants:** For standard random-map games without custom rules/cheats, insert automatic upgrades at observed age transitions (`started_at_ms = finished_at_ms = age_reached_ms`, `clicked_at_ms = NULL`):
    - **Franks:** Horse Collar (Feudal), Heavy Plow (Castle), Crop Rotation (Imperial).
    - **Bohemians:** Gold Mining & Stone Mining (Feudal), Gold Shaft Mining & Stone Shaft Mining (Castle).

## 3.3 First 15 Farms

Process valid `Build` commands (`building_id == BUILDING_FARM`) sorted chronologically by `(time_ms, seq)` after decoding the binary payload:

1. Match against existing farm candidates at Euclidean distance `< 2.0` tiles:
    - If `0 <= time_ms - last_ms < 15,000 ms`: increment `clicks` and update `last_ms`.
    - If `15,000 <= time_ms - last_ms <= 360,000 ms`: ignore unless `clicks >= 3`, in which case replace the rejected candidate with a fresh candidate (`clicks = 1`).
2. Otherwise, append a new candidate (`clicks = 1`).
3. Discard candidates with `clicks >= 3` (repeated failed/blocked clicks), sort survivors by `(first_ms, event_seq)`, and store up to 15 timestamps in `farm_timings`.

## 3.4 Top 3 Military Units per Epoch

- Filter `DeQueue` commands with positive `amount` for military land, naval, siege, monk, and unique units (excluding villagers, fishing ships, trade units, and unknown IDs).
- Bucket each request into the active age (`dark`, `feudal`, `castle`, `imperial`) at `event.time_ms`.
- Sum requested `amount` grouped by catalog display name (resolving shared names to the lowest `unit_id` encountered), sort by `(-total_amount, unit_id)`, and persist up to 3 ranked rows per age without raw counts.

---

# 4. SQLite Database Contract

Authoritative DDL: `parser/schema.sql` (Foreign keys enabled on every connection; single atomic transaction per replay import).

maps - matches - match_players - players
					- civs
					- apm
					- farm timnings
					- researches
					- epoch_top_units

|Table|Purpose & Key Constraints|
|---|---|
|**`matches`**|One row per unique `match_uuid` (`file_name`, `played_at`, `duration_ms`, `map_id`, `match_type`, `is_rated`, `initial_age`, `game_build`).|
|**`players`**|Reusable player profiles (`profile_id`, `current_name`, `last_seen_at`).|
|**`maps`, `civs`**|Lookup tables mapping game IDs to internal SQLite primary keys.|
|**`match_players`**|One row per participant (`match_id`, `player_id`, `player_number`, `replay_slot`, `color_number`, `team_id`, `civ_id`, `starting_elo`, `winner`).|
|**`apm`**|One row per `match_player_id` (`apm_min/max/median`, `eapm_min/max/median`, generated `apm_efficiency`).|
|**`farm_timings`**|Up to 15 rows per `match_player_id` (`farm_no` 1–15, `event_seq`, `issued_at_ms`).|
|**`researches`**|Upgrade attempts per `match_player_id` (`tech_id`, `tech_name`, `category`, `clicked_at_ms`, `started_at_ms`, `finished_at_ms`). Unique completed upgrade per `(match_player_id, tech_id)` except shared ID `408` (Spies/Treason).|
|**`epoch_top_units`**|Up to 3 rows per `(match_player_id, epoch_name)` (`rank` 1–3, `unit_id`, `unit_name`).|

**Import Lifecycle:**
- Duplicate `(match_uuid, replay_slot)` imports are skipped unless `--reanalyze` is passed, which atomically replaces derived metric rows while preserving `match_id` and `match_player_id`.
- Deleting a row from `matches` cascades to `match_players` and all metric tables while preserving shared `players`, `maps`, and `civs`.