"""Focused tests for background profile collection and safe refresh behavior."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from aoe2_replay.desktop.profile_collection import ProfileCollector
from aoe2_replay.desktop.main import MainWindow
from aoe2_replay.sources.worlds_edge import fetch_for_player


class ProfileCollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, event):
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if event.is_set() else None)
        timer.start(10)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertTrue(event.is_set())

    def test_collector_any_mode_skips_ranked_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            collector.finished.connect(lambda *_: done.set())
            with patch("aoe2_replay.desktop.profile_collection.get_ranked_match_types",
                       side_effect=AssertionError("unneeded")), \
                 patch("aoe2_replay.desktop.profile_collection.MatchDatabase"), \
                 patch("aoe2_replay.desktop.profile_collection.fetch_for_player",
                       return_value={"imported": 0, "skipped": 0, "errors": 0}) as fetch:
                collector.start(Path(tmp) / "library.db", ["123"], mode="any")
                self.wait(done)
            self.assertEqual(fetch.call_args.kwargs["mode"], "any")

    def test_collector_reports_progress_failures_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            progress = []
            details = []
            commits = []
            result = []
            persistent_seen = []
            collector.progress.connect(lambda *args: progress.append(args))
            collector.detail.connect(details.append)
            collector.committed.connect(commits.append)
            collector.finished.connect(lambda db, stats: (result.append(stats), done.set()))

            def fake_fetch(pid, db, **kwargs):
                persistent_seen.append(kwargs["persistent"])
                kwargs["on_result"](pid, "match 10", "error", "expired link")
                kwargs["on_result"](pid, "match 11", "imported", "")
                kwargs["should_continue"]()  # Cancellation is observed on the next loop turn.
                return {"imported": 1, "skipped": 0, "errors": 1}

            with patch("aoe2_replay.desktop.profile_collection.get_ranked_match_types", return_value={1}), \
                 patch("aoe2_replay.desktop.profile_collection.MatchDatabase"), \
                 patch("aoe2_replay.desktop.profile_collection.fetch_for_player", side_effect=fake_fetch):
                collector.start(Path(tmp) / "library.db", ["123", "456"], persistent=True)
                self.wait(done)
            self.assertEqual(len(progress), 2)
            self.assertEqual(result[0]["errors"], 2)
            self.assertTrue(any("expired link" in text for text in details))
            self.assertEqual(len(commits), 2)
            self.assertEqual(persistent_seen, [True, True])

    def test_collector_cancelled_before_next_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            results = []
            collector.finished.connect(lambda db, stats: (results.append(stats), done.set()))
            entered = threading.Event()

            def fake_fetch(pid, db, **kwargs):
                entered.set()
                collector.cancel()
                return {"imported": 0, "skipped": 0, "errors": 0}

            with patch("aoe2_replay.desktop.profile_collection.get_ranked_match_types", return_value={1}), \
                 patch("aoe2_replay.desktop.profile_collection.MatchDatabase"), \
                 patch("aoe2_replay.desktop.profile_collection.fetch_for_player", side_effect=fake_fetch):
                collector.start(Path(tmp) / "library.db", ["123", "456"])
                self.wait(done)
            self.assertEqual(entered.is_set(), True)
            self.assertTrue(results[0]["cancelled"])

    def test_switch_pending_does_not_reopen_collected_database(self):
        window = MainWindow.__new__(MainWindow)
        window.managed_session = True
        window.pending_path = Path("/tmp/next.db")
        window.path = Path("/tmp/library.db")
        window.profile_button = type("Button", (), {"setEnabled": lambda *args: None})()
        window.profile_cancel_button = type("Button", (), {"setEnabled": lambda *args: None})()
        window.open_db = lambda path: self.fail("must not override pending switch")
        window.status = type("Status", (), {"setText": lambda *args: None})()
        MainWindow.profile_finished(window, "/tmp/library.db", {"imported": 1, "skipped": 0,
                                    "errors": 0, "cancelled": False})

    def test_fetch_honors_cancel_between_matches(self):
        matches = [{"id": 1}, {"id": 2}]
        calls = []
        keep_going = iter([True, False])
        with patch("aoe2_replay.sources.worlds_edge.get_ranked_match_types", return_value={1}), \
             patch("aoe2_replay.sources.worlds_edge.request_bytes", return_value=b'{"matches": []}'):
            # Stop before touching match details; this verifies loop cancellation directly.
            with patch("aoe2_replay.sources.worlds_edge.get_matches", return_value=matches):
                stats = fetch_for_player(3, object(), ranked_match_types={1},
                                         should_continue=lambda: next(keep_going),
                                         on_result=lambda *args: calls.append(args))
        self.assertEqual(stats.get("cancelled"), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "match 1")

    def test_history_failure_is_reported_to_callback(self):
        reports = []
        with patch("aoe2_replay.sources.worlds_edge.request_bytes", side_effect=TimeoutError("history timeout")):
            stats = fetch_for_player(3, object(), ranked_match_types={1},
                                     on_result=lambda *args: reports.append(args))
        self.assertEqual(stats["errors"], 1)
        self.assertEqual(reports[0][1:], ("match history", "error", "history timeout"))
