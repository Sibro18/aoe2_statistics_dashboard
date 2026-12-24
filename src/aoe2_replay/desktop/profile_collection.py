"""Background orchestration for World's Edge profile collection."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QThread, Signal

from aoe2_replay.sources.worlds_edge import (
    fetch_for_player, get_ranked_match_types, parse_ids, safe_log_fetch_event,
    sanitize_fetch_reason,
)
from aoe2_replay.storage.writer import MatchDatabase


class ProfileCollector(QObject):
    progress = Signal(int, int, int, int, int)
    detail = Signal(str)
    committed = Signal(str)
    finished = Signal(str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread = None
        self._cancel = threading.Event()
        self._closed = False

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, database, ids, *, mode="1v1", limit=50, persistent=False):
        if self.running:
            raise RuntimeError("Profile collection is already running")
        profile_ids = parse_ids(ids)
        if not profile_ids:
            raise ValueError("Enter at least one numeric World's Edge profile ID")
        if limit < 1:
            raise ValueError("Limit must be positive")
        self._cancel.clear()

        def run():
            totals = {"imported": 0, "skipped": 0, "errors": 0, "cancelled": False,
                      "shortfall": 0, "stop_reasons": []}
            safe_log_fetch_event(database, f"desktop-session-start profiles={len(profile_ids)} mode={mode} limit={limit}")
            try:
                ranked = set() if mode == "any" else get_ranked_match_types(delay=1.5)
                for index, profile_id in enumerate(profile_ids, 1):
                    if self._cancel.is_set():
                        totals["cancelled"] = True
                        break
                    db = MatchDatabase(database)
                    stats = fetch_for_player(profile_id, db, limit=limit, mode=mode, persistent=persistent,
                                             ranked_match_types=ranked,
                                             should_continue=lambda: not self._cancel.is_set(),
                                             on_result=lambda pid, match, status, reason:
                                             self._emit_result(database, pid, match, status, reason))
                    for key in ("imported", "skipped", "errors"):
                        totals[key] += stats[key]
                    totals["shortfall"] += stats.get("shortfall", 0)
                    if stats.get("stop_reason"):
                        totals["stop_reasons"].append((profile_id, stats["stop_reason"]))
                    if not self._closed:
                        self.progress.emit(index, len(profile_ids), stats["imported"],
                                           stats["skipped"], stats["errors"])
                    if stats.get("cancelled"):
                        totals["cancelled"] = True
                        break
                self._thread = None
                safe_log_fetch_event(database, f"desktop-session-summary imported={totals['imported']} skipped={totals['skipped']} errors={totals['errors']} cancelled={int(totals['cancelled'])}")
                if not self._closed:
                    self.finished.emit(str(database), totals)
            except Exception as exc:
                totals["errors"] += 1
                safe_log_fetch_event(database, f"desktop-metadata-or-worker-error reason={sanitize_fetch_reason(exc)}")
                safe_log_fetch_event(database, f"desktop-session-summary imported={totals['imported']} skipped={totals['skipped']} errors={totals['errors']}")
                self._thread = None
                if not self._closed:
                    self.finished.emit(str(database), {**totals, "failure": sanitize_fetch_reason(exc)})

        self._thread = threading.Thread(target=run, name="profile-collection", daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel.set()

    def close(self):
        self._closed = True
        self.cancel()

    def _emit_result(self, database, profile_id, match, status, reason):
        if not self._closed:
            self.detail.emit(f"Profile {profile_id} {match}: {status}"
                             + (f" — {reason}" if reason else ""))
            if status == "imported":
                self.committed.emit(str(database))
