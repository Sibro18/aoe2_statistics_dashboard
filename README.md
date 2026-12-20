# AoE2 Replay Analytics

A read-only desktop dashboard for databases produced by the schema 7 replay parser.

## Setup and run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.main --db /path/to/replays.db
```

The default database is `replays.db` in this directory. Choose another database with Browse. The dashboard never imports or changes replay data. To import the replay collection separately, run the parser (the parser maintains its own environment):

```bash
cd ../aoe2_replay_parser
.venv/bin/python main.py replays/to_analyze/ --all-players --db /absolute/path/to/aoe2_replay_dashboard/replays.db
```

The parser can take a long time on large collections. Re-running it skips already imported games. Its output includes skipped or failed replays; check that output for details. Restart the dashboard or reselect the database after an import to refresh the player list.

Tables follow the selected date order. Charts always group games oldest first and form each metric's chronological batches from matches where that metric is present. Thus batch game counts and `n` both describe the metric cohort; independent APM lines can have different dates and samples. An average farm milestone uses the available farm timings in each game, then the median of those game averages. Repeated research occurrences contribute one per-game median to a batch. For participants with missing team IDs, other participants are treated as potential opponents.

Global filters include mode, known result, and duration bands (`<20`, `20–35` inclusive, and `>35` minutes). Winrate panels use only matches with the metric observed and a known outcome. APM buckets are `<55`, `55–<65`, `65–<75`, and `≥75`; the displayed correlations describe the selected replay sample and do not imply causation. Hover over farm chart points for their full batch date range and sample count.

Choose **All Players (Population)** to benchmark every player perspective in the database. A replay with four participants contributes four observations, each with that participant's own rating, civ, result, metrics, and opponents; teammates are not reported as opponents. Elo ranges include both numeric endpoints. The checked **Include unrated** option keeps `NULL` ratings in filtered match lists and non-Elo analyses; unrated observations cannot enter Elo brackets and are called out in those summaries.

Database reads and farm/APM/research trend calculations run in spawn-safe child processes. The GUI shows a loading state while the latest request runs and ignores stale results after rapid filter or selection changes. Chronological trend batches first exclude matches missing the selected metric, so independent APM lines may use different batch dates and sample counts. Farm winrates use the exact same metric-observed cohort as the corresponding farm timing batches, with unknown outcomes excluded from winrate `n`.

Research timing includes a winrate chart with tie-preserving quartile buckets labeled by their actual timing ranges. Each game contributes one median timing for the selected technology ID, name, and category; quartile winrates include only games with a valid timing and known result. Repeated occurrences are still listed individually in the occurrence table. Timing ranges and sample counts show when ties create uneven or fewer than four buckets.

Research unit composition filters are correlated to the same `match_players.id` perspective used for the research timing. Epoch, unit, and rank must match together in one `epoch_top_units` row. Unit choices follow the active global filters, epoch, and rank; technology choices and all research charts/tables then use the selected unit cohort. `Any Unit` leaves the unit name unconstrained while still applying selected epoch and rank.

Run tests with `QT_QPA_PLATFORM=offscreen .venv/bin/python -m compileall -f -q app tests && QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests`.
