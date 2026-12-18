# Replay parser validation

Tested with Python 3.11, aoe2rec-py 0.1.25, SQLite 3.40.1 and six local recordings of DE build 188329. These are command-based measurements for Sibro. The checks establish reproducibility and highlight evidence gaps. Independent in-game telemetry was unavailable.

## Run locally

From the repository root, use a fresh database path for an isolated import. The default `data/replays.db` is created on first import. Input files belong in `replays/`. Both directories hold local data.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python main.py replays --player Sibro --db trial.db
.venv/bin/python main.py replays/4.aoe2record --player Sibro --reanalyze
```

The last command recomputes one match in the default database and prints the report. An ordinary duplicate import prints a skip. For an explicit development reset, close database connections, move the old database aside and import the directory again. Use an unused destination for the old file.

```bash
mv -n data/replays.db data/replays.previous.db && .venv/bin/python main.py replays --player Sibro
```

## Results

| Replay | Median APM | Median eAPM | Efficiency | Orders with actors¹ | Farm rows | Activity coverage² |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 64 | 62 | 96.9% | 832 / 2,052 | 15 | 38.7% |
| 2 | 63 | 62 | 98.4% | 530 / 1,279 | 14 | 37.9% |
| 3 | 71 | 70 | 98.6% | 1,417 / 3,340 | 15 | 43.9% |
| 4 | 60 | 57 | 95.0% | 732 / 1,706 | 15 | 36.9% |
| test | 69 | 68 | 98.6% | 124 / 374 | 0 | 16.2% |
| test2 | 70 | 66 | 94.3% | 964 / 2,062 | 15 | 41.4% |

¹ Explicit selections among Move, Interact, Patrol and Guard commands in full minutes. Only pairs with the same known actors qualify for repeat suppression.

² Share of all player actions classified as military or economic, including the final partial minute.

### Player identity check

For Sibro, files 1 and 2 have replay slot 2 and color ID 4 (P5). Files 3, 4, test and test2 have replay slot 1 and color ID 5 (P6). The profile ID and the recorder slot agree with the selected player across all six recordings. The in-game display still needs an independent check against a future session. Command attribution continues to use the slot.

### What the numbers support

- **APM and efficiency.** In replay 4, 2,612 commands in 43 full minutes give a mean of 60.7 and median of 60. The filter keeps 2,544 commands and the median drops to 57. Efficiency uses the medians. At 42.9% explicit selection coverage, the filter misses possible duplicates. A high ratio alone cannot establish decision quality.
- **Age timing.** In replay 4, the last Feudal click at 430,716 ms and advancement at 560,508 ms are 129.792 game seconds apart. The first click 195 ms earlier contributes to APM. Only the last click appears in the research row. Replay 3 contains an implausible Castle notice at 9.880 seconds before Feudal. The parser warns and uses the later Castle notification at 27:30. Every recorded age interval across all six matches is contiguous and together they cover each game exactly.
- **Upgrades.** The 121 raw clicks produce 112 rows after grouping repeats. These include 13 observed age completions, 90 estimated technology completions and 9 unknown finishes. Seven estimates overlapped ambiguous unqueues and two would fall after match end. All observed technology IDs have names. The [Siege Engineers tech tree](https://github.com/SiegeEngineers/aoe2techtree) supplied ID and nominal duration data. In replay 4, Loom was clicked at 399,243 ms and its estimated finish is 424,243 ms. Pikeman and Squires were clicked at the same building only 210 ms apart. The report flags Squires as potentially delayed. Estimates use the last click plus the nominal duration and do not simulate building queues or civilization bonuses.
- **Farms.** Replay 4 commands 3 and 4 share coordinates. Both count, so #15 falls at 15:08. Replay 2 has only 14 orders. The 7:32 game in test has no farm orders or age advancement. No extra rows were inserted.
- **Walking.** Replay 4 yields 4,192.6 estimated villager-seconds from 993 segments involving 111 builder IDs. This is equivalent to 1.59 villagers walking throughout the match. The total can exceed match duration because villagers move simultaneously. Missing selections, automatic gathering trips, interrupted orders, builder identity and speed assumptions limit accuracy. Never interpret this as time lost.
- **Military queue rankings.** Replay 4 yields Scout Cavalry and Spearman in Feudal, Hand Cannoneer, Battering Ram and Monk in Castle, then Spearman and Bombard Cannon in Imperial. Each positive queue command contributes one occurrence regardless of batch size. Only ranks, IDs and names are stored for eligible ages. These rankings describe player requests.
- **Intensity.** Exact-length tactical payloads identify actors in Patrol, Stance and Formation orders. In these recordings those IDs never overlapped the builder IDs. Inferring roles from this evidence raises match coverage from 5.9%–19.6% to 16.2%–43.9%. Missing and mixed selections limit coverage. The classified military share can differ from the actual share. The Feudal 60% and Castle 70% thresholds pass synthetic tests. Labels remain null pending independent manual calibration.
- **Metadata.** A single resignation provides outcome evidence for each duel. Only postgame Elo was available. Starting Elo remains null. Map ID 77 remains unnamed in the local catalog.

## Checks performed

The 35 automated tests include minute boundaries, unknown selections, farm ordinals, out-of-order age chat, cancellations, queue rankings, ties, atomic writes and clean rebuilds. The local fixture tests skip if a recording is absent. The six-file comparison in `tests/test_recordings.py` reads decoded operations independently of the project loader to check APM, eAPM, farm times, technology clicks, age notices, action totals and queue rankings. It shares the decoder and ID catalog, so errors within those sources may go undetected.

Two independent six-file imports produced identical rows excluding creation timestamps. Each contained six matches, 19 age intervals, 74 farm commands and 112 research records. Reanalysis reproduced the same values. SQLite integrity and foreign-key checks passed. The per-age action totals matched the raw orders in each interval. A separate mixed directory test failed the invalid file, imported the valid recording and skipped its duplicate. A forced write failure preserved the prior analysis.
