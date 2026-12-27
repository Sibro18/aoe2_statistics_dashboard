from aoe2_replay.ui.shared.formatting import format_time
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QComboBox, QLabel, QScrollArea, QPushButton
import pyqtgraph as pg
from aoe2_replay.analytics.analytics import batches
from aoe2_replay.analytics.dashboard import research_timing_value
from aoe2_replay.ui.shared.formatting import format_delta
from aoe2_replay.ui.shared.common import chart, draw, draw_brackets, summary, table, fill, spin, BASE_HEADERS, TablePopout
from aoe2_replay.ui.shared.formatting import match_columns

class ResearchView(QWidget):
    def __init__(self):
        super().__init__(); self.matches=[]; self.context=''; self.async_request=None; outer=QVBoxLayout(self); self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); outer.addWidget(self.scroll); content=QWidget(); self.scroll.setWidget(content); layout=QVBoxLayout(content); controls=QGridLayout(); self.controls=controls; layout.addLayout(controls)
        self.category=QComboBox(); self.category.setToolTip('Technology category'); self.category.addItem('All Categories',None)
        for label,key in [('Age','age'),('Economy','eco'),('Military','military'),('Other','other')]: self.category.addItem(label,key)
        self.tech=QComboBox(); self.tech.setToolTip('Technology'); self.timing=QComboBox(); self.timing.addItem('Last Click Timing','clicked_at_ms'); self.timing.addItem('Completion Timing','finished_at_ms'); self.size=spin()
        self.grouping=QComboBox(); self.grouping.addItems(['Group by Chronological Batches','Group by Elo Brackets'])
        self.epoch=QComboBox(); self.epoch.setToolTip('Unit epoch'); self.epoch.addItem('Any Epoch',None)
        for label,key in [('Dark Age','dark'),('Feudal Age','feudal'),('Castle Age','castle'),('Imperial Age','imperial')]:self.epoch.addItem(label,key)
        self.unit=QComboBox(); self.unit.setToolTip('Top unit composition'); self.unit.addItem('Any Unit',None); self.rank=QComboBox(); self.rank.addItem('Top #1 Unit Only',1); self.rank.addItem('Any Top 3 Unit',3)
        for i,w in enumerate((self.category,self.tech,self.timing,self.size,self.grouping,self.epoch,self.unit,self.rank)):
            controls.addWidget(w if w is not self.size else w, i//4, i%4)
        self.plot=chart(True); layout.addWidget(self.plot); self.summary=QLabel(); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        self.quartile_table=table(['Timing range','Known games (n)','Wins','Winrate']); layout.addWidget(self.quartile_table)
        self.quartile_plot=pg.PlotWidget(); self.quartile_plot.setBackground('w'); self.quartile_plot.setYRange(-8,112); self.quartile_plot.setLabel('left','Winrate (%)'); self.quartile_plot.setMinimumHeight(175); layout.addWidget(self.quartile_plot)
        self.winloss=QLabel(); self.winloss.setWordWrap(True); layout.addWidget(self.winloss)
        table_controls=QHBoxLayout(); table_controls.addWidget(QLabel('Research occurrences')); self.popbutton=QPushButton('Open Table in Full Window'); table_controls.addWidget(self.popbutton); table_controls.addStretch(1); layout.addLayout(table_controls)
        self.table=table(BASE_HEADERS+['Clicked at','Started at','Finished at']); layout.addWidget(self.table); self.popout=None; self.popbutton.clicked.connect(self.open_popout); self.empty=QLabel('No research data for current filters'); layout.addWidget(self.empty)
        self.category.currentIndexChanged.connect(self.category_changed); self.tech.currentIndexChanged.connect(self.refresh); self.timing.currentIndexChanged.connect(self.refresh); self.size.valueChanged.connect(self.refresh); self.grouping.currentIndexChanged.connect(self.refresh); self.epoch.currentIndexChanged.connect(self.selector_scope_changed); self.unit.currentIndexChanged.connect(self.unit_selected); self.rank.currentIndexChanged.connect(self.selector_scope_changed)
    def set_data(self,matches,context):
        self.matches=matches; self.context=context
        if not matches:
            self.clear_empty(); return
        old=self.tech.currentData(); oldcat=self.category.currentData()
        self.category.blockSignals(True)
        self.category.setCurrentIndex(max(0,self.category.findData(oldcat))); self.category.blockSignals(False)
        self.request_choices(preferred=old)
    def open_popout(self):
        if self.popout is None:
            self.popout=TablePopout(self.table,self); self.popout.setWindowTitle('Research occurrences')
            self.popout.finished.connect(lambda *_: setattr(self,'popout',None))
        self.popout.update_rows(self.table); self.popout.show(); self.popout.raise_()
    @staticmethod
    def find_choice(widget, value):
        return next((i for i in range(widget.count()) if widget.itemData(i)==value),-1)
    def clear_empty(self):
        controls=(self.category,self.tech,self.epoch,self.unit,self.rank,self.timing,self.grouping)
        for widget in controls: widget.blockSignals(True)
        self.category.setCurrentIndex(0); self.tech.clear(); self.epoch.setCurrentIndex(0); self.unit.clear(); self.unit.addItem('Any Unit',None); self.rank.setCurrentIndex(0); self.timing.setCurrentIndex(0); self.grouping.setCurrentIndex(0)
        for widget in controls: widget.blockSignals(False)
        self._options_pending=False; self._preferred_tech=None
        self.empty.setText('No research data for current filters'); self.empty.setVisible(True)
        fill(self.table,[])
        if self.popout is not None: self.popout.update_rows(self.table)
        fill(self.quartile_table,[]); self.plot.clear(); self.quartile_plot.clear()
        self.plot.setVisible(False); self.summary.clear(); self.summary.setVisible(False); self.quartile_plot.setTitle(''); self.winloss.clear()
    def request_choices(self, preferred=None):
        if self.async_request is None:
            self.category_changed(preferred=preferred); return
        filters={'unit_epoch':self.epoch.currentData(),'unit_name':self.unit.currentData(),'unit_rank':self.rank.currentData()}
        self._options_pending=True; self._preferred_tech=preferred
        self.async_request('research_options',filters,'research_options')
    def apply_choices(self, result):
        selected_unit=self.unit.currentData(); units=result.get('units',[])
        self.unit.blockSignals(True); self.unit.clear(); self.unit.addItem('Any Unit',None)
        for name in units:self.unit.addItem(name,name)
        idx=self.unit.findData(selected_unit) if selected_unit is not None else 0
        self.unit.setCurrentIndex(idx if idx>=0 else 0); self.unit.blockSignals(False)
        if selected_unit is not None and self.unit.currentData()!=selected_unit:
            # The technology list in this response belongs to the old unit.
            # Fetch it again for the fallback Any Unit cohort before rendering.
            self.request_choices(preferred=self.tech.currentData()); return
        category=self.category.currentData(); old=getattr(self,'_preferred_tech',None); self._preferred_tech=None
        choices=[item for item in result.get('techs',[]) if category is None or item[2]==category]
        self.tech.blockSignals(True); self.tech.clear()
        for tech_id,name,cat in choices:self.tech.addItem(f'{name} ({cat.title()}, ID {tech_id})',(tech_id,name,cat))
        idx=self.find_choice(self.tech,old); self.tech.setCurrentIndex(idx if idx>=0 else (0 if choices else -1)); self.tech.blockSignals(False); self._options_pending=False
        self.refresh()
    def category_changed(self, *_args, preferred=None):
        if self.async_request is not None:
            self.request_choices(preferred=preferred if preferred is not None else self.tech.currentData()); return
        old=preferred if preferred is not None else self.tech.currentData(); category=self.category.currentData()
        choices=sorted({(r['tech_id'],r['tech_name'],r['category']) for m in self.matches for r in m.researches if category is None or r['category']==category},key=lambda x:(x[1].casefold(),x[2],x[0]))
        self.tech.blockSignals(True); self.tech.clear()
        for tech_id,name,cat in choices:self.tech.addItem(f'{name} ({cat.title()}, ID {tech_id})',(tech_id,name,cat))
        idx=self.find_choice(self.tech,old); self.tech.setCurrentIndex(idx if idx>=0 else (0 if choices else -1)); self.tech.blockSignals(False); self.refresh()
    def selector_scope_changed(self):
        self.request_choices(preferred=self.tech.currentData())
    def unit_selected(self):
        self.request_choices(preferred=self.tech.currentData())
    def refresh(self):
        if self.async_request is not None:
            if getattr(self,'_options_pending',False):
                self._preferred_tech=self.tech.currentData(); return
            data=self.tech.currentData() or (None,'',None)
            self.async_request('research',{'size':self.size.value(),'tech_id':data[0],'tech':data[1],'category':data[2],'timing':self.timing.currentData(),'grouping':self.grouping.currentIndex(),'unit_epoch':self.epoch.currentData(),'unit_name':self.unit.currentData(),'unit_rank':self.rank.currentData()},'research'); return
        self.apply_analysis(None)
    def apply_analysis(self,result):
        data=self.tech.currentData() or (None,'',None); tech_id,name,category=data; key=self.timing.currentData()
        def research(m): return [r for r in m.researches if r.get('tech_id')==tech_id and r['tech_name']==name and (category is None or r.get('category')==category)]
        def value(m):
            return research_timing_value(m, tech_id, name, category, key)
        if result is None: groups=batches([m for m in self.matches if value(m) is not None],self.size.value(),value)
        else:
            from aoe2_replay.analytics.analytics import Batch
            groups=[Batch(**b) for b in result['trend']]
        unit_context=f"{self.epoch.currentText()} · {self.unit.currentText()}"
        if self.epoch.currentData() is not None or self.unit.currentData() is not None:
            unit_context+=f" ({self.rank.currentText()})"
        if result is not None and self.grouping.currentIndex()==1:
            brackets=result['brackets']; self.plot.setLabel('left','Median upgrade timing')
            draw_brackets(self.plot,brackets,time_axis=True,name=name)
            self.summary.setText(f'{name} ({self.timing.currentText()}) by Elo bracket {self.context} | {unit_context} | Unrated records excluded: '+', '.join('{} {} (n={})'.format(b['label'],format_time(b['value']),b['n']) for b in brackets))
        else:
            draw(self.plot,[(name,groups)]); self.summary.setText(summary(f'{name} ({self.timing.currentText()})',groups,True,self.context+' | '+unit_context))
        rows=(result['table_rows'] if result is not None else [match_columns(m)+[{'text':format_time(r[k]),'sort':r[k]} for k in ('clicked_at_ms','started_at_ms','finished_at_ms')] for m in self.matches for r in research(m)])
        fill(self.table,rows,True)
        if self.popout is not None: self.popout.update_rows(self.table)
        self.empty.setVisible(not rows); self.plot.setVisible(bool(rows)); self.summary.setVisible(bool(rows))
        if result is not None:
            quartiles=result['quartiles']; fill(self.quartile_table,[[q['label'],q['n'],q['wins'],f"{q['winrate']:.1f}%" if q['winrate'] is not None else '—'] for q in quartiles])
            self.quartile_plot.clear(); self.quartile_plot.setTitle('Winrate by actual timing range')
            self.quartile_plot.setLabel('left','Winrate (%)'); self.quartile_plot.setYRange(0,118,padding=0); self.quartile_plot.enableAutoRange(axis=pg.ViewBox.YAxis,enable=False)
            if quartiles:
                self.quartile_plot.addItem(pg.BarGraphItem(x=list(range(len(quartiles))),height=[q['winrate'] or 0 for q in quartiles],width=.62,brush='#0f766e'))
                self.quartile_plot.getAxis('bottom').setTicks([[(i,q['label']) for i,q in enumerate(quartiles)]])
                self.quartile_plot.setXRange(-.6,len(quartiles)-.4,padding=0); self.quartile_plot.enableAutoRange(axis=pg.ViewBox.XAxis,enable=False)
                for i,q in enumerate(quartiles):
                    label='no results' if q['winrate'] is None else f"{q['winrate']:.1f}% (n={q['n']})"
                    # A single line fits inside the 0..118% viewport even at
                    # the chart's minimum height; its top anchor sits above
                    # each bar while text extends down toward, but not over, it.
                    item=pg.TextItem(label,anchor=(.5,0),color='#0f172a'); self.quartile_plot.addItem(item); item.setPos(i,min((q['winrate'] or 0)+12,116))
            else:
                self.quartile_plot.getAxis('bottom').setTicks([[]]); self.quartile_plot.setTitle('No valid timing and known-outcome observations'); self.quartile_plot.setXRange(-.6,.6,padding=0); self.quartile_plot.enableAutoRange(axis=pg.ViewBox.XAxis,enable=False)
            self.quartile_plot.getAxis('left').setTicks([[(v,str(v)) for v in range(0,101,20)]])
            w,wn,l,ln=result['winloss']; diff=None if w is None or l is None else w-l
            self.winloss.setText(f'{name} · {self.timing.currentText()} {self.context} | {unit_context}\nValid timing median: Wins = {format_time(w)} (n={wn}) vs. Losses = {format_time(l)} (n={ln}) | Wins minus losses: {format_delta(diff)}. Descriptive association; not causal.')
        else:
            self.quartile_table.setRowCount(0); self.quartile_plot.clear(); self.winloss.setText('Research quartiles require async database analysis.')
