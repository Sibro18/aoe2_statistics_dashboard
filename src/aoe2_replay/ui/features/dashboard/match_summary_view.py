"""Four-table roster comparison for one selected game."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QHeaderView, QLabel, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QSizePolicy
from aoe2_replay.ui.shared.formatting import format_time

class SummaryItem(QTableWidgetItem):
    def __init__(self, text, raw=None):
        super().__init__(text); self.raw=raw
    def __lt__(self, other):
        right=getattr(other,'raw',None)
        if self.raw is None: return False
        if right is None: return True
        try:
            if isinstance(self.raw, tuple):
                left_key=tuple(float('inf') if value is None else value for value in self.raw)
                right_key=tuple(float('inf') if value is None else value for value in right)
                return left_key < right_key
            return self.raw < right
        except TypeError: return str(self.raw).casefold() < str(right).casefold()

class MatchSummaryView(QWidget):
    def __init__(self):
        super().__init__(); self.matches=[]
        layout=QVBoxLayout(self); self.selector=QComboBox(); layout.addWidget(self.selector)
        self.header=QLabel('Choose a match from the filtered list.'); layout.addWidget(self.header)
        self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setSizeAdjustPolicy(QScrollArea.SizeAdjustPolicy.AdjustIgnored); self.scroll.setMinimumHeight(300); self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored); layout.addWidget(self.scroll,1)
        body=QWidget(); body.setMinimumSize(0,0); self.tables_layout=QVBoxLayout(body); self.scroll.setWidget(body); self.tables={}
        for key,title in [('research','Research timings'),('farms','Farm placements (estimated)'),('units','Units by age (requested queue amounts)'),('apm','APM')]:
            self.tables_layout.addWidget(QLabel(title)); t=QTableWidget(); t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); t.setMinimumHeight(260); t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded); t.setSortingEnabled(True); t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents); self.tables_layout.addWidget(t); self.tables[key]=t
    def set_matches(self,matches):
        self.matches=list(matches); self.selector.blockSignals(True); self.selector.clear()
        for m in self.matches: self.selector.addItem(f"{m.played_at} · {m.player.name} vs {', '.join(o.name for o in m.opponents) or 'Unknown'}",m.match_id)
        for t in self.tables.values(): t.clearContents(); t.setRowCount(0)
        self.result=None
        self.selector.blockSignals(False)
        self.header.setText('Loading match comparison…' if self.matches else 'No matches for the current filters.')
        return self.selector.currentData()
    def clear_summary(self, message='Loading match comparison…'):
        for table in self.tables.values():
            table.clearContents(); table.setRowCount(0); table.setColumnCount(0)
        self.header.setText(message)
    def set_summary(self,data):
        if not data: self.header.setText('Match details unavailable.'); return
        self.header.setText(f"{data['played_at']} · {data['map_name'] or 'Unknown map'} · {format_time(data['duration_ms'])} · {data['match_type']} · {'rated' if data['is_rated'] else 'unrated'}\n" + ' | '.join(f"P{p['player_number']} {p['current_name']} · {p['civ_name'] or 'Unknown civ'} · Elo {p['elo_start'] if p['elo_start'] is not None else 'unknown'}" for p in data['roster']))
        def display(c, timing=False, percent=False):
            v=c['value']; med=c['median']; diff=c['diff']; band=c['elo_band']; n=c['n']
            text=(format_time(v) if timing and v is not None else f'{v*100:.1f}%' if percent and v is not None else f'{v:.1f}' if isinstance(v,float) else str(v) if v is not None else '—')
            if diff is not None:
                delta=(f'{diff*100:+.1f} pp' if percent else f'{diff:+.1f}') if not timing else f'{"−" if diff<0 else "+"}{format_time(abs(diff))}{" earlier" if diff<0 else " later" if diff>0 else ""}'
                text+=f' ({delta})'
            tip='No comparison: selected value is missing.' if v is None else 'No comparison: player is unrated or has no replay-derived starting Elo.'
            if med is not None:
                definition='Actual minus rated player-game median in percentage points' if percent else 'Actual minus rated player-game median'
                baseline=f'{med*100:.1f}%' if percent else format_time(med) if timing else f'{med:.1f}'
                tip=f"{definition}; inclusive replay-derived starting Elo {band[0]}–{band[1]}, median {baseline}, n={n}. Stored replay Elo may differ from external ratings."
            elif band is not None and v is not None: tip=f"No rated player-game observations for this metric in inclusive replay-derived starting Elo {band[0]}–{band[1]} (n=0). Stored replay Elo may differ from external ratings."
            sort_value = (v, diff) if v is not None else None
            return text,tip,sort_value
        def fill(key,headers,rows):
            t=self.tables[key]; t.clear(); t.setColumnCount(len(headers)); t.setHorizontalHeaderLabels(headers); t.setRowCount(len(rows))
            t.setSortingEnabled(False)
            for i,row in enumerate(rows):
                for j,cell in enumerate(row):
                    text,tip,raw=(cell if len(cell)==3 else (*cell,None)) if isinstance(cell,tuple) else (str(cell),'',str(cell).casefold())
                    item=SummaryItem(text,raw); item.setToolTip(tip); item.setData(Qt.ItemDataRole.UserRole,raw); t.setItem(i,j,item)
            t.setSortingEnabled(True)
        people=data['roster']; research_headers=['Research']+[f"P{p['player_number']} {p['current_name']} clicked (diff)" for p in people]+[f"P{p['player_number']} {p['current_name']} finished (diff)" for p in people]
        fill('research',research_headers,[[r['name']]+[display(p['clicked'],True) for p in r['players']]+[display(p['finished'],True) for p in r['players']] for r in data['research']])
        farm_headers=['Farm']+[f"P{p['player_number']} {p['current_name']} (diff)" for p in people]
        fill('farms',farm_headers,[[(f"Farm {f['number']}",'',f['number'])]+[display(p['timing'],True) for p in f['players']] for f in data['farms']])
        age_order={'dark':0,'feudal':1,'castle':2,'imperial':3}
        unit_keys=sorted({(u['epoch_name'],u['rank']) for p in data['units'] for u in p['entries']},key=lambda x:(age_order.get(str(x[0]).casefold().split()[0],99),str(x[0]).casefold(),x[1]))
        unit_headers=['Age','Rank']+[f"P{p['number']} {p['name']}" for p in data['units']]
        unit_rows=[]
        for age,rank in unit_keys:
            row=[age,(str(rank),'',rank)]
            for player in data['units']:
                unit=next((u['unit_name'] for u in player['entries'] if u['epoch_name']==age and u['rank']==rank),None)
                row.append(unit or '—')
            unit_rows.append(row)
        fill('units',unit_headers,unit_rows)
        fill('apm',['Metric']+[f"P{p['player_number']} {p['current_name']} (diff)" for p in people],[[a['metric']]+[display(p['value'],percent=a['metric']=='apm_efficiency') for p in a['players']] for a in data['apm']])
