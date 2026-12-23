import sqlite3
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from aoe2_replay.desktop.main import MainWindow
from aoe2_replay.desktop.common import match_columns, BASE_HEADERS
from aoe2_replay.desktop.jobs import child_job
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
            window.player.setCurrentIndex(2); window.mode.setCurrentIndex(1); self.wait(window)
            self.assertEqual(operations,['options','matches'])
            self.assertEqual(window.current_filters.player_id,window.player.currentData())
            self.assertTrue(window.map.count()>1)
            window.close()

    def test_population_layout_and_async_research_selector_cohort(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fixture.db'; conn=sqlite3.connect(path); conn.executescript(SCHEMA); conn.close()
            conn=sqlite3.connect(path)
            conn.executemany('INSERT INTO researches VALUES(?,?,?,?,?,?,?,?)',[
                (2,3,8,'Wheelbarrow','eco',710000,720000,730000),
                (3,8,9,'Bodkin Arrow','military',810000,820000,830000)])
            conn.execute("INSERT INTO epoch_top_units VALUES(8,'castle',3,55,'Monk')")
            conn.commit(); conn.close()
            # A real spawn-process call confirms the selector payload/result is picklable.
            result=child_job(path,'research_options',{'filters':{'player_id':1,'descending':True,'unit_epoch':'feudal','unit_name':None,'unit_rank':1},'unit_name':None})
            self.assertIn('Archer',result['units']); self.assertEqual(result['techs'][0][1],'Feudal Age')
            window=MainWindow(path); window.resize(1350,850); window.show(); self.wait(window); self.app.processEvents()
            self.assertEqual(len(match_columns(window.farms.matches[0])),len(BASE_HEADERS))
            self.assertEqual(window.apm.table.columnCount(),len(BASE_HEADERS)+7)
            default_options=[window.research.tech.itemData(i)[1] for i in range(window.research.tech.count())]
            self.assertEqual(default_options,['Bodkin Arrow','Feudal Age','Wheelbarrow'])
            self.assertNotIn('Top #1',window.research.winloss.text())
            self.assertTrue(window.research.rank.isEnabled())
            window.research.tech.setCurrentIndex(0); self.wait(window)
            self.assertEqual(window.research.table.rowCount(),1,f'{window.status.text()} {window.current_filters.__dict__} {window.research.tech.currentData()}')  # Bodkin is retained despite its match having no unit rows.
            research=window.research
            research.rank.setCurrentIndex(research.rank.findData(3)); self.wait(window)
            self.assertIsNone(research.epoch.currentData()); self.assertIsNone(research.unit.currentData())
            self.assertIn('Monk',[research.unit.itemData(i) for i in range(research.unit.count())])
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],default_options)
            self.assertEqual(research.table.rowCount(),1)  # Rank alone does not filter the research cohort.
            self.assertNotIn('Top 3',research.winloss.text())
            research.unit.setCurrentIndex(research.unit.findData('Monk')); self.wait(window)
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],['Bodkin Arrow'])
            self.assertEqual(research.table.rowCount(),1)
            self.assertIn('Monk (Any Top 3 Unit)',research.winloss.text())
            research.unit.setCurrentIndex(0); self.wait(window)
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],default_options)
            self.assertFalse(window.status.geometry().intersects(window.max_elo.geometry()))
            window.resize(850,700); self.app.processEvents()
            self.assertFalse(window.status.geometry().intersects(window.max_elo.geometry()))
            research.refresh(); stale_research_generation=window.jobs.generations['research']
            research.epoch.setCurrentIndex(research.epoch.findData('feudal')); self.wait(window)
            self.assertGreater(window.jobs.generations['research'],stale_research_generation)
            status=window.status.text(); window.job_complete('research',stale_research_generation,None,'stale research completion')
            self.assertEqual(window.status.text(),status)
            self.assertEqual([research.unit.itemData(i) for i in range(research.unit.count())],[None,'Archer'],f'{window.status.text()} {window.pending_jobs} {research.epoch.currentData()} {window.current_filters.__dict__}')
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],['Feudal Age','Wheelbarrow'])
            research.rank.setCurrentIndex(research.rank.findData(3)); self.wait(window)
            self.assertEqual([research.unit.itemData(i) for i in range(research.unit.count())],[None,'Archer'])
            research.epoch.setCurrentIndex(research.epoch.findData('castle')); self.wait(window)
            self.assertIsNone(research.unit.currentData())
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],['Bodkin Arrow','Feudal Age'])
            research.epoch.setCurrentIndex(research.epoch.findData('feudal')); self.wait(window)
            self.assertEqual([research.unit.itemData(i) for i in range(research.unit.count())],[None,'Archer'])
            research.unit.setCurrentIndex(research.unit.findData('Archer')); self.wait(window)
            self.assertEqual(research.tech.currentData()[1],'Feudal Age')
            self.assertEqual([research.tech.itemData(i)[1] for i in range(research.tech.count())],['Feudal Age','Wheelbarrow'])
            self.assertEqual(research.table.rowCount(),1)
            research.request_choices(preferred=research.tech.currentData())
            pending_generation=window.jobs.generations['research']
            research.timing.setCurrentIndex(research.timing.findData('finished_at_ms'))
            research.tech.setCurrentIndex(next(i for i in range(research.tech.count()) if research.tech.itemData(i)[1]=='Wheelbarrow'))
            self.assertEqual(window.jobs.generations['research'],pending_generation)
            self.wait(window)
            self.assertEqual(research.tech.currentData()[1],'Wheelbarrow')
            self.assertEqual(research.timing.currentData(),'finished_at_ms')
            self.assertGreater(window.jobs.generations['research'],pending_generation)
            research.grouping.setCurrentIndex(1); self.wait(window); self.assertIn('Elo bracket',research.summary.text())
            research.grouping.setCurrentIndex(0); self.wait(window); self.assertEqual(research.plot.getAxis('bottom').label.toPlainText().strip(),'Chronological batch')
            window.farms.grouping.setCurrentIndex(1); self.wait(window); self.assertIn('Elo bracket',window.farms.summary.text())
            window.farms.grouping.setCurrentIndex(0); self.wait(window); self.assertEqual(window.farms.plot.getAxis('bottom').label.toPlainText().strip(),'Chronological batch')
            window.apm.grouping.setCurrentIndex(1); self.wait(window); self.assertIn('unrated records excluded',window.apm.summary.text().lower())
            window.apm.grouping.setCurrentIndex(0); self.wait(window); self.assertEqual(window.apm.plot.getAxis('bottom').label.toPlainText().strip(),'Chronological batch')
            # Both rows of selector controls are independently usable at a narrow width.
            self.assertIs(research.controls.itemAtPosition(0,0).widget(),research.category)
            self.assertIs(research.controls.itemAtPosition(1,0).widget(),research.grouping)
            old_option_generation=window.jobs.generations.get('research_options',0)
            window.map.setCurrentIndex(1)
            self.assertGreater(window.jobs.generations.get('research_options',0),old_option_generation)
            self.wait(window)
            window.player.setCurrentIndex(0); self.wait(window)
            total=sum(row['games'] for row in window.player_rows)
            self.assertEqual(window.count.text(),f'Filtered player-games: {len(window.farms.matches)} / {total}')
            empty=Path(folder)/'empty.db'; conn=sqlite3.connect(empty); conn.executescript(EMPTY_SCHEMA); conn.close()
            window.open_db(empty); self.wait(window)
            self.assertEqual(window.research.tech.count(),0)
            self.assertEqual(window.research.table.rowCount(),0)
            self.assertEqual(window.research.quartile_table.rowCount(),0)
            self.assertFalse(window.research.empty.isHidden())
            self.assertTrue(window.research.empty.text().startswith('No research data'))
            self.assertTrue(window.research.plot.isHidden())
            window.close()
