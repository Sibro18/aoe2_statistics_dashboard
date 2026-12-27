"""Focused tests for background profile collection and safe refresh behavior."""

import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from aoe2_replay.ui.workers.profile_collection import ProfileCollector
from aoe2_replay.ui.features.dashboard.window import MainWindow
from aoe2_replay.integrations.models import RemoteMatch
from aoe2_replay.application.collection import (
    CollectionResult, HistoryOutcome, ProfileResult, collect_profiles,
)
from aoe2_replay.application.ingestion import ImportResult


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

    def test_last_checked_format_requires_aware_timestamp(self):
        self.assertEqual(MainWindow.format_last_checked(None), "Unknown")
        self.assertEqual(MainWindow.format_last_checked("not-a-date"), "Unknown")
        self.assertEqual(MainWindow.format_last_checked("2026-01-01T00:00:00"), "Unknown")
        self.assertNotEqual(
            MainWindow.format_last_checked("2026-01-01T00:00:00Z"), "Unknown"
        )

    def test_collector_separates_check_saved_from_game_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            checked, committed = [], []
            collector.check_saved.connect(checked.append)
            collector.committed.connect(committed.append)

            def fake_collect(ids, database, **kwargs):
                kwargs["on_progress"](
                    1, 1, ProfileResult(
                        ids[0], history=HistoryOutcome("completed", True),
                        last_checked_at="2026-01-01T00:00:00Z", check_saved=True,
                    )
                )
                return CollectionResult(
                    profiles=[ProfileResult(
                        ids[0], history=HistoryOutcome("completed", True),
                        last_checked_at="2026-01-01T00:00:00Z", check_saved=True,
                    )]
                )

            collector.finished.connect(lambda *_: done.set())
            with patch("aoe2_replay.ui.workers.profile_collection.collect_profiles",
                       side_effect=fake_collect):
                collector.start(Path(tmp) / "library.db", [55], mode="any")
                self.wait(done)
            self.assertEqual(len(checked), 1)
            self.assertEqual(committed, [])

    def test_collector_any_mode_skips_ranked_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            collector.finished.connect(lambda *_: done.set())
            with patch("aoe2_replay.ui.workers.profile_collection.collect_profiles",
                       return_value=CollectionResult()) as fetch:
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

            def fake_collect(ids, database, **kwargs):
                persistent_seen.append(kwargs["persistent"])
                for pid in ids:
                    kwargs["on_result"](pid, "match 10", "error", "expired link")
                    kwargs["on_result"](pid, "match 11", "imported", "")
                for index, profile_id in enumerate(ids, 1):
                    kwargs["on_progress"](index, len(ids), ProfileResult(profile_id, imported=1, errors=1))
                return CollectionResult(
                    profiles=[ProfileResult(pid, imported=1, errors=1,
                                            history=HistoryOutcome("completed", True)) for pid in ids],
                    imported=2, errors=2,
                )

            with patch("aoe2_replay.ui.workers.profile_collection.collect_profiles", side_effect=fake_collect):
                collector.start(Path(tmp) / "library.db", ["123", "456"], persistent=True)
                self.wait(done)
            self.assertEqual(len(progress), 2)
            self.assertEqual(result[0]["errors"], 2)
            self.assertTrue(any("expired link" in text for text in details))
            self.assertEqual(len(commits), 2)
            self.assertEqual(persistent_seen, [True])

    def test_collector_cancelled_before_next_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            collector = ProfileCollector()
            done = threading.Event()
            results = []
            collector.finished.connect(lambda db, stats: (results.append(stats), done.set()))
            entered = threading.Event()

            def fake_collect(ids, database, **kwargs):
                entered.set()
                collector.cancel()
                return CollectionResult(
                    profiles=[ProfileResult(ids[0], history=HistoryOutcome("cancelled", False)),
                              ProfileResult(ids[1], history=HistoryOutcome("unattempted", False))],
                    cancelled=True,
                )

            with patch("aoe2_replay.ui.workers.profile_collection.collect_profiles", side_effect=fake_collect):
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

    def test_collection_results_show_date_only_for_active_library_and_all_players_hides_label(self):
        class Fake:
            def __init__(self):
                self.items = []
                self.visible = True
            def setEnabled(self, value): pass
            def setText(self, value): self.items.append(value)
            def addItem(self, value): self.items.append(value)
            def setCurrentIndex(self, value): pass
            def setVisible(self, value): self.visible = value
            def clear(self): self.items.clear()

        window = MainWindow.__new__(MainWindow)
        window.managed_session = True
        window.path = Path("/tmp/active.db")
        window.pending_path = None
        window.profile_button = Fake()
        window.profile_cancel_button = Fake()
        window.import_results = Fake()
        window.status = Fake()
        window.profile_detail = lambda value: window.import_results.addItem(value)
        window.open_db = lambda path: None
        date = "2026-01-02T03:04:00.000000Z"
        totals = {"imported": 0, "skipped": 0, "errors": 0, "cancelled": False,
                  "profiles": [{"profile_id": 88, "last_checked_at": date}]}
        MainWindow.profile_finished(window, "/tmp/active.db", totals)
        self.assertTrue(any("Profile 88 Last checked:" in item for item in window.import_results.items))
        window.import_results.items.clear()
        MainWindow.profile_finished(window, "/tmp/other.db", totals)
        self.assertEqual(window.import_results.items, [])

        window.player_rows = []
        window.player = type("Player", (), {"currentData": lambda self: -1})()
        window.last_checked = Fake()
        window.pending_path = None
        window.queue_filter_request = lambda *_: None
        MainWindow.player_changed(window)
        self.assertFalse(window.last_checked.visible)

    def test_fetch_honors_cancel_between_matches(self):
        matches = [
            RemoteMatch("worlds_edge", mid, (3, 4), str(uuid4()), "1v1", 1, (3, 4))
            for mid in (1, 2)
        ]
        calls = []
        keep_going = {"value": True}
        with tempfile.TemporaryDirectory() as tmp, \
             patch("aoe2_replay.application.collection.ranked_match_types", return_value={1}), \
             patch("aoe2_replay.application.collection.fetch_history", return_value=matches), \
             patch("aoe2_replay.application.collection.http.request_bytes", return_value=b"record"), \
             patch("aoe2_replay.application.collection.import_replay",
                   return_value=ImportResult("imported")):
            def on_result(*args):
                calls.append(args)
                keep_going["value"] = False
            result = collect_profiles([3], Path(tmp) / "x.db",
                                      should_continue=lambda: keep_going["value"],
                                      on_result=on_result, delay=0)
        self.assertTrue(result.cancelled)
        self.assertEqual(len(calls), 1)

    def test_history_failure_is_reported_to_callback(self):
        reports = []
        with tempfile.TemporaryDirectory() as tmp, \
             patch("aoe2_replay.application.collection.ranked_match_types", return_value={1}), \
             patch("aoe2_replay.integrations.http.request_bytes", side_effect=TimeoutError("history timeout")):
            result = collect_profiles([3], Path(tmp) / "x.db",
                                      on_result=lambda *args: reports.append(args), delay=0)
        self.assertEqual(result.errors, 1)
        self.assertEqual(reports[0][1:], ("match history", "error", "history timeout"))

    def test_cli_and_desktop_share_multi_profile_collection_outcomes(self):
        import json
        import urllib.parse

        from aoe2_replay.parser.models import Analysis, Apm, PlayerInfo, ReplayData
        from aoe2_replay.cli.fetch import main as fetch_main
        from aoe2_replay.storage.reader import Database

        guid = str(uuid4())
        players = [
            PlayerInfo("One", 1, 1, "Britons", 202, 1200, True),
            PlayerInfo("Two", 2, 2, "Franks", 303, 1210, False),
        ]
        perspectives = [
            ReplayData(guid, "download.aoe2record", "2026-01-02T03:04:05+00:00",
                       900000, player, [], all_players=players)
            for player in players
        ]

        def fake_request(url, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if "profile_ids" in query:
                profile_id = int(query["profile_ids"][0].strip("[]"))
                if profile_id == 101:
                    raise TimeoutError("history unavailable")
                match = {"id": 50, "match_uuid": guid,
                         "matchhistoryreportresults": [{"profile_id": profile_id}],
                         "matchurls": [{"profile_id": profile_id, "url": "https://example.test/replay"}]}
                return json.dumps({"matchHistoryStats": [match]}).encode()
            return b"mock recording"

        def player_count(path):
            with closing(Database(path)) as reader:
                return len(reader.players())

        outcomes = []
        with tempfile.TemporaryDirectory() as tmp:
            for client in ("cli", "desktop"):
                database = Path(tmp) / f"{client}.db"
                committed_counts = []
                with (
                    patch("aoe2_replay.integrations.http.request_bytes", side_effect=fake_request),
                    patch("aoe2_replay.application.ingestion.load_replay", return_value=perspectives),
                    patch("aoe2_replay.application.ingestion.analyze", return_value=Analysis(Apm(apm_median=35))),
                ):
                    if client == "cli":
                        cli_output = StringIO()
                        with redirect_stdout(cli_output):
                            code = fetch_main(["--ids", "101", "202", "303", "--mode", "any",
                                               "--delay", "0", "--db", str(database)])
                        self.assertEqual(code, 1)
                        self.assertIn("Summary: Imported 1, Skipped 1, Errors 1", cli_output.getvalue())
                    else:
                        collector = ProfileCollector()
                        finished = threading.Event()
                        totals = []
                        collector.committed.connect(
                            lambda path: committed_counts.append(player_count(path))
                        )
                        collector.finished.connect(lambda _, result: (totals.append(result), finished.set()))
                        collector.start(database, ["101", "202", "303"], mode="any")
                        self.wait(finished)
                        self.assertEqual(committed_counts, [2])
                        self.assertEqual(
                            {key: totals[0][key] for key in ("imported", "skipped", "errors")},
                            {"imported": 1, "skipped": 1, "errors": 1},
                        )

                reader = Database(database)
                try:
                    rows = reader.players()
                    outcomes.append((len(rows), len(reader.conn.execute("SELECT id FROM matches").fetchall())))
                    if client == "cli":
                        self.assertEqual(rows[0]["games"], 1)
                finally:
                    reader.close()
            self.assertEqual(outcomes, [(2, 1), (2, 1)])
