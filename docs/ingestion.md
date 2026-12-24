# Import workflow

The desktop and both CLI commands use the [shared import service](../src/aoe2_replay/application/ingestion.py).
For installation and command examples see the [quick start](../README.md).

## Local files

1. Open the managed library and drag local `.aoe2record` files onto the
   window or use **Import files**. The [desktop import queue](../src/aoe2_replay/desktop/import_queue.py)
   runs separately from dashboard queries. Cancelling pending files leaves the
   active transaction to finish.
2. The service decodes once, checks an expected GUID for downloads and verifies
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

## World’s Edge collection

The [collector](../src/aoe2_replay/sources/worlds_edge.py) runs through
`aoe2-replay-fetch` and the desktop **Collect profiles** controls. Enter external
World’s Edge profile IDs separated by spaces or commas, choose a match mode,
and set the successful import limit per profile. **Any match** includes unranked
modes and every player count. The optional **Persistent** mode
uses AoE2 Companion's paginated match listing and continues across pages until
the requested number of new imports succeeds or available pages are exhausted.
It uses the configured request delay (1.5 seconds by default), stops after 50 pages, and stops on a page
without unseen match IDs. A match with no GUID in listing metadata is imported
using the shared loader's replay-derived GUID and database duplicate check; no
independent match-ID-to-GUID comparison is available for those historical
Companion entries. When an expected GUID is supplied by the official history
source, the ingestion service still verifies it. Collection runs in a background
thread and writes through the same ingestion service. Progress reports completed
profiles and import, skip and failure counts. Cancellation takes effect between
matches; an active network request or replay import is allowed to finish. Each
completed import refreshes the database view when that managed library is open.
Per-match outcomes and history-fetch errors remain visible in the results list.

- Use the external profile ID (`players.aoe_user_id`). The dropdown currently
  stores the local SQLite key `players.id`. A requested profile selects the
  replay perspective for download. The collector saves all human players.
- Deduplicate positive profile IDs. Defaults are ranked 1v1, up to 50 successful
  imports per profile and a 1.5-second delay. “All” covers ranked modes. The
  loader checks in-game replay duration; API wall-clock duration is not used.
- World's Edge history supplies a replay GUID in match options. Persistent
  Companion listings do not include one. For those matches, the downloaded
  recording's GUID is parsed and used for database duplicate detection, while
  the numeric Companion match ID selects the download. This does not independently
  prove that the returned recording belongs to that numeric match ID. When a
  source provides an expected GUID, the shared ingestion service verifies it.
- The collector retries timeouts, 429 and server errors and reports expired
  404 links separately. It accepts a ZIP containing one recording, gzip or raw
  bytes and uses temporary files. Outcomes are appended to `fetcher.log` beside
  the selected database; the previous log rotates at about 1 MB. The log records
  session starts, history counts, summaries, profile and match IDs, outcomes and
  short reasons. URL text is redacted. A log write warning never changes an
  import result or hides its callback outcome.
  `bad_replays.log` remains the separate anomaly log.
- Normal mode uses World's Edge recent history. Both normal and persistent mode
  fall back to another listed participant's replay POV only after HTTP 404.
  Other download failures stop POV fallback. Persistent mode uses Companion
  pagination (`page`/`per_page`).
  Companion match listing and replay availability are separate. The fetched
  response is bounded at 100 MiB, expanded recordings are bounded at 100 MiB,
  and pagination stops after 50 pages or a repeated/empty page.
- A selected 1v1 run also filters team games and unranked match types. Choose
  **All ranked** to include all ranked modes. The fetcher does not reject games
  from API wall-clock timestamps: those can include pauses and loading and are
  not comparable to the loader's 13-minute in-game replay check. The replay
  loader decides whether a downloaded recording is long enough. The per-profile
  limit counts successful imports, so skips do not use it. Automatic collection
  still needs host restrictions and protection against overlapping profile runs.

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
[loader](../src/aoe2_replay/replay/loader.py) reads the entire file and
requires a final `PostGame` operation consistent with the sync clock. Test whether
a growing local recording exposes usable operations, how truncation affects
decoding and which metrics remain reliable. Keep provisional data in memory
outside historical charts. Only the normal completed import may publish final
metrics. The existing recent-history fetcher supplies no live event stream.
