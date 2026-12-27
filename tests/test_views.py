import unittest
import time
import numpy as np
from PySide6.QtWidgets import QApplication, QSplitter
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
import pyqtgraph as pg
from aoe2_replay.storage.reader import Match, Person
from aoe2_replay.ui.features.dashboard.farms_view import FarmsView
from aoe2_replay.analytics.analytics import Batch
from aoe2_replay.ui.shared.common import chart, draw
from aoe2_replay.ui.features.dashboard.apm_view import ApmView
from aoe2_replay.ui.features.dashboard.research_view import ResearchView

class ViewRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_populated_farm_match_renders_median_rows(self):
        view=FarmsView()
        match=Match(1,1,'2026-03-01T10:00:00',60000,'Arabia',Person('Player','Franks',1200,1),farms={1:60000,2:90000})
        view.set_data([match],'[fixture]')
        self.assertEqual(view.table.rowCount(),2)
        self.assertEqual(view.table.item(0,0).text(),'1')
        self.assertEqual(view.table.item(0,3).text(),'+0.0 (n=1)')
        view.close()

    def test_async_farm_navigation_uses_cached_child_medians(self):
        view=FarmsView(); view.async_request=lambda *args:None
        match=Match(1,1,'2026-03-01T10:00:00',60000,'Arabia',Person('Player','Franks',1200,1),farms={1:60000})
        view.set_data([match],'fixture'); self.assertEqual(view.table.item(0,3).text(),'—')
        view.apply_analysis({'trend':[],'winrate':[],'winloss':(60000,1,None,0),'farm_stats':{str(n):(60000,1) if n==1 else (None,0) for n in range(1,16)}})
        self.assertEqual(view.table.item(0,3).text(),'+0.0 (n=1)'); view.close()
    def test_exactly_one_farm_navigation_item_is_highlighted_and_header_accented(self):
        view=FarmsView(); games=[Match(i,i,f'2026-03-0{i}',1000,'Arabia',Person('Player','Franks',None,1 if i!=2 else 0),farms={1:i*1000}) for i in range(1,4)]
        view.set_data(games,'fixture'); self.assertEqual(sum(view.selector.itemText(i).startswith('▶ ') for i in range(3)),1)
        self.assertIn('▶ #1',view.selector.itemText(0)); self.assertIn('border-left: 5px solid #16a34a',view.header.styleSheet())
        view.next.click(); self.assertEqual(sum(view.selector.itemText(i).startswith('▶ ') for i in range(3)),1); self.assertIn('▶ #2',view.selector.itemText(1)); self.assertIn('#dc2626',view.header.styleSheet())
        view.set_data([],'empty'); self.assertEqual(view.selector.count(),0); self.assertFalse(view.next.isEnabled()); self.assertIn('#94a3b8',view.header.styleSheet()); view.close()

    def test_filter_refresh_rehighlights_first_item_and_updates_outcome_accent(self):
        view=FarmsView()
        win=Match(1,1,'2026-03-01',1000,'Arabia',Person('Player','Franks',None,1),farms={1:1000})
        loss=Match(2,2,'2026-03-02',1000,'Arabia',Person('Player','Franks',None,0),farms={1:2000})
        view.set_data([win,win],'wins'); self.assertEqual(sum(view.selector.itemText(i).startswith('▶ ') for i in range(2)),1)
        self.assertIn('#16a34a',view.header.styleSheet())
        view.set_data([loss,loss],'losses'); self.assertEqual(sum(view.selector.itemText(i).startswith('▶ ') for i in range(2)),1)
        self.assertTrue(view.selector.itemText(0).startswith('▶ ')); self.assertIn('#dc2626',view.header.styleSheet())
        view.close()

    def test_farm_navigation_restyles_only_previous_and_new_item(self):
        view=FarmsView(); games=[Match(i,i,f'2026-03-0{i}',1000,'Arabia',Person('Player','Franks',None,1),farms={1:i*1000}) for i in range(1,8)]
        view.set_data(games,'fixture'); calls=[]; original=view.style_match_item
        def tracked(index,highlighted): calls.append((index,highlighted)); original(index,highlighted)
        view.style_match_item=tracked; view.next.click()
        self.assertEqual(calls,[(0,False),(1,True)])
        view.close()

    def test_scatter_hover_tip_is_callable_and_contains_batch_metadata(self):
        plot=chart(True)
        draw(plot,[('Farm #1',[Batch(1,2,1,60000,'2026-03-01','2026-03-02')])])
        spots=[item for item in plot.items() if item.__class__.__name__=='ScatterPlotItem' and item.opts.get('hoverable')]
        self.assertEqual(len(spots),1)
        spot=spots[0]
        tip=spot.opts['tip'](x=1,y=60000,data=spot.points()[0].data())
        self.assertIn('2026-03-01..2026-03-02',tip)
        self.assertIn('n=1/2 games',tip)
        self.assertIn('01:00',tip)
        class FakeViewBox:
            text=''
            def setToolTip(self,value): self.text=value
        class FakeHover:
            exit=False
            def pos(self): return None
        fake=FakeViewBox(); original_viewbox=spot.getViewBox; spot.getViewBox=lambda:fake; spot._maskAt=lambda pos:np.array([True])
        spot.hoverEvent(FakeHover())
        self.assertIn('01:00',fake.text)
        self.assertIn('n=1/2 games',fake.text)
        spot.getViewBox=original_viewbox
        plot.close()

    def test_batch_chart_uses_spread_numeric_x_positions_and_bounds(self):
        plot=chart(True)
        values=[Batch(i,4,4,60000*i,'2026-01-01','2026-01-04') for i in range(1,5)]
        draw(plot,[('Research',values)])
        self.app.processEvents()
        series=[item for item in plot.items() if isinstance(item,pg.PlotDataItem) and item.name()=='Research']
        self.assertEqual(series[0].getData()[0].tolist(),[0,1,2,3])
        self.assertEqual(plot.getAxis('bottom')._tickLevels[0],[(0,'Batch 1'),(1,'Batch 2'),(2,'Batch 3'),(3,'Batch 4')])
        self.assertEqual(plot.getViewBox().viewRange()[0],[-0.5,3.5])
        draw(plot,[('Research',[values[0]])]); self.app.processEvents()
        self.assertEqual(plot.getViewBox().viewRange()[0],[-0.5,0.5])
        plot.close()

    def test_research_quartile_axis_bounds_and_full_winrate_labels(self):
        view=ResearchView()
        view.resize(1350,850); view.quartile_plot.setMinimumHeight(175); view.show()
        view.apply_analysis({'trend':[],'table_rows':[],'quartiles':[
            {'label':'Fast','n':4,'wins':4,'winrate':100.0},{'label':'Q2','n':4,'wins':4,'winrate':100.0},
            {'label':'Q3','n':4,'wins':2,'winrate':50.0},{'label':'Slow','n':4,'wins':0,'winrate':0.0}],
            'winloss':(1000,4,2000,4)})
        self.app.processEvents()
        self.assertEqual(view.quartile_plot.getViewBox().viewRange()[0],[-0.6,3.6])
        self.assertEqual(view.quartile_plot.getViewBox().viewRange()[1],[0.0,118.0])
        self.assertEqual(view.quartile_plot.getAxis('left')._tickLevels[0],[(0,'0'),(20,'20'),(40,'40'),(60,'60'),(80,'80'),(100,'100')])
        labels=[i for i in view.quartile_plot.items() if i.__class__.__name__=='TextItem' and '100.0%' in i.toPlainText()]
        self.assertEqual(len(labels),2)
        bounds=view.quartile_plot.getViewBox().sceneBoundingRect()
        self.assertTrue(all(bounds.contains(item.sceneBoundingRect()) for item in labels),[(item.toPlainText(),item.sceneBoundingRect(),bounds) for item in labels])
        view.close()

    def test_batch_bracket_and_single_batch_ranges_restore_across_views(self):
        def bracket_rows():
            return [{'label':str(i),'value':60_000+i*1000,'n':4} for i in range(7)]
        one={'index':1,'n':2,'games':2,'value':60_000,'start_date':'2026-01-01','end_date':'2026-01-02'}
        farm=FarmsView(); farm.resize(1350,850); farm.show()
        self.assertTrue(callable(farm.metric))
        farm_result={'trend':[one],'winrate':[one],'brackets':bracket_rows(),'winloss':(60_000,1,None,0),'farm_stats':{str(i):(60_000,1) for i in range(1,16)}}
        farm.grouping.blockSignals(True); farm.grouping.setCurrentIndex(1); farm.grouping.blockSignals(False); farm.apply_analysis(farm_result); self.app.processEvents()
        self.assertEqual(farm.plot.getViewBox().viewRange()[0],[-0.5,6.5])
        farm.grouping.blockSignals(True); farm.grouping.setCurrentIndex(0); farm.grouping.blockSignals(False); farm.apply_analysis(farm_result); self.app.processEvents()
        self.assertEqual(farm.plot.getViewBox().viewRange()[0],[-0.5,0.5])

        apm=ApmView(); apm.resize(1350,850); apm.show()
        apm_brackets={key:bracket_rows() for key in ('apm_median','eapm_median')}
        apm_result={'series':{key:[one] for key in apm_brackets},'brackets':apm_brackets,'table_rows':[],
                    'buckets':[],'winloss':{'apm_median':(60,1,None,0),'eapm_median':(50,1,None,0)}}
        apm.grouping.blockSignals(True); apm.grouping.setCurrentIndex(1); apm.grouping.blockSignals(False); apm.apply_analysis(apm_result); self.app.processEvents()
        self.assertEqual(apm.plot.getViewBox().viewRange()[0],[-0.5,6.5])
        apm.grouping.blockSignals(True); apm.grouping.setCurrentIndex(0); apm.grouping.blockSignals(False); apm.apply_analysis(apm_result); self.app.processEvents()
        self.assertEqual(apm.plot.getViewBox().viewRange()[0],[-0.5,0.5])

        research=ResearchView(); research.resize(1350,850); research.show()
        match=Match(1,1,'2026-01-01',1000,'Arabia',Person('p','c',1200,1),researches=[{'tech_id':1,'tech_name':'Castle Age','category':'age','clicked_at_ms':60_000,'started_at_ms':60_000,'finished_at_ms':60_000}])
        research.set_data([match],'fixture')
        research_result={'trend':[one],'brackets':bracket_rows(),'table_rows':[],'quartiles':[],'winloss':(60_000,1,None,0)}
        research.grouping.blockSignals(True); research.grouping.setCurrentIndex(1); research.grouping.blockSignals(False); research.apply_analysis(research_result); self.app.processEvents()
        self.assertEqual(research.plot.getViewBox().viewRange()[0],[-0.5,6.5])
        research.grouping.blockSignals(True); research.grouping.setCurrentIndex(0); research.grouping.blockSignals(False); research.apply_analysis(research_result); self.app.processEvents()
        self.assertEqual(research.plot.getViewBox().viewRange()[0],[-0.5,0.5])
        farm.close(); apm.close(); research.close()

    def test_real_win_loss_rows_keep_badges_and_research_popout_clears(self):
        from PySide6.QtGui import QColor
        from aoe2_replay.ui.shared.formatting import match_columns
        games=[Match(i,i,f'2026-01-0{i}',1000,'Arabia',Person('p','c',1200,winner),apm={'apm_median':i}) for i,winner in ((1,1),(2,0))]
        apm=ApmView(); apm.apply_analysis({'series':{},'brackets':{},'table_rows':[match_columns(m)+[m.apm['apm_median']] for m in games], 'buckets':[], 'winloss':{'apm_median':(1,1,2,1),'eapm_median':(None,0,None,0)}})
        apm.open_popout()
        for widget in (apm.table,apm.popout.copy):
            self.assertEqual(widget.item(0,7).text(),'WIN'); self.assertEqual(widget.item(0,7).foreground().color(),QColor(Qt.GlobalColor.darkGreen))
            self.assertEqual(widget.item(1,7).text(),'LOSS'); self.assertEqual(widget.item(1,7).foreground().color(),QColor(Qt.GlobalColor.darkRed))
        research=ResearchView(); research.set_data([Match(1,1,'2026-01-01',1000,'Arabia',Person('p','c',1200,1),researches=[{'tech_id':1,'tech_name':'Castle Age','category':'age','clicked_at_ms':1000,'started_at_ms':2000,'finished_at_ms':3000}])],'fixture')
        research.open_popout(); self.assertEqual(research.popout.copy.rowCount(),1)
        research.set_data([],'empty'); self.assertEqual(research.popout.copy.rowCount(),0)
        apm.close(); research.close()

    def test_apm_and_research_tables_sort_each_column_and_popout_copies_roles(self):
        from aoe2_replay.ui.shared.common import fill, TablePopout
        headers=['Date','Player','Player Elo','Duration','Map','Matchup','Opponent Elo','Result','Extra A','Extra B','Extra C']
        keys=[
            ['2026-01-02','2026-01-01',None],['zeta','alpha',None],[10,9,None],[3600000,3540000,None],
            ['Arabia','Arena',None],['Zulu','Archer',None],[(10,),(9,),None],[1,0,None],[10,9,None],[60000,59000,None],[75.0,9.0,None]
        ]
        rows=[]
        for rid in range(3):
            rows.append([{'text':str(keys[col][rid]) if keys[col][rid] is not None else 'Unrated','sort':keys[col][rid]} for col in range(len(headers))])
        apm=ApmView(); apm.table.setColumnCount(len(headers)); apm.table.setHorizontalHeaderLabels(headers); fill(apm.table,rows,True)
        research=ResearchView(); research.table.setColumnCount(len(headers)); research.table.setHorizontalHeaderLabels(headers); fill(research.table,rows,True)
        apm.open_popout(); research.open_popout()
        for widget in (apm.table,apm.popout.copy,research.table,research.popout.copy):
            self.app.processEvents()
            for col in range(widget.columnCount()):
                widget.horizontalHeader().setSortIndicator(-1,Qt.SortOrder.AscendingOrder)
                QTest.mouseClick(widget.horizontalHeader().viewport(),Qt.MouseButton.LeftButton,pos=QPoint(widget.horizontalHeader().sectionViewportPosition(col)+widget.horizontalHeader().sectionSize(col)//2,10))
                self.app.processEvents()
                # Every test column has a defined numeric/string key with NULL last.
                ordered=[widget.item(r,col).data(Qt.ItemDataRole.UserRole) for r in range(widget.rowCount())]
                self.assertEqual(ordered[-1],None)
                known=[v for v in ordered if v is not None]
                self.assertEqual(known,sorted(known))
        apm.close(); research.close()

    def test_winrate_labels_stay_inside_axis_for_zero_full_and_empty_buckets(self):
        view=ApmView()
        matches=[
            Match(1,1,'2026-01-01',1000,'Arabia',Person('p','c',None,1),apm={'eapm_median':75,'apm_median':80}),
            Match(2,2,'2026-01-02',1000,'Arabia',Person('p','c',None,0),apm={'eapm_median':60,'apm_median':60}),
        ]
        view.set_data(matches,'fixture')
        labels=[item for item in view.winrate_plot.items() if item.__class__.__name__=='TextItem']
        texts={item.toPlainText():item.pos().y() for item in labels}
        self.assertIn('100.0% (n=1)',texts)
        self.assertIn('0.0% (n=1)',texts)
        self.assertIn('no results',texts)
        self.assertTrue(all(-8 <= y <= 112 for y in texts.values()))
        view.close()

    def test_research_empty_category_and_popout_refresh(self):
        research=ResearchView(); research.set_data([],'empty')
        self.assertTrue(research.scroll.widgetResizable())
        self.assertFalse(research.empty.isHidden())
        self.assertEqual([(research.category.itemText(i),research.category.itemData(i)) for i in range(research.category.count())],[('All Categories',None),('Age','age'),('Economy','eco'),('Military','military'),('Other','other')])
        game=Match(1,1,'2026-01-01',1000,'Arabia',Person('p','c',None,1),researches=[{'tech_id':1,'tech_name':'Feudal Age','category':'age','clicked_at_ms':1000,'started_at_ms':2000,'finished_at_ms':3000}])
        research.set_data([game],'fixture'); self.assertTrue(research.tech.currentText().startswith('Feudal Age'))
        research.category.setCurrentIndex(0); self.assertEqual(research.table.rowCount(),1)
        research.apply_analysis({'trend':[],'table_rows':[],'quartiles':[{'label':'Q1 00:01–00:01','n':4,'wins':3,'winrate':75.0}],'winloss':(1500,2,2500,2)})
        self.assertEqual(research.winloss.text().splitlines()[0].split(' · ')[0],'Feudal Age')
        self.assertEqual(sum(item.__class__.__name__=='BarGraphItem' for item in research.quartile_plot.items()),1)
        research.apply_analysis({'trend':[],'table_rows':[],'quartiles':[],'winloss':(None,0,None,0)})
        self.assertIn('No valid timing',research.quartile_plot.getPlotItem().titleLabel.text)
        apm=ApmView(); apm.set_data([game],'fixture'); apm.open_popout(); self.assertEqual(apm.popout.copy.rowCount(),1)
        apm.set_data([],'empty'); self.assertEqual(apm.popout.copy.rowCount(),0)
        apm.popout.close(); research.close(); apm.close()

    def test_outcome_contrast_and_apm_splitter_bucket_popout(self):
        from aoe2_replay.ui.shared.common import fill
        from PySide6.QtGui import QColor
        apm=ApmView(); self.assertEqual(len(apm.findChildren(QSplitter)),1); self.assertEqual(apm.splitter.count(),2)
        fill(apm.table,[['WIN'],['LOSS']]); self.assertEqual(apm.table.item(0,0).foreground().color(),QColor(Qt.GlobalColor.darkGreen)); self.assertEqual(apm.table.item(1,0).foreground().color(),QColor(Qt.GlobalColor.darkRed))
        apm.open_bucket_popout(); self.assertIsNotNone(apm.bucket_popout); apm.bucket_popout.close(); apm.close()

    def test_large_cached_popout_open_returns_and_first_paint_under_100ms(self):
        from aoe2_replay.ui.shared.common import table, fill, TablePopout
        source=table(['Date','Value']); rows=[[f'2026-01-{i%28+1:02d}',i] for i in range(3000)]
        fill(source,rows,True); pop=TablePopout(source); start=time.perf_counter(); pop.update_rows(source); pop.show(); self.app.processEvents(); elapsed=(time.perf_counter()-start)*1000
        self.assertEqual(pop.copy.rowCount(),3000); self.assertLess(elapsed,100.0); pop.close(); source.close()
