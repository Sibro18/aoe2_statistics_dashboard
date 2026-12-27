"""Background adapter from shared profile collection to Qt signals."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal

from aoe2_replay.application.collection import collect_profiles, parse_profile_ids, sanitize_reason


class ProfileCollector(QObject):
    progress = Signal(int, int, int, int, int)
    detail = Signal(str)
    committed = Signal(str)
    check_saved = Signal(str)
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
        profile_ids = parse_profile_ids(ids)
        if not profile_ids:
            raise ValueError("Enter at least one numeric World's Edge profile ID")
        if limit < 1:
            raise ValueError("Limit must be positive")
        self._cancel.clear()

        def report(profile_id, match, status, reason):
            if self._closed:
                return
            self.detail.emit(
                f"Profile {profile_id} {match}: {status}" + (f" — {reason}" if reason else "")
            )
            if status == "imported":
                self.committed.emit(str(database))

        def progress(index, count, profile):
            if not self._closed:
                self.progress.emit(index, count, profile.imported, profile.skipped, profile.errors)
                if profile.check_saved:
                    self.check_saved.emit(str(database))

        def run():
            try:
                result = collect_profiles(
                    profile_ids, database, mode=mode, limit=limit, persistent=persistent,
                    delay=1.5, should_continue=lambda: not self._cancel.is_set(),
                    on_result=report, on_progress=progress,
                )
                totals = {
                    "imported": result.imported,
                    "skipped": result.skipped,
                    "errors": result.errors,
                    "cancelled": result.cancelled,
                    "shortfall": result.shortfall,
                    "history_outcomes": [
                        (profile.profile_id, profile.history.status, profile.history.detail)
                        for profile in result.profiles
                    ],
                    "profiles": [
                        {"profile_id": profile.profile_id, "history": profile.history.status,
                         "last_checked_at": profile.last_checked_at,
                         "check_saved": profile.check_saved}
                        for profile in result.profiles
                    ],
                    "warnings": result.warnings,
                    "failure": result.failure,
                    "stop_reasons": [
                        (profile.profile_id,
                         "page_error" if profile.history.status in {"failed", "malformed"}
                         and persistent else profile.history.status)
                        for profile in result.profiles
                        if profile.history.status not in {"target_met", "completed"}
                    ],
                }
                self._thread = None
                if not self._closed:
                    for warning in result.warnings:
                        self.detail.emit(warning)
                    self.finished.emit(str(database), totals)
            except Exception as exc:
                self._thread = None
                if not self._closed:
                    self.finished.emit(
                        str(database),
                        {"imported": 0, "skipped": 0, "errors": 1, "cancelled": False,
                         "shortfall": 0, "failure": sanitize_reason(exc)},
                    )

        self._thread = threading.Thread(target=run, name="profile-collection", daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel.set()

    def close(self):
        self._closed = True
        self.cancel()
