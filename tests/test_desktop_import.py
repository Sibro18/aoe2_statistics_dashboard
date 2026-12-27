"""Offscreen coverage for managed replay imports and their result summaries."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from aoe2_replay.ui.workers.import_queue import ImportQueue
from aoe2_replay.ui.features.dashboard.window import MainWindow
from tests.test_db import SCHEMA


class FakeExecutor:
    def __init__(self):
        self.submitted = []
        self.closed = False

    def submit(self, fn, *args):
        future = Future()
        self.submitted.append((fn, args, future))
        return future

    def shutdown(self, **kwargs):
        self.closed = True


class DesktopImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_window(self, window):
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: loop.quit() if not window.pending_jobs else None)
        timer.start()
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        timer.stop()

    def create_db(self, path):
        conn = sqlite3.connect(path)
        conn.executescript(SCHEMA)
        conn.close()

    def test_drag_and_drop_enqueues_only_replay_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "managed.db"
            self.create_db(db)
            replay = Path(tmp) / "sample.aoe2record"
            replay.write_bytes(b"mock replay")
            ignored = Path(tmp) / "notes.txt"
            ignored.write_text("not a replay", encoding="utf-8")
            with patch("aoe2_replay.ui.features.dashboard.window.DEFAULT_DB", db):
                window = MainWindow(db, managed=True)
            window.show()
            self.wait_window(window)

            fake = FakeExecutor()
            window.import_queue.executor.shutdown(wait=False, cancel_futures=True)
            window.import_queue.executor = fake
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(replay)), QUrl.fromLocalFile(str(ignored))])
            event = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            window.dropEvent(event)

            self.assertTrue(event.isAccepted())
            self.assertEqual(len(fake.submitted), 1)
            self.assertEqual(fake.submitted[0][1][1], str(replay.resolve()))
            self.assertTrue(window.cancel_import_button.isEnabled())
            window.close()
            self.assertTrue(fake.closed)

    def test_explicit_database_is_read_only_until_managed_switch_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / "external.db"
            self.create_db(external)
            with patch(
                "aoe2_replay.ui.features.dashboard.window.DEFAULT_DB", Path(tmp) / "managed.db"
            ):
                window = MainWindow(external, managed=False)
            window.show()
            self.wait_window(window)
            self.assertFalse(window.managed_session)
            self.assertFalse(window.import_button.isEnabled())

            # A failed browse keeps the current database and its mode.
            previous = window.path
            window.open_db(Path(tmp) / "missing.db", managed=False)
            self.wait_window(window)
            self.assertEqual(window.path, previous)
            self.assertFalse(window.managed_session)

            window.open_managed_library()
            self.wait_window(window)
            self.assertEqual(window.path, window.managed_path)
            self.assertTrue(window.managed_session)
            self.assertEqual(window.mode_label.text(), "Managed library")
            self.assertTrue(window.import_button.isEnabled())
            window.close()

    def test_success_and_duplicate_refresh_once_after_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "managed.db"
            self.create_db(db)
            with patch("aoe2_replay.ui.features.dashboard.window.DEFAULT_DB", db):
                window = MainWindow(db, managed=True)
            self.wait_window(window)
            calls = []
            original_open = window.open_db

            def tracked(path, **kwargs):
                calls.append((Path(path), kwargs))
                return original_open(path, **kwargs)

            window.open_db = tracked
            window.import_item_done(
                str(db),
                "/tmp/one.aoe2record",
                {"status": "imported", "match_id": 9, "match_uuid": "g", "summary": {}},
            )
            window.import_item_done(
                str(db),
                "/tmp/one.aoe2record",
                {"status": "duplicate", "match_id": 9, "match_uuid": "g", "summary": {}},
            )
            self.assertEqual(calls, [])
            window.import_finished()
            self.assertEqual(len(calls), 1)
            self.assertEqual(window.import_results.count(), 2)
            self.assertIn("duplicate", window.import_results.currentText())
            window.close()

    def test_queue_cancel_pending_and_duplicate_result_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = ImportQueue(Path(tmp) / "managed.db")
            fake = FakeExecutor()
            queue.executor.shutdown(wait=False, cancel_futures=True)
            queue.executor = fake
            outcomes = []
            completed = []
            queue.item_done.connect(lambda library, path, result: outcomes.append((path, result)))
            queue.batch_done.connect(lambda: completed.append(True))
            queue.enqueue(["/tmp/first.aoe2record", "/tmp/second.aoe2record"])
            self.assertEqual(len(fake.submitted), 1)
            self.assertEqual(len(queue.pending), 1)
            queue.cancel_pending()
            self.assertEqual(len(queue.pending), 0)

            done = Future()
            done.set_result(
                {
                    "status": "duplicate",
                    "match_id": 17,
                    "match_uuid": "g",
                    "summary": {"map_name": "Arabia"},
                }
            )
            queue._future_done.emit("/tmp/first.aoe2record", done)
            self.app.processEvents()
            self.assertEqual(outcomes[0][1]["status"], "duplicate")
            self.assertEqual(outcomes[0][1]["match_id"], 17)
            self.assertTrue(completed)
            queue.close()
            self.assertTrue(fake.closed)
            queue._future_done.emit("/tmp/late.aoe2record", done)
            self.app.processEvents()
            self.assertEqual(len(outcomes), 1)

    def test_newest_import_summary_is_selected_and_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "managed.db"
            self.create_db(db)
            with patch("aoe2_replay.ui.features.dashboard.window.DEFAULT_DB", db):
                window = MainWindow(db, managed=True)
            self.wait_window(window)
            summary = {
                "played_at": "2026-01-02T03:04:05Z",
                "map_name": "Arabia",
                "duration_ms": 900000,
                "roster": [
                    {
                        "current_name": "<Player>",
                        "civ_name": "Britons",
                        "winner": 1,
                        "apm_median": 40,
                        "first_farm_ms": 120000,
                    }
                ],
            }
            window.log_import(
                "new.aoe2record",
                {"status": "imported", "match_id": 4, "match_uuid": "g", "summary": summary},
            )
            self.assertEqual(window.import_results.currentData(), 0)
            with patch("aoe2_replay.ui.features.dashboard.imports.QMessageBox") as message_box:
                window.open_imported_match()
            box = message_box.return_value
            self.assertEqual(
                box.setTextFormat.call_args.args[0], box.setTextFormat.call_args.args[0].PlainText
            )
            self.assertIn("Player", box.setText.call_args.args[0])
            self.assertIn("Arabia", box.setText.call_args.args[0])
            window.close()


if __name__ == "__main__":
    unittest.main()
