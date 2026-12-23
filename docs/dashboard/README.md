# Dashboard guide

See the [quick start](../../README.md) for installation and launch commands.
[The original dashboard specification](Technical_specification.md) describes
the standalone viewer and its chart requirements.

## Reading the results

- Select a player or **All Players (Population)**. A population observation is one
  player in one game. A four-player match contributes four perspectives. Unit
  and research filters refer to the same participant. Unknown outcomes stay
  out of win rates and missing Elo stays out of Elo brackets.
- Filter by map, civilization, opponents, mode, result, duration and Elo. Both
  Elo boundaries are inclusive. **Include unrated** keeps missing Elo in match
  lists and summaries where a numeric rating is unnecessary.
- Tables follow the selected order. [Trend calculations](../../src/aoe2_replay/analytics/analytics.py)
  group games oldest first after dropping missing observations for each metric.
  Different series can span different dates. Hover over points for sample sizes.
- Farm milestones use available command timings. An average milestone first
  takes the average within each game and then the median across the batch.
  Research timing uses one median per game for a repeated technology. Ties
  can produce fewer than four timing buckets in the win-rate chart.
- [Read queries](../../src/aoe2_replay/storage/reader.py) use read-only connections.
  [Background jobs](../../src/aoe2_replay/desktop/jobs.py) discard superseded
  requests. [Ingestion](../ingestion.md) owns database writes.
