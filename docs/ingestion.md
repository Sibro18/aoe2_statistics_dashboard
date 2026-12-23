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

The [collector](../src/aoe2_replay/sources/worlds_edge.py) currently runs through
`aoe2-replay-fetch`. Desktop profile controls are planned.

- Use the external profile ID (`players.aoe_user_id`). The dropdown currently
  stores the local SQLite key `players.id`. A requested profile selects the
  replay perspective for download. The collector saves all human players.
- Deduplicate positive IDs, load ranked mappings once per batch and process
  recent history newest first. Defaults are ranked 1v1, up to 50 successful
  imports per profile and a 1.5-second request delay. “All” currently covers
  ranked modes. Skip known durations below 780 seconds. Keep the loader's own
  duration check. Report gaps when history or replay URLs are unavailable.
- A numeric API match ID locates the download. The replay GUID identifies
  the game. Preserve the metadata GUID requirement and mismatch rejection.
  The current fetcher skips any known UUID before download, even for partial
  rosters. Keep this fast path for normal collection. Repair missing participants
  via local import. A deliberate remote refetch is a possible extension.
- The collector retries timeouts, 429 and server errors and reports expired
  404 links separately. It accepts a ZIP containing one recording, gzip or raw
  bytes and uses temporary files. Before enabling automatic collection, add
  download and expansion limits, constrain download hosts and prevent
  overlapping requests for a profile.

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
