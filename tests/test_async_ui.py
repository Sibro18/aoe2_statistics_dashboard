import sqlite3
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from app.main import MainWindow
from tests.test_db import SCHEMA

EMPTY_SCHEMA='''PRAGMA user_version=7; CREATE TABLE players(id INTEGER PRIMARY KEY,current_name TEXT); CREATE TABLE match_players(id INTEGER PRIMARY KEY,player_id INTEGER);'''

class AsyncUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def wait(self,window):
        loop=QEventLoop(); timer=QTimer(); timer.setInterval(30); timer.timeout.connect(lambda:loop.quit() if not window.pending_jobs and not window.filter_timer.isActive() else None); timer.start(); QTimer.singleShot(30000,loop.quit); loop.exec(); timer.stop()
    def test_spawn_filter_sort_switch_and_empty_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fixture.db'; conn=sqlite3.connect(path); conn.executescript(SCHEMA); conn.close()
            empty=Path(folder)/'empty.db'; conn=sqlite3.connect(empty); conn.executescript(EMPTY_SCHEMA); conn.close()
            window=MainWindow(path); window.show(); self.wait(window)
            self.assertGreater(window.player.count(),0); self.assertIn('5 /',window.count.text()); self.assertFalse(window.pending_jobs)
            newest=window.apm.table.item(0,0).text(); window.sort.setCurrentIndex(1); self.wait(window)
            oldest=window.apm.table.item(0,0).text(); self.assertLessEqual(oldest,newest)
            calls=[]; original_submit=window.jobs.submit
            def tracked(path,operation,payload,channel='main'):
                if operation=='matches':calls.append(1)
                return original_submit(path,operation,payload,channel)
            window.jobs.submit=tracked
            window.mode.setCurrentIndex(1); window.result.setCurrentIndex(1); window.duration.setCurrentIndex(1); self.wait(window)
            self.assertEqual(len(calls),1)
            self.assertFalse(window.pending_jobs)
            old_path=window.path; old_count=window.count.text(); window.open_db(Path(folder)/'missing.db'); self.wait(window)
            self.assertEqual(window.path,old_path); self.assertEqual(window.count.text(),old_count); self.assertIn('Query failed',window.status.text())
            window.open_db(empty); window.sort.setCurrentIndex(0); self.wait(window)
            self.assertEqual(window.path,empty); self.assertEqual(window.player.count(),0); self.assertEqual(window.count.text(),'Filtered matches: 0 / 0'); self.assertEqual(window.farms.matches,[]); self.assertTrue(window.research.empty.isHidden() is False)
            window.close()
    def test_completion_queued_before_invalidation_cannot_apply_or_clear_new_pending_state(self):
        class Dummy:
            class Jobs: generations={'farm':2}
            jobs=Jobs(); pending_jobs={'farm'}; error_seen=False
            def clear_busy(self): self.error_seen=True
        dummy=Dummy(); MainWindow.job_complete(dummy,'farm',1,{'unexpected':True},'old failure')
        self.assertEqual(dummy.pending_jobs,{'farm'}); self.assertFalse(dummy.error_seen)
    def test_filter_signal_invalidates_before_debounce_and_player_priority_survives_filter_signal(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fixture.db'; conn=sqlite3.connect(path); conn.executescript(SCHEMA); conn.close()
            window=MainWindow(path); window.show(); self.wait(window)
            old_generation=window.jobs.generations['main']; window.refresh()
            self.assertGreater(window.jobs.generations['main'],old_generation)
            self.assertTrue(window.filter_timer.isActive()); self.assertIn('main',window.pending_jobs)
            status=window.status.text(); window.job_complete('main',old_generation,[],'stale')
            self.assertEqual(window.status.text(),status); self.assertIn('main',window.pending_jobs)
            operations=[]; original_submit=window.jobs.submit
            def tracked(path,operation,payload,channel='main'):
                if channel=='main': operations.append(operation)
                return original_submit(path,operation,payload,channel)
            window.jobs.submit=tracked
            window.player.setCurrentIndex(1); window.mode.setCurrentIndex(1); self.wait(window)
            self.assertEqual(operations,['options','matches'])
            self.assertEqual(window.current_filters.player_id,window.player.currentData())
            self.assertTrue(window.map.count()>1)
            window.close()
