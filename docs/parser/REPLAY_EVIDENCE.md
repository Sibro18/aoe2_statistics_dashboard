# Decoded replay evidence and accuracy

Run this from the project root to export all values returned by the pinned `aoe2rec-py` parser and a separate inventory of their paths and types.

```bash
.venv/bin/python -m aoe2_replay.cli.replay_evidence replays/1.aoe2record --json /tmp/replay-1.json --inventory /tmp/replay-1-fields.json
```

The full JSON retains every value returned by `parse_rec`, including headers, all operations and raw payload arrays. JSON arrays represent Python tuples. The inventory counts each path and value type, including every list and tuple element. Exporting replay 1 produced about 26 MB of JSON. These files can contain player names, chat and match details. Keep exports local unless you intend to share them.

This is the entire structure returned by the installed Python library, not proof that the library exposes every byte or every field in the original file. Some fields are unknown or skipped by the upstream serializer. Unknown payload bytes remain available where the library returns them as `data` arrays. The [aoe2rec source](https://github.com/aoe2ct/aoe2rec) describes the parser implementation.

## Findings from the six local recordings

| Evidence | What it can support | Limit |
| --- | --- | --- |
| 31 accepted age notifications | Player-specific age completion and age boundaries | Stray announcements occur near the start of some recordings and require validation |
| Research orders | Technology, last click and selected building IDs | A selection can contain several buildings. There were 61 such research commands across the recordings |
| 2,621 unit queue commands | Unit type, requested amount and selected buildings | Queue requests do not confirm accepted requests or completed units. The ranking sums requested queue amounts without storing counts |
| 761 farm build commands | Command time, coordinates and selected builder IDs | A command does not prove a foundation was placed or finished. The farm table uses a repeated-click heuristic |
| Movement and interaction commands | Raw action counts and repeat detection | Across the six games 37–46% of eligible commands have explicit actor IDs |
| Postgame blocks | Leaderboard data and final world time | These recordings have leaderboard and time blocks, without a decoded per-unit or per-technology completion log |
| Chat | Player messages and age notifications | No unit-created or ordinary research-complete event was found in the decoded operations |

The installed `RecSummary` computes its player eAPM as a rounded action count divided by whole-game duration. It does not apply the project's repeat filter or supply per-minute minimum, maximum and median. It is not a direct replacement for the project's calculations.

## Ways to improve accuracy

1. **Use direct evidence first.** Keep age notifications, raw farm-command times and raw queue IDs separate from estimated research completions. Preserve uncertain outcomes when a selected building or cancellation cannot be identified.
2. **Decode more command payloads.** Compare unknown arrays and selection flags with the upstream parser and other independent implementations. Validate each interpretation across both players, builds and synthetic counterexamples before changing eAPM or queue logic. In particular, `selected = -1` has not been established here as proof of the previous selection.
3. **Reconstruct bounded queues.** Use building IDs, observed age transitions, nominal training and research durations, explicit deletes and cancellation evidence. Keep separate possibilities where resources, population caps, multi-building selection or interrupts make acceptance uncertain. The CLI labels estimates while the simplified database does not store provenance.
4. **Use versioned game data.** Match technology durations, civilization bonuses and automatic grants to the recorded game build and settings. The current catalog and grant rules are incomplete.
5. **Use actual game playback for stronger ground truth.** Where an appropriate game build is available, a reproducible playback capture can provide completion notifications and successful placements. Research compatibility first because older replays may not play correctly on newer builds. See [Age of Empires support](https://support.ageofempires.com/hc/en-us/articles/9897722830100-Age-II-DE-Replays-on-PC).
6. **Keep the evaluation honest.** Compare with the existing reviews per player and timing source, show unmatched events and sample sizes, and distinguish command timing from completed construction. All detailed reviews have already influenced development, so they cannot establish out-of-sample accuracy. A separate compatible simulator or game playback would require its own validation.

A command stream does not by itself establish the full evolving game state. Reconstruction depends on game logic and inputs such as resources, queue acceptance and destruction. The [replay data overview](https://github.com/ustacode/aoe2-apis/blob/main/docs/03-replays-and-ingame-data.md) describes that distinction.
