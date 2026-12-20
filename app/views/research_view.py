from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QScrollArea
import pyqtgraph as pg
from app.analytics import batches, format_time, format_delta
from app.views.common import chart, draw, summary, table, fill, spin, match_columns, BASE_HEADERS

class ResearchView(QWidget):
    def __init__(self):
        super().__init__(); self.matches=[]; self.context=''; self.async_request=None; outer=QVBoxLayout(self); self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); outer.addWidget(self.scroll); content=QWidget(); self.scroll.setWidget(content); layout=QVBoxLayout(content); controls=QHBoxLayout(); layout.addLayout(controls)
        self.category=QComboBox(); self.category.addItem('All Categories',None)
        for label,key in [('Age','age'),('Economy','eco'),('Military','military'),('Other','other')]: self.category.addItem(label,key)
        self.tech=QComboBox(); self.timing=QComboBox(); self.timing.addItem('Last Click Timing','clicked_at_ms'); self.timing.addItem('Completion Timing','finished_at_ms'); self.size=spin()
        for w in (self.category,self.tech,self.timing,self.size): controls.addWidget(w)
        self.plot=chart(True); layout.addWidget(self.plot); self.summary=QLabel(); self.summary.setWordWrap(True); layout.addWidget(self.summary)
        self.quartile_table=table(['Timing range','Known games (n)','Wins','Winrate']); layout.addWidget(self.quartile_table)
        self.quartile_plot=pg.PlotWidget(); self.quartile_plot.setBackground('w'); self.quartile_plot.setYRange(-8,112); self.quartile_plot.setLabel('left','Winrate (%)'); self.quartile_plot.setMinimumHeight(175); layout.addWidget(self.quartile_plot)
        self.winloss=QLabel(); self.winloss.setWordWrap(True); layout.addWidget(self.winloss)
        self.table=table(BASE_HEADERS+['Clicked at','Started at','Finished at']); layout.addWidget(self.table); self.empty=QLabel('No research matches the current filters.'); layout.addWidget(self.empty)
        self.category.currentIndexChanged.connect(self.category_changed); self.tech.currentIndexChanged.connect(self.refresh); self.timing.currentIndexChanged.connect(self.refresh); self.size.valueChanged.connect(self.refresh)
    def set_data(self,matches,context):
        self.matches=matches; self.context=context; old=self.tech.currentData(); oldcat=self.category.currentData()
        self.category.blockSignals(True)
        self.category.setCurrentIndex(max(0,self.category.findData(oldcat))); self.category.blockSignals(False); self.category_changed(preferred=old)
    def category_changed(self, *_args, preferred=None):
        old=preferred if preferred is not None else self.tech.currentData(); category=self.category.currentData()
        choices=sorted({(r['tech_id'],r['tech_name'],r['category']) for m in self.matches for r in m.researches if category is None or r['category']==category},key=lambda x:(x[1].casefold(),x[2],x[0]))
        self.tech.blockSignals(True); self.tech.clear()
        for tech_id,name,cat in choices:self.tech.addItem(f'{name} ({cat.title()}, ID {tech_id})',(tech_id,name,cat))
        idx=self.tech.findData(old); self.tech.setCurrentIndex(idx if idx>=0 else (0 if choices else -1)); self.tech.blockSignals(False); self.refresh()
    def refresh(self):
        if self.async_request is not None:
            data=self.tech.currentData() or (None,'',None)
            self.async_request('research',{'size':self.size.value(),'tech_id':data[0],'tech':data[1],'category':data[2],'timing':self.timing.currentData()},'research'); return
        self.apply_analysis(None)
    def apply_analysis(self,result):
        data=self.tech.currentData() or (None,'',None); tech_id,name,category=data; key=self.timing.currentData()
        def research(m): return [r for r in m.researches if r.get('tech_id')==tech_id and r['tech_name']==name and (category is None or r.get('category')==category)]
        # Repeated technology occurrences contribute one median per game.
        from statistics import median
        def value(m):
            values=[r[key] for r in research(m) if r[key] is not None]; return median(values) if values else None
        if result is None: groups=batches([m for m in self.matches if value(m) is not None],self.size.value(),value)
        else:
            from app.analytics import Batch
            groups=[Batch(**b) for b in result['trend']]
        draw(self.plot,[(name,groups)]); self.summary.setText(summary(f'{name} ({self.timing.currentText()})',groups,True,self.context))
        rows=(result['table_rows'] if result is not None else [match_columns(m)+[format_time(r[k]) for k in ('clicked_at_ms','started_at_ms','finished_at_ms')] for m in self.matches for r in research(m)])
        fill(self.table,rows,True); self.empty.setVisible(not rows); self.plot.setVisible(bool(rows)); self.summary.setVisible(bool(rows))
        if result is not None:
            quartiles=result['quartiles']; fill(self.quartile_table,[[q['label'],q['n'],q['wins'],f"{q['winrate']:.1f}%" if q['winrate'] is not None else '—'] for q in quartiles])
            self.quartile_plot.clear(); self.quartile_plot.setTitle('Winrate by actual timing range'); self.quartile_plot.setYRange(-8,112)
            if quartiles:
                self.quartile_plot.addItem(pg.BarGraphItem(x=list(range(len(quartiles))),height=[q['winrate'] or 0 for q in quartiles],width=.62,brush='#0f766e'))
                self.quartile_plot.getAxis('bottom').setTicks([[(i,q['label']) for i,q in enumerate(quartiles)]])
                for i,q in enumerate(quartiles):
                    label='no results' if q['winrate'] is None else f"{q['winrate']:.1f}%\nn={q['n']}"
                    item=pg.TextItem(label,anchor=(.5,1),color='#0f172a'); self.quartile_plot.addItem(item); item.setPos(i,min((q['winrate'] or 0)+4,108))
            else:
                self.quartile_plot.getAxis('bottom').setTicks([[]]); self.quartile_plot.setTitle('No valid timing and known-outcome observations')
            w,wn,l,ln=result['winloss']; diff=None if w is None or l is None else w-l
            self.winloss.setText(f'{name} · {self.timing.currentText()} {self.context}\nValid timing median: Wins = {format_time(w)} (n={wn}) vs. Losses = {format_time(l)} (n={ln}) | Wins minus losses: {format_delta(diff)}. Descriptive association; not causal.')
        else:
            self.quartile_table.setRowCount(0); self.quartile_plot.clear(); self.winloss.setText('Research quartiles require async database analysis.')
