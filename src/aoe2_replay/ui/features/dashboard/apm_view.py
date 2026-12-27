from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QCheckBox, QLabel, QComboBox, QPushButton, QSplitter
from PySide6.QtCore import Qt
import pyqtgraph as pg
from aoe2_replay.analytics.analytics import batches, win_loss_metric, apm_buckets
from aoe2_replay.ui.shared.common import chart, draw, set_categorical_bounds, summary, table, fill, spin, BASE_HEADERS, TablePopout
from aoe2_replay.ui.shared.formatting import match_columns

class ApmView(QWidget):
    def __init__(self):
        super().__init__(); self.matches=[]; self.context=''; self.async_request=None; layout=QVBoxLayout(self)
        splitter=QSplitter(); self.splitter=splitter; splitter.setOrientation(Qt.Orientation.Vertical); layout.addWidget(splitter,1)
        top=QWidget(); top_layout=QVBoxLayout(top); controls=QHBoxLayout(); top_layout.addLayout(controls); self.size=spin(); controls.addWidget(self.size)
        self.grouping=QComboBox(); self.grouping.addItems(['Group by Chronological Batches','Group by Elo Brackets']); controls.addWidget(self.grouping); self.metrics=[]
        for label,key in [('Median APM','apm_median'),('Median eAPM','eapm_median'),('Max APM','apm_max'),('Efficiency (%)','apm_efficiency')]:
            box=QCheckBox(label); box.setChecked(key in ('apm_median','eapm_median')); controls.addWidget(box); box.toggled.connect(self.update_trend); self.metrics.append((box,key))
        self.plot=chart(); top_layout.addWidget(self.plot); self.summary=QLabel(); self.summary.setWordWrap(True); top_layout.addWidget(self.summary)
        bucket_controls=QHBoxLayout(); bucket_controls.addWidget(QLabel('Winrate by speed bucket (known outcomes)'))
        self.bucket_metric=QComboBox(); self.bucket_metric.addItem('eAPM buckets','eapm'); self.bucket_metric.addItem('APM buckets','apm'); bucket_controls.addWidget(self.bucket_metric)
        self.bucket_popout_button=QPushButton('Open bucket table'); bucket_controls.addWidget(self.bucket_popout_button); top_layout.addLayout(bucket_controls)
        self.winrate_plot=pg.PlotWidget(); self.winrate_plot.setBackground('w'); self.winrate_plot.setYRange(-8,112); self.winrate_plot.setLabel('left','Winrate (%)'); self.winrate_plot.setMinimumHeight(150); top_layout.addWidget(self.winrate_plot)
        self.correlation=table(['Speed bucket','Known results (n)','Winrate']); top_layout.addWidget(self.correlation)
        self.correlation_summary=QLabel(); self.correlation_summary.setWordWrap(True); top_layout.addWidget(self.correlation_summary)
        self.table=table(BASE_HEADERS+['APM Min','APM Median','APM Max','eAPM Min','eAPM Median','eAPM Max','Efficiency %']); self.popout=None
        self.bucket_popout=None; self.bucket_popout_button.clicked.connect(self.open_bucket_popout)
        history=QWidget(); history_layout=QVBoxLayout(history); self.popbutton=QPushButton('Open match history'); self.popbutton.clicked.connect(self.open_popout); history_layout.addWidget(self.popbutton); history_layout.addWidget(self.table)
        splitter.addWidget(top); splitter.addWidget(history); splitter.setStretchFactor(0,3); splitter.setStretchFactor(1,2)
        self.size.valueChanged.connect(self.update_trend); self.bucket_metric.currentIndexChanged.connect(self.update_trend); self.grouping.currentIndexChanged.connect(self.update_trend)
    def open_popout(self):
        if self.popout is None:
            self.popout=TablePopout(self.table,self); self.popout.finished.connect(lambda *_: setattr(self,'popout',None))
        self.popout.update_rows(self.table); self.popout.show(); self.popout.raise_()
    def open_bucket_popout(self):
        if self.bucket_popout is None:
            self.bucket_popout=TablePopout(self.correlation,self); self.bucket_popout.setWindowTitle('APM bucket winrates'); self.bucket_popout.finished.connect(lambda *_: setattr(self,'bucket_popout',None))
        self.bucket_popout.update_rows(self.correlation); self.bucket_popout.show(); self.bucket_popout.raise_()
    def set_data(self,matches,context):
        self.matches=matches; self.context=context
        if self.async_request is None:
            def val(m,k):
                v=m.apm.get(k); return '—' if v is None else round(v*100,1) if k=='apm_efficiency' else v
            fill(self.table,[match_columns(m)+[val(m,k) for k in ('apm_min','apm_median','apm_max','eapm_min','eapm_median','eapm_max','apm_efficiency')] for m in matches],True)
            if self.popout is not None: self.popout.update_rows(self.table)
        self.update_trend()
    def update_trend(self):
        if self.async_request is not None:
            self.async_request('apm',{'size':self.size.value(),'metrics':[key for box,key in self.metrics if box.isChecked()],'bucket':self.bucket_metric.currentData(),'grouping':self.grouping.currentIndex()},'apm'); return
        self.apply_analysis(None)
    def apply_analysis(self,result):
        series=[]
        for box,key in self.metrics:
            if box.isChecked():
                if result is None:
                    def value(m,k=key):
                        v=m.apm.get(k); return v*100 if v is not None and k=='apm_efficiency' else v
                    groups=batches([m for m in self.matches if m.apm.get(key) is not None],self.size.value(),value)
                else:
                    from aoe2_replay.analytics.analytics import Batch
                    groups=[Batch(**b) for b in result['series'].get(key,[])]
                series.append((box.text(),groups))
        if result is not None:
            fill(self.table,result['table_rows'],True)
            if self.popout is not None: self.popout.update_rows(self.table)
        if result is not None and self.grouping.currentIndex()==1:
            bracket_series=result['brackets']; self.plot.clear(); self.plot.addLegend(clear=True); self.plot.setLabel('bottom','Starting Elo bracket')
            colors={'apm_median':'#2563eb','eapm_median':'#059669','apm_max':'#d97706','apm_efficiency':'#be185d'}
            names={key:next((box.text() for box,k in self.metrics if k==key),key) for key in bracket_series}
            for idx,(key,groups) in enumerate(bracket_series.items()):
                values=[g['value'] for g in groups]; color=colors.get(key,'#64748b')
                self.plot.plot(list(range(len(groups))),[v if v is not None else float('nan') for v in values],pen=pg.mkPen(color,width=2),symbol='o',symbolBrush=color,name=names[key])
                for i,g in enumerate(groups):
                    if g['value'] is None: continue
                    spot=pg.ScatterPlotItem(size=14,brush=color,pen=pg.mkPen('w'),hoverable=True,tip=lambda x,y,data:str(data))
                    spot.setData([i],[g['value']],data=[f"{g['label']} | {names[key]}: {g['value']:.1f} | n={g['n']} (unrated excluded)"]); self.plot.addItem(spot)
            first=next(iter(bracket_series.values()),[]); self.plot.getAxis('bottom').setTicks([[(i,g['label']) for i,g in enumerate(first)]])
            set_categorical_bounds(self.plot,len(first))
            lines=[]
            for key,groups in bracket_series.items():
                lines.append(key+': '+', '.join('{} {} (n={})'.format(g['label'],g['value'] if g['value'] is not None else '—',g['n']) for g in groups))
            self.summary.setText(('\n'.join(lines) or 'No rated samples.')+'\nUnrated records excluded from Elo brackets.')
        else: draw(self.plot,series); self.summary.setText('\n'.join(summary(name,b,False,self.context) for name,b in series) or 'Select a metric.')
        buckets=apm_buckets(self.matches,self.bucket_metric.currentData()) if result is None else result['buckets']; fill(self.correlation,[[label,n,'—' if rate is None else f'{rate:.1f}%'] for label,n,rate in buckets])
        if self.bucket_popout is not None: self.bucket_popout.update_rows(self.correlation)
        self.winrate_plot.clear(); self.winrate_plot.setYRange(-8,112); self.winrate_plot.addItem(pg.BarGraphItem(x=list(range(len(buckets))),height=[rate or 0 for _,_,rate in buckets],width=.6,brush='#2563eb'))
        self.winrate_plot.getAxis('bottom').setTicks([[(i,label) for i,(label,_,_) in enumerate(buckets)]])
        for i,(label,n,rate) in enumerate(buckets):
            text='no results' if rate is None else f'{rate:.1f}% (n={n})'
            item=pg.TextItem(text,anchor=(.5,1),color='#111827'); self.winrate_plot.addItem(item); item.setPos(i,min((rate or 0)+4,108))
        parts=[]
        for key,label in [('apm_median','Median APM'),('eapm_median','Median eAPM')]:
            w,wn,l,ln=win_loss_metric(self.matches,key) if result is None else result['winloss'][key]; parts.append(f'{label}: Wins = {w if w is not None else "—"} (n={wn}) vs. Losses = {l if l is not None else "—"} (n={ln})')
        self.correlation_summary.setText(' | '.join(parts)+'. Descriptive association; does not imply causation.')
