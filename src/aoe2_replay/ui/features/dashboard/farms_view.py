from aoe2_replay.ui.shared.formatting import format_time
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QLabel, QStackedWidget
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from aoe2_replay.analytics.analytics import batches, farm_value, farm_batch_winrates, farm_win_loss_values
from aoe2_replay.analytics.dashboard import farm_statistics
from aoe2_replay.ui.shared.common import chart, draw, draw_brackets, summary, table, fill, spin, person

class FarmsView(QWidget):
    def __init__(self):
        super().__init__(); self.matches=[]; self.context=''; self.index=0; self.async_request=None; self.farm_stats=None
        outer=QVBoxLayout(self); self.stack=QStackedWidget(); outer.addWidget(self.stack)
        single=QWidget(); s=QVBoxLayout(single); self.stack.addWidget(single)
        nav=QHBoxLayout(); s.addLayout(nav)
        self.prev=QPushButton('← Previous Game'); self.next=QPushButton('Next Game →'); self.selector=QComboBox(); cross=QPushButton('Cross-Game Analysis →')
        for w in (self.prev,self.selector,self.next,cross): nav.addWidget(w)
        self.header=QLabel(); self.header.setWordWrap(True); self.header.setStyleSheet('background: #eef4fa; border-left: 5px solid #2563eb; padding: 14px; border-radius: 6px;'); s.addWidget(self.header)
        self.table=table(['Farm #','Timing','Since previous farm','Delta vs filtered median (s)']); s.addWidget(self.table)
        trend=QWidget(); t=QVBoxLayout(trend); self.stack.addWidget(trend)
        controls=QHBoxLayout(); t.addLayout(controls); back=QPushButton('← Back to Match View'); self.metric_selector=QComboBox(); self.metric_selector.addItems([*(f'Farm #{n}' for n in range(1,16)),'Average of Farms 1–15']); self.size=spin()
        self.grouping=QComboBox(); self.grouping.addItems(['Group by Chronological Batches','Group by Elo Brackets'])
        for w in (back,self.metric_selector,self.size,self.grouping): controls.addWidget(w)
        self.plot=chart(True); t.addWidget(QLabel('Lower line = faster farm placement')); t.addWidget(self.plot); self.summary=QLabel(); self.summary.setWordWrap(True); t.addWidget(self.summary)
        t.addWidget(QLabel('Batch winrate (games with this farm timing and a known outcome)')); self.winplot=chart(); t.addWidget(self.winplot); self.winsummary=QLabel(); self.winsummary.setWordWrap(True); t.addWidget(self.winsummary)
        self.prev.clicked.connect(lambda: self.move(-1)); self.next.clicked.connect(lambda: self.move(1)); self.selector.currentIndexChanged.connect(self.selected); cross.clicked.connect(lambda: self.stack.setCurrentIndex(1)); back.clicked.connect(lambda: self.stack.setCurrentIndex(0)); self.metric_selector.currentIndexChanged.connect(self.update_trend); self.size.valueChanged.connect(self.update_trend); self.grouping.currentIndexChanged.connect(self.update_trend)
    def set_data(self, matches, context):
        self.matches=matches; self.context=context; self.index=0; self.farm_stats=None; self.selector.blockSignals(True); self.selector.clear()
        for i,m in enumerate(matches): self.selector.addItem(f'#{i+1} | {m.played_at} | {person(m.player)} vs {", ".join(person(o) for o in m.opponents) or "Unknown"} | {format_time(m.duration_ms)}')
        self.selector.blockSignals(False); self._active_selector_index=-1
        for i in range(self.selector.count()):
            self.selector.setItemData(i,self.selector.itemText(i),Qt.ItemDataRole.UserRole); self.style_match_item(i,False)
        self.update_active_match(self.selector.currentIndex()); self.update_single(); self.update_trend()
    def move(self, n): self.selector.setCurrentIndex(self.selector.currentIndex()+n)
    def selected(self, i): self.index=max(i,0); self.update_active_match(i); self.update_single()
    def style_match_item(self,index,highlighted):
        if index<0 or index>=self.selector.count():return
        base=self.selector.itemData(index,Qt.ItemDataRole.UserRole)
        item=self.selector.model().item(index)
        self.selector.setItemText(index,('▶ ' if highlighted else '')+base)
        if item is not None:
            font=QFont(item.font()); font.setBold(highlighted); item.setFont(font)
            item.setBackground(QBrush(QColor('#dbeafe' if highlighted else '#ffffff')))
    def update_active_match(self,active):
        old=getattr(self,'_active_selector_index',-1)
        if old!=active:
            if old>=0:self.style_match_item(old,False)
            if active>=0:self.style_match_item(active,True)
        self._active_selector_index=active
        accent='#94a3b8'
        if active>=0 and active<len(self.matches): accent={1:'#16a34a',0:'#dc2626',None:'#64748b'}.get(self.matches[active].player.winner,'#64748b')
        self.header.setStyleSheet(f'background: #eef4fa; border-left: 5px solid {accent}; padding: 14px; border-radius: 6px;')
    def update_single(self):
        self.prev.setEnabled(bool(self.matches) and self.index>0); self.next.setEnabled(bool(self.matches) and self.index<len(self.matches)-1)
        if not self.matches: self.header.setText('No matches for the current filters.'); fill(self.table,[]); return
        m=self.matches[self.index]; self.header.setText(f'{person(m.player)}\n{m.map_name}  |  {m.played_at}  |  Duration {format_time(m.duration_ms)}\nvs  {"; ".join(person(o) for o in m.opponents) or "Unknown opponent"}')
        rows=[]; previous=None
        stats = self.farm_stats if self.farm_stats is not None else (
            farm_statistics(self.matches) if self.async_request is None else None
        )
        for number, value in sorted(m.farms.items()):
            if stats is not None: med,n=stats[number]
            else: med,n=None,0
            rows.append([number,format_time(value),f'{(value-previous)/1000:+.1f}s' if previous is not None else '—',f'{(value-med)/1000:+.1f} (n={n})' if med is not None else '—']); previous=value
        fill(self.table,rows)
    def update_trend(self):
        if self.async_request is not None:
            self.async_request('farm',{'size':self.size.value(),'farm_no':self.metric_selector.currentIndex()+1 if self.metric_selector.currentIndex()<15 else None,'grouping':self.grouping.currentIndex()},'farm'); return
        self.apply_analysis(None)
    def apply_analysis(self,result):
        idx=self.metric_selector.currentIndex(); number=idx+1 if idx<15 else None
        value=lambda m: farm_value(m, number)
        name=self.metric_selector.currentText()
        if result is None:
            groups=batches(self.matches,self.size.value(),value); wr=farm_batch_winrates(self.matches,self.size.value(),number); w,wn,l,ln=farm_win_loss_values(self.matches,number)
        else:
            from aoe2_replay.analytics.analytics import Batch
            groups=[Batch(**b) for b in result['trend']]; wr=[Batch(**b) for b in result['winrate']]; w,wn,l,ln=result['winloss']
            self.farm_stats={int(k):(v[0],v[1]) for k,v in result['farm_stats'].items()}
            self.update_single()
        if result is not None and self.grouping.currentIndex()==1:
            groups=result['brackets']; draw_brackets(self.plot,groups,time_axis=True,name=name)
            self.summary.setText(f'{name} by Elo bracket {self.context} | Unrated records excluded: '+', '.join(f"{g['label']} {format_time(g['value'])} (n={g['n']})" for g in groups))
        else:
            draw(self.plot,[(name,groups)]); self.summary.setText(summary(name,groups,True,self.context))
        draw(self.winplot,[('Winrate (%)',wr)])
        delta='—' if w is None or l is None else f'{(w-l)/1000:+.0f}s'
        self.winsummary.setText(f'{name} median: Wins = {format_time(w)} (n={wn}) vs. Losses = {format_time(l)} (n={ln}) | Wins minus losses: {delta}. Descriptive association; does not imply causation.')
