# Replay Parser Validation Report (v1.0 Baseline)

**Parser Version:** v1.0 (Analysis 1.11 · SQLite Schema 7)  
**Test Environment:** Python 3.11+, `aoe2rec-py` 0.1.25, SQLite 3.40+, AoE2 DE Build 188329  
**Fixtures:** 6 ranked 1v1 duels (`replays/1.aoe2record`–`6.aoe2record`) + synthetic multi-player and persistence test suite

---

## 1. Verification Commands

Run from the repository root to verify unit/integration tests and database import idempotency:

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python main.py replays --all-players --db data/trial.db
.venv/bin/python main.py replays --all-players --db data/trial.db
.venv/bin/python main.py replays/4.aoe2record --player Sibro --db data/trial.db --reanalyze
```

---

## 2. Database & Persistence Integrity

All 80 unit and integration tests pass. Importing the six fixture duels (`12` total human participants) produces the following verified baseline:

| Entity / Table | Verified Count (6 Duels) | Integrity Checks |
| :--- | ---: | :--- |
| `matches` | 6 | Duplicate imports skipped cleanly; UUID deduplication verified |
| `players` | 7 | Out-of-order imports and ties preserve latest `current_name` |
| `match_players` | 12 | Slot attribution, colors, starting Elo, and duel outcomes match reviews |
| `apm` | 12 | Generated `apm_efficiency` matches `median(eAPM) / median(APM)` |
| `farm_timings` | 178 | Ordinals 1–15 stored per player; malformed headers skipped safely |
| `researches` | 256 | Unique completed upgrade constraint enforced (ID 408 exempted) |
| `epoch_top_units` | 69 | Ranks 1–3 across Dark, Feudal, Castle, and Imperial Ages |

Synthetic tests confirm atomic rollback on participant write failure, four-player team isolation from a single decode, cascading match deletion, and clean schema rebuilds with zero `PRAGMA foreign_key_check` errors.

---

## 3. Player Baseline (`Sibro`, Matches 1–6)

| File | Slot | Color | Civ | Map | Starting Elo | Result | Median APM | Median eAPM | Efficiency | Farms Stored |
| :---: | :---: | :--- | :--- | :--- | ---: | :--- | ---: | ---: | ---: | ---: |
| `1.aoe2record` | 2 | P5 (Cyan) | Franks | Arabian Desert | 1586 | Loss | 64 | 62 | 96.9% | 15 |
| `2.aoe2record` | 2 | P5 (Cyan) | Japanese | Arabian Desert | 1568 | Loss | 63 | 62 | 98.4% | 14 |
| `3.aoe2record` | 1 | P6 (Purple) | Slavs | Arabian Desert | 1551 | Win | 71 | 70 | 98.6% | 15 |
| `4.aoe2record` | 1 | P6 (Purple) | Bohemians | Arabia | 1564 | Win | 60 | 57 | 95.0% | 15 |
| `5.aoe2record` | 1 | P6 (Purple) | Japanese | Arabian Desert | 1660 | Win | 72 | 70 | 97.2% | 15 |
| `6.aoe2record` | 1 | P6 (Purple) | Japanese | Megarandom | 1610 | Loss | 70 | 66 | 94.3% | 15 |

---

## 4. Metric Accuracy Against Manual Reviews (Matches 1–5)

### 4.1 Age Advancements & Upgrades
- **Age Transitions:** 13 / 13 reviewed age advancements match observed `SystemAge` notifications within **1 second** (including filtering out an early stray Castle notice in Match 3).
- **Automatic Civilization Grants:** 7 / 7 reviewed instant upgrades (Franks farm line in Match 1; Bohemians mining line in Match 4) match observed age transitions within **1 second**.
- **Command-Based Upgrades:** 109 / 110 reviewed completions found with **0 contradicted finishes** (unfinished attempts like Match 1 Blast Furnace and Match 2 Elite Skirmisher are correctly withheld). Across 88 scored completion estimates, median absolute error is **0.94 seconds** (90th percentile: **2.22 seconds**).

### 4.2 First 15 Farm Placements
- **Strict Ordinal Match (<= 2 s tolerance):** **54 / 75** rows match on exact ordinal index (up from 32 / 75 before spatial-temporal click filtering), with **15 / 15** exact ordinal matches in Match 5 and **13 / 15** in Matches 2 and 4.
- **Timestamp Match Across All Stored Farms:** **73 / 74** stored timestamps align within **0–2 seconds** of actual farm placements in the reviews (ordinal shifts in Matches 1 and 3 occur solely where burst mill-farm clicks differed by 1 farm from manual review counts).

### 4.3 Top Military Units per Epoch
- **Dark Age:** Militia ranked #1 in Matches 3 and 5, matching reviews.
- **Feudal, Castle & Imperial Ages:** Requested `DeQueue` sums match reviewed unit compositions across standard builds, with minor rank differences when unqueued batches or base unit IDs (e.g., Spearman ID retained after Halberdier upgrade in Match 4) remain in the raw command stream.

---

## 5. Validation Scope Note

Matches 1–5 were used during calibration and serve as the permanent regression suite (`docs/aoe2_correct_replay_data.md`). Out-of-sample accuracy on unseen game builds or custom rule sets should be evaluated separately as new replays are added to the dashboard database.
