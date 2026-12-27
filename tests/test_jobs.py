import concurrent.futures
import multiprocessing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from aoe2_replay.storage.reader import Filters
from aoe2_replay.ui.workers.jobs import JobRunner, child_job
from tests.test_db import SCHEMA


class ProcessJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "fixture.db"
        conn = sqlite3.connect(self.path)
        conn.executescript(SCHEMA)
        conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_spawn_process_serializes_and_reads_database_read_only(self):
        before = self.path.read_bytes()
        context = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=context) as pool:
            players = pool.submit(child_job, str(self.path), "players", {}).result(timeout=30)
            matches = pool.submit(
                child_job, str(self.path), "matches", {"filters": Filters(1).__dict__}
            ).result(timeout=30)
        self.assertTrue(players)
        self.assertEqual(len(matches), 5)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsInstance(matches[0]["player"]["name"], str)

    def test_efficiency_batch_values_are_percent_scaled(self):
        result = child_job(
            str(self.path),
            "analytics",
            {
                "filters": vars(Filters(1)),
                "kind": "apm",
                "size": 100,
                "metrics": ["apm_efficiency"],
                "bucket": "apm",
            },
        )
        self.assertEqual(result["series"]["apm_efficiency"][0]["value"], 50.0)

    def test_worker_formats_rows_in_selected_order_after_headless_query(self):
        conn = sqlite3.connect(self.path)
        conn.executemany("INSERT INTO apm VALUES(?,?,?)", [(3, 60, 0.6), (7, 40, 0.5)])
        conn.commit()
        conn.close()
        result = child_job(
            str(self.path),
            "analytics",
            {
                "filters": vars(Filters(1)),
                "kind": "apm",
                "size": 2,
                "metrics": ["apm_median", "apm_efficiency"],
                "bucket": "apm",
            },
        )
        self.assertEqual(
            [row[0]["sort"] for row in result["table_rows"]],
            ["2026-01-05", "2026-01-04", "2026-01-03", "2026-01-02", "2026-01-01"],
        )
        self.assertEqual(result["table_rows"][-1][2]["text"], "Unrated")
        self.assertEqual(result["table_rows"][0][-1], "—")
        self.assertEqual(
            [batch["start_date"] for batch in result["series"]["apm_median"]],
            ["2026-01-01", "2026-01-03"],
        )
        self.assertEqual([batch["n"] for batch in result["series"]["apm_median"]], [2, 1])

    def test_farm_navigation_statistics_are_child_derived(self):
        result = child_job(
            str(self.path),
            "analytics",
            {"filters": Filters(1).__dict__, "kind": "farm", "size": 100, "farm_no": 1},
        )
        self.assertEqual(result["farm_stats"][1], (235000.0, 2))

    def test_queued_obsolete_jobs_are_cancelled_and_only_latest_delivered(self):
        class FakeFuture:
            def __init__(self):
                self.callbacks = []
                self.cancelled = False
                self.value = None

            def cancel(self):
                self.cancelled = True
                return True

            def add_done_callback(self, fn):
                self.callbacks.append(fn)

            def result(self):
                return self.value

            def finish(self, value):
                self.value = value
                [fn(self) for fn in self.callbacks]

        class FakeExecutor:
            def __init__(self):
                self.futures = []

            def submit(self, *args):
                f = FakeFuture()
                self.futures.append(f)
                return f

            def shutdown(self, **kwargs):
                pass

        executor = FakeExecutor()
        runner = JobRunner(executor=executor)
        done = []
        loop = QEventLoop()
        runner.signals.complete.connect(
            lambda channel, generation, result, error: (
                done.append((channel, result, error)),
                loop.quit(),
            )
        )
        runner.submit(self.path, "players", {}, channel="main")
        runner.submit(self.path, "players", {}, channel="main")
        self.assertTrue(executor.futures[0].cancelled)
        executor.futures[0].finish("stale")
        QTimer.singleShot(0, lambda: executor.futures[1].finish("latest"))
        QTimer.singleShot(1000, loop.quit)
        loop.exec()
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0][1], "latest")
        self.assertIsNone(done[0][2])
        runner.close()
