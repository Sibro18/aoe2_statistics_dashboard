# Import design

**Proposed behavior** for the [unified application](architecture.md).
The existing file CLI and profile fetcher are the compatibility baseline.

## What users see

| Action | Expected behavior |
| --- | --- |
| Drop one or more local `.aoe2record` files or use **Import files** | Queue every accepted path. Show progress and a reason for each skip or failure. Offer **Open match** on success or a known duplicate, even if current filters hide it. |
| Choose **Collect by profile** | Enter one or more positive profile IDs, mode and limit. Show discovered, downloaded, imported, skipped and failed counts. Provide cancellation and retry of failed items. |
| Enable **Watch folder** or **Follow profiles** | Process newly available completed recordings while the app runs. Display last check, next retry and paused state. |
| Browse an existing external database | Keep it read-only. Clearly identify the managed library and require switching back to it before importing. |

Use one explicit, resolved library path for all jobs in a session. Create a
fresh default library under the user's application data directory. Offer to
adopt existing data by making a consistent SQLite backup into a new managed file
and validating the copy. Never repurpose a browsed file automatically.
Keep CLI `--db` support. Reject incompatible schemas with a clear recovery path.

## Shared import contract

1. Assign a job ID and capture the target library, source, local path, optional
   expected GUID and explicit reanalysis flag. Keep downloaded files alive
   until the worker finishes. Use a bounded queue and per-item cancellation.
2. Load once and check any expected GUID against the decoded identity. Keep
   the loader's hash fallback for local files without a GUID. Analyze every
   human participant and apply the existing validation before a write.
3. Use `MatchDatabase.save_participants` in the writer. It checks identities
   under `BEGIN IMMEDIATE`, fills missing participants, skips existing ones and
   replaces metrics only for explicit reanalysis. Roll back the entire game
   on failure. Retry transient lock contention with a bounded delay.
4. Return a structured result with job ID, library, source, status, reason,
   match UUID and local match ID when available. Resolve the ID by UUID when
   the existing writer returns `None` on a duplicate. Distinguish imported,
   duplicate, unsupported, rejected, failed and cancelled. A watcher can also
   defer unfinished input. The CLI formats results and Qt renders them.
5. After commit, notify the active library's readers. Coalesce bursts, invalidate
   stale query generations and refresh player counts, filter choices and views.
   Preserve the selected player or population, valid filters and sort order.
   The current database-open handler selects a default player, so add a distinct
   refresh path. Ignore stale UI events from another library without redirecting
   their writes. Cancellation stops queued work and lets an active transaction
   finish or roll back. Always report a completed commit accurately.

## World’s Edge collection

Extract the HTTP and archive functions from the [current fetcher](../src/aoe2_replay/sources/worlds_edge.py).
Keep the current policy visible in both interfaces.

- Use the external profile ID (`players.aoe_user_id`). The dropdown currently
  stores SQLite `players.id`. Expose the external field separately and disable
  collection for an unknown profile. A requested profile selects the replay
  perspective for download. Import all human players.
- Deduplicate positive IDs, load ranked mappings once per batch and process
  recent history newest first. Defaults are ranked 1v1, up to 50 successful
  imports per profile and a 1.5-second request delay. “All” currently covers
  ranked modes. Skip known durations below 780 seconds. Keep the loader's own
  duration check. Report gaps when history or replay URLs are unavailable.
- A numeric API match ID locates the download. The replay GUID identifies
  the game. Preserve the metadata GUID requirement and mismatch rejection.
  The current fetcher skips any known UUID before download, even for partial
  rosters. Keep this fast path for normal collection. Provide explicit repair
  via local import or a deliberate refetch that bypasses the precheck.
- Retain bounded retries for timeouts, 429 and server errors. Report an expired
  404 separately. Bound download and expanded sizes, restrict download hosts,
  require a single recording for ZIP, and handle gzip or raw bytes. Stage to a
  generated filename and clean up on all exits. Mock the transport and clock
  in tests. Automated polling must avoid overlapping requests for a profile.

## Two meanings of live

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
