import unittest
import time
import numpy as np
from PySide6.QtWidgets import QApplication, QSplitter
from PySide6.QtCore import Qt
from app.db import Match, Person
from app.views.farms_view import FarmsView
from app.analytics import Batch
from app.views.common import chart, draw
from app.views.apm_view import ApmView
from app.views.research_view import ResearchView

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
        from app.views.common import fill
        from PySide6.QtGui import QColor
        apm=ApmView(); self.assertEqual(len(apm.findChildren(QSplitter)),1); self.assertEqual(apm.splitter.count(),2)
        fill(apm.table,[['WIN'],['LOSS']]); self.assertEqual(apm.table.item(0,0).foreground().color(),QColor(Qt.GlobalColor.darkGreen)); self.assertEqual(apm.table.item(1,0).foreground().color(),QColor(Qt.GlobalColor.darkRed))
        apm.open_bucket_popout(); self.assertIsNotNone(apm.bucket_popout); apm.bucket_popout.close(); apm.close()

    def test_large_cached_popout_open_returns_and_first_paint_under_100ms(self):
        from app.views.common import table, fill, TablePopout
        source=table(['Date','Value']); rows=[[f'2026-01-{i%28+1:02d}',i] for i in range(3000)]
        fill(source,rows,True); pop=TablePopout(source); start=time.perf_counter(); pop.update_rows(source); pop.show(); self.app.processEvents(); elapsed=(time.perf_counter()-start)*1000
        self.assertEqual(pop.copy.rowCount(),3000); self.assertLess(elapsed,100.0); pop.close(); source.close()
