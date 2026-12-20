# Known Parser Limitations

This document records the inherent limits of command-stream replay analysis in Age of Empires II: Definitive Edition (`.aoe2record`) so downstream dashboards and analytics queries interpret the stored metrics accurately.

---

## 1. Research Timings & Queues

- **Estimated vs. Observed Finishes:** Ordinary upgrades are projected from the final recorded `Research` click and catalog duration. SQLite stores `clicked_at_ms`, `started_at_ms`, and `finished_at_ms` without a separate provenance flag, so completed rows may represent either observed transitions (age advancements and automatic civ grants) or estimated completions.
- **Town Center & Production Queue Delays:** Upgrades sharing a building with unconfirmed villager or military training (such as Loom, Wheelbarrow, Hand Cart, or siege orders) can finish later than projected when earlier queue requests are delayed or blocked.
- **Ambiguous Multi-Building Interruptions:** When multiple military buildings are selected together, explicit `Unqueue` commands or building deletions do not always identify which specific building held the active research, leaving affected upgrade completions as `NULL` (unknown).
- **Civilization & Patch Scope:** Automatic civilization grants and queue offsets currently cover the verified standard-game rules (e.g., Franks farm upgrades, Bohemians mining upgrades). Custom datasets, cheats, turbo/handicap modes, or future balance patches can alter actual durations.

## 2. First 15 Farm Placements

- **Command Intent vs. Confirmed Foundation:** `farm_timings` records the first command timestamp (`issued_at_ms`) for up to 15 spatially grouped `Build` orders (`< 2.0` tiles, `< 3` repeated clicks). Because `.aoe2record` files do not emit a foundation-created event, rare double-clicks offset by `>= 2.0` tiles or blocked placements can still appear, while legitimate tightly-packed shift placements may occasionally merge.
- **Incomplete Flag:** If a recording contains malformed or undecodable `Build` headers, those packets are skipped and the CLI marks farm ordinals as potentially incomplete.

## 3. Top Military Units per Epoch

- **Requested Amounts vs. Created/Surviving Units:** `epoch_top_units` ranks units by summing positive requested `amount` values in `DeQueue` commands at issue time. It does not subtract ambiguous cancellations (`Unqueue`), destroyed buildings, resource-blocked clicks, or combat losses.
- **Base Unit ID Retention:** Replays frequently continue recording a unit line's base catalog ID (e.g., Spearman) even after its upgrade (e.g., Halberdier) has completed.
- **Age-Up Window Attribution:** Units queued while an age advancement is actively researching are bucketed into the age active at command issue time rather than the age in which they finish training.

## 4. APM & eAPM

- **Missing Actor IDs:** The repeat filter requires explicit acting `unit_ids` to suppress duplicate commands (`< 320 ms`, `< 2.0` tiles). Orders lacking decoded actor IDs are retained in eAPM.
- **External Benchmark Differences:** AoE2Insights computes eAPM over total match duration using proprietary filtering rules, so its numbers are an external reference rather than a 1-to-1 match with this parser's full-minute median eAPM.
