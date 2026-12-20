# Replay parser validation

Schema 7 and analysis 1.11 were tested on Linux with Python 3.11, aoe2rec-py 0.1.25, SQLite 3.40.1 and six DE build 188329 duels. Both human players were analyzed in every game. A four-player team game was tested with synthetic data. Sibro has detailed reviews for recordings 1–5. Recording 6 has metadata and an eAPM reference only.

## Reproduce the checks

Run from the repository root with recordings in `replays/`. Use an unused database path for the first command that imports games. Repeat the import to exercise duplicate detection, then reanalyze one game.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python main.py replays --all-players --db data/trial.db
.venv/bin/python main.py replays --all-players --db data/trial.db
.venv/bin/python main.py replays/4.aoe2record --player Sibro --db data/trial.db --reanalyze
```

To rebuild a development database, close connections and move the old file aside before importing the original recordings. There is no migration. Startup rejects incompatible schemas.

## Database and import checks

All 80 tests passed with the six local fixtures available. The integration checks in `tests/test_recordings.py` read decoded operations independently of the loader for both players. They compare raw orders with minute statistics, farm timings, last research clicks, age notices and queue rankings. Those checks share the decoder and ID catalog with the parser, so errors within those sources may go undetected.

| Stored data | Six duels |
| --- | ---: |
| Shared matches | 6 |
| Distinct player profiles | 7 |
| Match participants | 12 |
| APM summaries | 12 |
| Farm orders | 178 |
| Research attempts | 256 |
| Military ranking entries | 69 |

A second import skipped all six games. Reanalysis reproduced the metrics. SQLite integrity and foreign-key checks passed.

Synthetic tests verified generated efficiency after median changes, zero and missing medians, and rejection of direct updates to efficiency. Out-of-order imports, tied timestamps and reanalysis preserved the latest known profile name. The database rejected duplicate completed upgrades on insert and update while accepting cancellations, retries, different participants and repeat purchases of the shared Spies/Treason ID. The six recordings contain no examples of ID 408, so that exception has synthetic coverage only.

A synthetic team game produced four independent summaries from one decode. Tests also cover isolated participant replacement, missing profiles, conflicting slot identities, incomplete and conflicting rating evidence, cascading deletes and failure while writing the second participant. The failed transaction left no partial game.

## Sibro’s regression baseline

| File | Slot | Color | Starting Elo | Result | Median APM | Median eAPM | Efficiency | Farm orders |
| --- | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: |
| 1 | 2 | P5 | 1586 | Loss | 64 | 62 | 96.9% | 15 |
| 2 | 2 | P5 | 1568 | Loss | 63 | 62 | 98.4% | 14 |
| 3 | 1 | P6 | 1551 | Win | 71 | 70 | 98.6% | 15 |
| 4 | 1 | P6 | 1564 | Win | 60 | 57 | 95.0% | 15 |
| 5 | 1 | P6 | 1660 | Win | 72 | 70 | 97.2% | 15 |
| 6 | 1 | P6 | 1610 | Loss | 70 | 66 | 94.3% | 15 |

The six manual reviews agree with Sibro’s displayed color, starting Elo, civilization, map and result. The replay slot attributes commands. The header color ID plus one identifies the displayed number. The single ranked-duel leaderboard uses zero-based slots. Team ratings and results still need independent evidence. File 5 is the replacement Japanese game on Arabian Desert. Earlier reports used a different file under that number.

## Recorded chat

```bash
.venv/bin/python -m tools.inspect_chat replays
```

The decoded operations and `RecSummary.get_chat()` exposed 6, 4, 9, 9, 6 and 8 messages respectively. The 42 records include 34 age announcements and eight player messages or taunts. After ignoring stale messages, 31 age advances remained across both sides. No recorded chat reported unit creation or ordinary research completion. The raw recordings contained no matches for the English strings `created` or `research complete` in UTF-8 or UTF-16LE. The perspective-specific log may be produced during playback. These checks cannot rule out other binary encodings or other builds.

## First calibration pass

```bash
.venv/bin/python -m tools.calibrate --db data/trial.db --replays replays --verbose
.venv/bin/python -m tools.calibrate --db data/trial.db 5.aoe2record
```

The comparison reads the original review tables, matches filename and player, checks starting Elo where provided and pairs technologies by ID. The optional scan verifies UUID and replay slot before checking all farm commands. No review data is used during analysis. Approximate timestamps are treated as whole game seconds. Timing errors use absolute differences and the nearest-rank 90th percentile. Clicks and estimated starts are displayed separately because a review time labeled “last press” may describe a delayed start.

The previous analyzer was rerun on the same recordings before changes. Replays 1–4 informed the changes. Replay 5 was checked separately after implementing the rules. Its notes and metadata were already visible, so this is a limited check. All five are now regression cases.

| Sibro’s five detailed games | Analysis 1.5 | Analysis 1.6 |
| --- | ---: | ---: |
| Reviewed completions found | 100 / 110 | 109 / 110 |
| Predicted finishes contradicted by three unfinished entries | 1 | 0 |
| Predicted finishes absent from the review | 0 | 0 |
| Matched ordinary upgrades with usable finish times | 85 | 87 |
| Median absolute error for those estimates | 1.00 s | 0.94 s |
| 90th percentile absolute error for those estimates | 24.67 s | 2.22 s |

The review was corrected after the first pass. Replay 2 Bodkin Arrow is confirmed complete with an unknown finish time, so it remains excluded from timing error. Replay 3 Elite Boyar finished around 64:24. The estimated finish is 64:25.2. The table above records the earlier comparison before that correction. The matched sets differ slightly. These measurements do not establish accuracy on unseen games.

| Analysis 1.6 | Completions found | Estimated finishes scored | Median absolute error | 90th percentile |
| --- | ---: | ---: | ---: | ---: |
| Games 1–4 | 96 / 97 | 76 | 0.89 s | 1.86 s |
| Game 5 | 13 / 13 | 11 | 1.05 s | 14.37 s |

All 13 reviewed age advancements were within one second. The seven automatic grants were also within one second because they use those observed transitions. In analysis 1.7, the 256 attempts across both players comprised 31 observed advances, seven automatic grants, 200 estimated completions, six unfinished attempts and 12 unknowns. Schema 6 does not persist these classifications.

### What changed and where timing remains uncertain

- In game 1, Plate Mail Armor and Blast Furnace were clicked 420 ms apart at blacksmith 5218. The latter waits until 40:26.823. Its projected finish falls after the game ends at 41:56, so it remains unfinished. All three Frankish farm technologies are present.
- In game 3, Husbandry, Bloodlines and Light Cavalry now run in order at stable 11646. Pikeman remains unknown after a two-barracks selection and several unqueues. The manual review reports completion. A positive unqueue field with later unit orders is only provisional evidence of a waiting unit cancellation.
- In game 4, Pikeman and Squires share a three-barracks selection. Their primary ID alone would incorrectly serialize them. The four Bohemian mining grants use the observed age times. Two monk orders delay Sanctity to within 1.36 seconds of the review. Capped Ram is still 52.94 seconds early. Two Bombard Cannon orders precede that click, but neither completed training nor exact queue allocation is directly visible.
- In game 5, Bodkin Arrow now waits for Padded Archer Armor. The estimated finish differs by 1.06 seconds or less. Loom and Wheelbarrow are still about 14 and 19 seconds early. Across the five games, estimated Loom finishes can be up to 36.62 seconds early.

## Other metric checks

- **APM and eAPM.** Replay 4 has 2,612 commands across 43 full minutes, of which 2,544 survive filtering. The medians are 60 and 57. Only 732 of 1,706 eligible orders have explicit actors. Repeats with unknown selections can remain. AoE Insights uses a different calculation and serves as a comparison only.
- **Farm timings before analysis 1.9.** The stored first 15 orders agreed with independently decoded raw commands in all 12 player streams. At a two-second tolerance the reviews match 32 of 75 orders by ordinal, 62 by time alone among the stored orders and 68 by time alone across all orders. Time-only matches are one-to-one and allow skipped commands. They cannot establish successful placements. Game 4 orders 3 and 4 share coordinates. Game 5 orders 4–7 repeat one location within a second. Game 2 contains 14 farm commands. No missing command was invented.
- **Military queue rankings.** Both lists in game 5 agree with the notes. In game 3 the Castle queue includes Archer, Skirmisher and Monk when requested batch sizes are summed. The review lists Archer, Knight and Mangonel. In game 4 Imperial orders still use ID 93, which the catalog calls Spearman, while the review names Halberdier. In game 4 Castle, weighting by requested batch size changes the list from Hand Cannoneer, Battering Ram and Monk to Hand Cannoneer, Spearman and Battering Ram. The manual review lists the former. The ranking preserves the requested unit ID. The playback army can differ after upgrades and cancellations.

See the [remaining work](REWRITE_TASKS.md) for additional evidence needed before release.

The corrected review produces 109 of 110 reported completions, no contradicted finishes, and 88 scored estimated finishes. Their median absolute error is 0.94 seconds and the 90th percentile is 2.22 seconds. These results remain in-sample.

The comparison also measures recorded research clicks. For 106 manually reviewed attempts with recorded clicks, the median absolute difference is 1.08 seconds and the 90th percentile is 18.84 seconds. Some review values may reflect queue starts. These figures are descriptive and include unfinished or unknown attempts.

Analysis 1.7 combines queued catalog IDs that share an identical unit name before ranking. A synthetic case verifies that both Spearman IDs contribute to one rank. A clean six-game rebuild produced the same 64 ranking rows as analysis 1.6 before the later amount-weighting change.

The six recordings contain 1,518 Build commands, each with a 28-byte header before its object IDs. Truncated headers are rejected before farm numbering. A persistence regression test also verifies that a duplicate with conflicting civilization is rejected and explicit reanalysis updates the civilization with the metrics. Other game builds may require separate payload verification.

The repeat filter was reviewed against its documented rules. Focused tests and the six-recording raw-order comparisons pass. This verifies consistency with the specified filter, not whether that filter measures decision quality. A failed second participant during reanalysis also rolls back the first participant’s civilization and metrics.

The complete library output for replay 1 is exported and checked field-for-field against `parse_rec` by `tests/test_replay_evidence.py`. The test includes all operations, not only those consumed by the analyzer. The separate path and type inventory includes repeated array elements. See [decoded replay evidence](REPLAY_EVIDENCE.md) for the six-game findings and remaining accuracy options.

## Schema 6 and queue amounts

Before and after schema 6, the same six recordings produce identical 12 APM rows, 178 farm rows and 256 research rows when compared by game UUID, player slot, technology and timing. Research comparison against the five detailed reviews remains 109 of 110 reported completions with no contradicted finishes. The 88 estimated finishes have median absolute error 0.94 seconds and 90th percentile error 2.22 seconds. These are in-sample results.

The five removed research columns remain in memory during the analysis and CLI report. SQLite no longer records the source or status. The calibration tool infers source for the current model from age category and the presence of a click. This inference is specific to the current analyzer and cannot recover lost evidence for arbitrary database rows.

Positive military queue requests are ranked by summing their requested amounts. No quantities are persisted. A batch of five requests contributes five, once even when multiple buildings are selected. This describes requests and does not prove that the game accepted or completed them. Relative to command-frequency ranking, 20 ranking rows differ between the two 64-row datasets. The game 4 Castle ranking becomes less consistent with the manual review, so requested amounts are not established as a better proxy for created units.

Before analysis 1.9, farm analysis saved each recorded build command in sequence, even if several commands used the same coordinates and timestamps. Separate commands can represent shift-queued placements. We do not infer extra farms from a single command or discard repeated coordinates. The reviewed farm ordinals agree within two seconds for 32 of 75 rows, unchanged. Match times agree for 68 of 75 reviewed farms when searching all orders without requiring the same ordinal. This is not a measurement of accepted or completed farms.

## Supplied farm heuristic, analysis 1.9

The farm logic from the supplied analyzer is now isolated in `parser/farms.py`. It groups clicks less than two tiles apart, uses the 15-second and 360-second rules, and excludes candidates with at least three clicks. Each stored time belongs to an actual recorded command. Whether it represents a successful placement is estimated. The complete game is processed because later clicks can change an earlier candidate.

| Reviewed recording | Previous raw commands within 2 s | Supplied heuristic within 2 s |
| --- | ---: | ---: |
| 1 | 8 / 15 | 7 / 15 |
| 2 | 13 / 15 | 13 / 15 |
| 3 | 4 / 15 | 6 / 15 |
| 4 | 3 / 15 | 13 / 15 |
| 5 | 4 / 15 | 15 / 15 |
| **Total** | **32 / 75** | **54 / 75** |

These reviewed games were used to evaluate the method. The results are not independent validation. The heuristic treats close clicks as repeated attempts and may remove legitimate nearby shift orders or leave failed build orders. In replay 1 the match count fell by one. It cannot confirm when a foundation was created.

A fresh database was imported, imported again and reanalyzed. Six duplicates were skipped and both players in all games were reanalyzed. APM, research timing and military ranking rows remained identical to analysis 1.8. The 178 farm rows include 128 differing rows across the old and new sets. Both SQLite integrity and foreign-key checks passed. The previous database was saved at `/tmp/aoe-before-farm-1.8.db` during the rebuild.

## Farm event handling in analysis 1.10

Malformed or undecodable build events are skipped and later farm orders remain available. The CLI marks farm estimates incomplete because the missing event might have affected their ordinals. Raw build payloads can be decoded on demand. Explicitly attributed commands from other players are excluded from farm collection. Commands without a player ID are accepted only under the caller’s responsibility to supply a player-partitioned stream.

Farm candidates are sorted by game time and event sequence before grouping. The complete event stream is read once for APM, farm collection and extraction of the smaller set of research and queue events. Research and unit analysis revisit that subset after age boundaries are known. Tests cover malformed and non-finite fields, player isolation, raw payloads, unsorted timestamps, short matches and a stream that can be read only once.

A clean six-game import, duplicate import and reanalysis reproduced all 12 APM rows, 178 farm estimates, 256 research rows and 64 unit-ranking rows from analysis 1.9. Database integrity and foreign-key checks passed. The manual-review comparison remains 54 of 75 farm ordinals within two seconds.

## Dark Age rankings and queue evidence

Dark Age is included in the unit-ranking table and CLI. Sibro’s Dark Age ranking contains Militia in games 3 and 5, matching the reviews. Game 6 also has recorded Militia requests, though its review does not include a Dark Age ranking. A fresh schema 7 rebuild preserved all 64 non-Dark unit-ranking rows, 178 farm estimates, 256 research rows and 12 APM rows. Duplicate import, reanalysis, integrity and foreign-key checks passed.

The stored ranking measures the amounts requested in queue commands at issue time. An unqueue identifies selected building objects but does not reliably identify the unit or prove that it was still queued. A deletion does not show which previously requested units completed before it. Rapid queue commands can be intentional or fail from missing resources. Consequently neither ambiguous cancellations nor rapid commands are automatically removed. Unit creation and research-completion chat messages were absent from the six decoded recordings. The existing per-player age notice rejects the early stray Castle announcement in game 3 and uses the observed 27:30.631 transition. Franks and Bohemians retain the automatic grants already covered by regression tests.
