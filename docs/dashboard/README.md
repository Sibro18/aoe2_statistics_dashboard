# Dashboard guide

See the [quick start](../../README.md) for installation and launch commands.
[The original dashboard specification](Technical_specification.md) describes
the standalone viewer and its chart requirements.

## Reading the results

Select a player to see **Last checked** in local time with the time zone.
This is the last successful profile history check. **Unknown** means there
is no saved check time, including when browsing a Schema 7 library. The field
is hidden for **All Players (Population)**. Open the import and profile tools
to see collection results for individual IDs, including those with no games.
An empty check does not add a player to the list.

The **Games** view lists the current filtered games with date, player, rating,
duration, map, result, median eAPM and opponent rating. Team games show the
average Elo of recorded human participants on each identified side; unknown
membership or rating keeps that average unknown, and unrecorded participants
are not inferred. Select a row and choose **Open game summary** to
compare its full roster. When Games opens with All Players selected, the player
with the most stored games is selected automatically (ties follow the player
name order).

The **Game Summary** view displays four tables for the recorded roster: research clicks and finishes, farm placement
estimates, requested unit names by age/rank, and APM values. For timed and APM
metrics, a hover note shows the metric value minus the median across rated
player-games whose replay-derived starting Elo is within ±300 inclusive of that
player's Elo. The selected game is included when rated. Repeated research
events are reduced to one median per player-game; each displayed sample count
counts only known observations. Unrated players and missing values have no
comparison. Replay-derived Elo can differ from an external site's current
rating, so it is shown as the cohort key, not asserted as verified pre-match Elo.
  Unit rows show requested queue amount rankings already stored by the parser;
they do not count units actually produced or surviving.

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
- [Dashboard queries](../../src/aoe2_replay/application/queries/) open
  [read-only connections](../../src/aoe2_replay/storage/reader.py).
  When you switch filters or libraries, [background jobs](../../src/aoe2_replay/ui/workers/jobs.py)
  discard superseded results. [Ingestion](../ingestion.md) owns database writes.
