# Import workflow

The desktop and both CLI commands use the [shared import service](../src/aoe2_replay/application/ingestion.py).
For installation and command examples see the [quick start](../README.md).

## Local files

1. Open the managed library and drag local `.aoe2record` files onto the
   window or use **Import files**. The [desktop import queue](../src/aoe2_replay/ui/workers/import_queue.py)
   runs separately from dashboard queries. Cancelling pending files leaves the
   active transaction to finish.
2. The worker passes the library and recording paths to the
   [file import service](../src/aoe2_replay/application/library.py).
   Shared ingestion calls the [parser API](parser/API.md) once to load the file,
   checks an expected GUID for downloads and verifies
   any requested player name before saving. It analyzes and validates every
   human perspective. Incomplete recordings are excluded.
3. [MatchDatabase.save_participants](../src/aoe2_replay/storage/writer.py)
   checks identity under `BEGIN IMMEDIATE`, fills missing participants, skips
   existing ones and replaces metrics only for explicit reanalysis. A write
   failure rolls back the game.
4. Results include the match ID for successful or duplicate imports. The
   dashboard refreshes its read-only queries after commit. The managed library
   is the only destination for desktop imports. Browsing an external file
   leaves it read-only.

To use data from an existing library today, open it with **Browse** or the
desktop `--db` option. An optional adoption workflow using a validated SQLite
backup into a fresh managed file is future work.

## Profile collection

Use `aoe2-replay-fetch --ids 123 456` or the desktop **Collect profiles**
controls. The desktop accepts spaces or commas between external World’s Edge
profile IDs (`players.aoe_user_id`). The player dropdown stores a different
identifier, the local SQLite key `players.id`.

The [fetch command](../src/aoe2_replay/cli/fetch.py) and the
[desktop worker](../src/aoe2_replay/ui/workers/profile_collection.py) both call
the [collection service](../src/aoe2_replay/application/collection/). It runs
each distinct positive profile ID once, in request order. The defaults are
ranked 1v1, up to 50 new imports per profile and 1.5 seconds between requests.
**All ranked** includes all ranked modes. **Any match** includes unranked
games and every player count. Ranked modes share one leaderboard lookup per
batch. **Any match** skips that lookup.

### History and import counts

| Collection mode | Match listing | Games excluded by mode or ranked filters |
| --- | --- | --- |
| Normal | [World’s Edge](../src/aoe2_replay/integrations/worlds_edge/) recent history, newest first | Counted as skipped |
| Persistent | [AoE2 Companion](../src/aoe2_replay/integrations/aoe2_companion/) pages of 50 matches | Filtered without increasing the skip count |

Only newly imported games count toward the target. The service reports a
history outcome for each profile separately from import, skip and error
counts. An empty list, a list of duplicates or an unavailable recording can
all occur during a successful history check. Reaching the target or exhausting
valid history completes the check. A history request failure, cancellation,
a page without any new match IDs or the 50-page safety limit leaves it
incomplete. Earlier commits remain visible if a later page fails.

### Last checked

When a profile's history check completes, the writer saves the completion
time in UTC for the requested external ID. A successful empty check creates
only a `profile_checks` row. Filtered games, duplicate games and individual
replay failures still count as a completed check if history processing
finishes successfully. The collector reports replay failures separately.

A failed or malformed history response, an interrupted check or an unattempted
profile keeps its previous time. Each completed profile commits independently.
If the timestamp write fails, the collector reports the error and keeps any
games already saved. Local imports, reanalysis, opponents and alternate replay
perspectives leave check dates alone. The most recent game played is still
stored in `players.last_seen_at`.

The providers return [match metadata](../src/aoe2_replay/integrations/models.py).
A missing or malformed history list, a nonzero API result code or a row
without a positive integer match ID is an error. The collector builds replay
requests from match and profile IDs. A direct download URL alone is insufficient.

### Download and validation

- Normal mode requires the replay GUID from World’s Edge metadata. Ingestion
  verifies it before saving. Companion listings lack that GUID. The numeric
  match ID selects a download and the recording GUID identifies duplicates.
  This cannot independently prove the recording belongs to the numeric ID.
- The requested profile selects the first recording perspective. Only HTTP
  404 triggers a fallback to another listed participant. The client retries
  timeouts, HTTP 429 and server errors. Downloads and expanded recordings
  are each bounded at 100 MiB. ZIP archives must contain one recording.
  Gzip and raw recordings are also accepted. Downloaded files are temporary.
- The loader applies the 13-minute minimum to in-game replay time. API
  wall-clock timestamps may include loading and pauses. The ingestion service
  validates and saves all human perspectives together.
- Desktop collection runs on a background thread. Progress reports profile
  counts and per-match results. Cancellation takes effect between matches
  or pages and allows active work to finish. A successful import refreshes
  the managed library when it is open.
- `fetcher.log` beside the selected database records session summaries,
  profile and match IDs, outcomes and short reasons. It redacts URLs and
  rotates at about 1 MB. Logging failures must preserve import results and
  callbacks. Replay anomalies go to `bad_replays.log`.

Automatic collection still needs host restrictions and protection against
overlapping profile runs.

## Replay language coverage

Age-up chat extraction currently recognizes English and Russian notifications,
plus Simplified Chinese messages observed in local recordings. Recordings
529902701 and 529905152 contain `升级至封建时代。`, `升级至城堡时代。`, and
`升级至帝王时代。` notifications; the parser maps these to Feudal, Castle,
and Imperial respectively. Taiwanese
Traditional Chinese, Japanese, and Brazilian Portuguese notifications have not
been verified against recordings and are not claimed as supported. Unknown
messages do not create age events; replay tech research evidence remains
available to the analyzers.

## Planned live features

**Automatic post-match analysis** is the initial target. Coalesce folder events,
check size and modification time across scans, then parse a stable snapshot.
Stability alone cannot prove completion. If a file changes during the read or
appears unfinished, wait and retry with a limit. Surface persistent failures
and reconsider the file when it changes. Rescan on restart and use database
identity to handle repeats. Poll recent history with overlap for remote profiles.
Availability depends on the replay becoming downloadable.

**In-progress analysis** requires a separate feasibility test. Today's
[loader](../src/aoe2_replay/parser/loader.py) reads the entire file and
requires a final `PostGame` operation consistent with the sync clock. Test whether
a growing local recording exposes usable operations, how truncation affects
decoding and which metrics remain reliable. Keep provisional data in memory
outside historical charts. Only the normal completed import may publish final
metrics. The existing recent-history fetcher supplies no live event stream.
