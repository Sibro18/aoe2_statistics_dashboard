"""AoE2 replay analytics desktop entry point."""
import argparse
import sqlite3
import sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox, QFileDialog, QMessageBox, QStackedWidget, QSpinBox, QCheckBox
from aoe2_replay.storage.reader import Filters
from aoe2_replay.storage.writer import DEFAULT_DB
from aoe2_replay.desktop.jobs import JobRunner, match_from_dict
from aoe2_replay.desktop.farms_view import FarmsView
from aoe2_replay.desktop.apm_view import ApmView
from aoe2_replay.desktop.research_view import ResearchView

class MainWindow(QMainWindow):
    def __init__(self, path):
        super().__init__(); self.path=Path(path); self.pending_path=None; self.jobs=JobRunner(self); self.request_generation=None; self.player_rows=[]; self.pending_jobs=set(); self.deferred_views={}; self.has_valid_player=False; self.setWindowTitle('AoE2 Replay Analytics'); self.resize(1350,850)
        root=QWidget(); self.setCentralWidget(root); layout=QVBoxLayout(root); self.setStyleSheet('QMainWindow, QWidget { background: #f7f9fc; color: #172033; font-size: 10pt; } QComboBox, QSpinBox { background: #ffffff; padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 5px; min-height: 22px; } QComboBox:hover, QSpinBox:hover { border-color: #3b82f6; } QComboBox::drop-down { border: 0px; width: 20px; } QTableWidget { background: #ffffff; alternate-background-color: #f1f5f9; color: #172033; gridline-color: #dbe3ee; selection-background-color: #dbeafe; selection-color: #172033; border: 1px solid #d6deea; border-radius: 5px; } QHeaderView::section { background: #e8eef6; color: #263449; padding: 5px; border: 0; border-right: 1px solid #d2dbe7; border-bottom: 1px solid #c7d2e0; font-weight: 600; } QPushButton { padding: 5px 9px; border: 1px solid #cbd5e1; border-radius: 5px; background: #ffffff; color: #1e293b; } QPushButton:hover { background: #e8f0fb; border-color: #94a3b8; }')
        source=QHBoxLayout(); layout.addLayout(source); source.addWidget(QLabel('Database:')); self.path_label=QLabel(str(self.path)); self.path_label.setTextInteractionFlags(self.path_label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse); source.addWidget(self.path_label,1); browse=QPushButton('Browse…'); source.addWidget(browse); browse.clicked.connect(self.browse)
        controls=QGridLayout(); layout.addLayout(controls)
        self.player=QComboBox(); self.map=QComboBox(); self.civ=QComboBox(); self.opponent=QComboBox(); self.sort=QComboBox(); self.sort.addItems(['Date: Newest First (DESC)','Date: Oldest First (ASC)'])
        self.mode=QComboBox(); self.mode.addItem('All Modes',None); self.mode.addItem('1v1','1v1'); self.mode.addItem('Team','team')
        self.result=QComboBox(); self.result.addItem('All Results',None); self.result.addItem('Wins Only',1); self.result.addItem('Losses Only',0)
        self.duration=QComboBox(); self.duration.addItem('All Durations',None); self.duration.addItem('< 20 min (Early/Rush)','short'); self.duration.addItem('20–35 min (Castle)','medium'); self.duration.addItem('> 35 min (Imperial)','long')
        self.min_elo=QSpinBox(); self.min_elo.setRange(0,3000); self.min_elo.setValue(0); self.max_elo=QSpinBox(); self.max_elo.setRange(0,3000); self.max_elo.setValue(3000); self.include_unrated=QCheckBox('Include unrated'); self.include_unrated.setChecked(True)
        filter_widgets=[('Player',self.player),('Map',self.map),('Player civ',self.civ),('Opponent civ',self.opponent),('Mode',self.mode),('Result',self.result),('Duration',self.duration),('Sort',self.sort),('Min Elo',self.min_elo),('Max Elo',self.max_elo),('',self.include_unrated)]
        for i,(label,w) in enumerate(filter_widgets):
            row=i//4; col=(i%4)*2
            controls.addWidget(QLabel(label),row,col); controls.addWidget(w,row,col+1)
        self.count=QLabel('Filtered matches: 0 / 0'); controls.addWidget(self.count,1,8,1,2); self.status=QLabel(''); controls.addWidget(self.status,3,0,1,12); reset=QPushButton('Reset Filters'); controls.addWidget(reset,1,10,1,1); reset.clicked.connect(self.reset)
        self.global_filter_widgets=[self.player,self.map,self.civ,self.opponent,self.mode,self.result,self.duration,self.sort,self.min_elo,self.max_elo,self.include_unrated,reset]
        navigation=QHBoxLayout(); layout.addLayout(navigation); self.stack=QStackedWidget(); self.farms=FarmsView(); self.apm=ApmView(); self.research=ResearchView()
        for view in (self.farms,self.apm,self.research): view.async_request=self.request_analysis
        for i,(name,view) in enumerate([('Farm Timings',self.farms),('APM & eAPM',self.apm),('Research Timings',self.research)]):
            b=QPushButton(name); navigation.addWidget(b); b.clicked.connect(lambda checked=False,index=i: self.stack.setCurrentIndex(index)); self.stack.addWidget(view)
        units=QPushButton('Units — Coming Soon'); units.setEnabled(False); navigation.addWidget(units); layout.addWidget(self.stack,1)
        self.player.currentIndexChanged.connect(self.player_changed)
        for w in (self.map,self.civ,self.opponent,self.sort,self.mode,self.result,self.duration): w.currentIndexChanged.connect(self.refresh)
        for w in (self.min_elo,self.max_elo): w.valueChanged.connect(self.refresh)
        self.include_unrated.toggled.connect(self.refresh)
        self.filter_timer=QTimer(self); self.filter_timer.setSingleShot(True); self.filter_timer.setInterval(150); self.filter_timer.timeout.connect(self.dispatch_filter_request); self.pending_action='filters'
        self.jobs.signals.complete.connect(self.job_complete); self.open_db(self.path)
    def browse(self):
        path,_=QFileDialog.getOpenFileName(self,'Select replay database',str(self.path.parent),'SQLite database (*.db *.sqlite *.sqlite3);;All files (*)')
        if path: self.open_db(path)
    def open_db(self,path):
        self.filter_timer.stop()
        self.jobs.invalidate(('main','farm','apm','research','research_options'))
        self.pending_jobs.clear(); self.deferred_views.clear(); self.clear_busy()
        self.pending_path=Path(path); self.current_operation='players'; self.mark_busy('main','Checking database…'); self.request_generation=self.jobs.submit(self.pending_path,'players',{})
        for widget in self.global_filter_widgets: widget.setEnabled(False)
    def populate(self,widget,label,values):
        selected=widget.currentData()
        widget.blockSignals(True); widget.clear(); widget.addItem(label,None)
        for value in sorted(set(values),key=str.casefold): widget.addItem(value,value)
        if selected is not None:
            index=widget.findData(selected)
            if index>=0: widget.setCurrentIndex(index)
        widget.blockSignals(False)
    def reset(self):
        for w in (self.map,self.civ,self.opponent,self.sort,self.mode,self.result,self.duration): w.blockSignals(True); w.setCurrentIndex(0); w.blockSignals(False)
        self.min_elo.setValue(0); self.max_elo.setValue(3000); self.include_unrated.setChecked(True)
        self.refresh()
    def show_busy(self,message='Updating…'):
        self.status.setText(message)
        if QApplication.overrideCursor() is None: QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    def clear_busy(self):
        if not self.pending_jobs:
            self.status.clear()
            if QApplication.overrideCursor() is not None: QApplication.restoreOverrideCursor()
    def mark_busy(self,channel,message):
        self.pending_jobs.add(channel); self.status.setText(message)
        if QApplication.overrideCursor() is None: QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    def job_complete(self,channel,generation,result,error):
        if generation != self.jobs.generations.get(channel): return
        self.pending_jobs.discard(channel); self.clear_busy()
        if channel=='main' and self.current_operation=='players':
            for widget in self.global_filter_widgets: widget.setEnabled(True)
        if error:
            if channel=='main' and self.current_operation=='players': self.pending_path=None
            self.status.setText(f'Query failed: {error}'); return
        if channel=='research_options':
            self.research.apply_choices(result)
            return
        if channel in ('farm','apm','research'):
            {'farm':self.farms,'apm':self.apm,'research':self.research}[channel].apply_analysis(result); return
        if generation != self.request_generation: return
        if self.current_operation == 'players':
            self.path=self.pending_path; self.pending_path=None; self.path_label.setText(str(self.path))
            self.player_rows=result; self.player.blockSignals(True); self.player.clear()
            if result: self.player.addItem('All Players (Population)',-1)
            for p in result: self.player.addItem(f"{p['current_name']} ({p['games']} games)",p['id'])
            selected=next((i+1 for i,p in enumerate(result) if p['current_name'].casefold()=='sibro'),1); self.player.setCurrentIndex(selected if result else -1); self.player.blockSignals(False)
            self.player_changed()
            return
        if self.current_operation == 'options':
            self.populate(self.map,'All Maps',result['maps']); self.populate(self.civ,'All Civs',result['civs']); self.populate(self.opponent,'All Opponent Civs',result['opponents']); self.pending_action='filters'; self.refresh(); return
        matches=[match_from_dict(m) for m in result]
        total=(sum(r['games'] for r in self.player_rows) if self.player.currentData()==-1 else next((r['games'] for r in self.player_rows if r['id']==self.player.currentData()),0))
        self.deferred_views.clear()
        self.show_matches(matches,total)
    def player_changed(self):
        if self.pending_path is not None:return
        if self.player.currentData() is None:
            self.has_valid_player=False
            self.jobs.invalidate(('farm','apm','research','research_options'))
            for channel in ('farm','apm','research','research_options'): self.pending_jobs.discard(channel)
            for widget,label in ((self.map,'All Maps'),(self.civ,'All Civs'),(self.opponent,'All Opponent Civs')): self.populate(widget,label,[])
            for widget in (self.mode,self.result,self.duration,self.sort): widget.setCurrentIndex(0)
            self.show_matches([],0); self.clear_busy(); return
        self.queue_filter_request('player')
    def refresh(self):
        if self.pending_path is not None:return
        if self.player.currentData() is None: return
        self.queue_filter_request('filters')
    def queue_filter_request(self, action):
        if action=='player': self.pending_action='player'
        elif self.pending_action!='player' and self.current_operation!='options': self.pending_action='filters'
        self.jobs.invalidate(('main','farm','apm','research','research_options'))
        self.pending_jobs.clear(); self.mark_busy('main','Updating filters…')
        self.filter_timer.start()
    def dispatch_filter_request(self):
        if self.pending_path is not None or self.player.currentData() is None:return
        self.has_valid_player=True
        self.jobs.invalidate(('farm','apm','research','research_options'))
        for channel in ('farm','apm','research','research_options'): self.pending_jobs.discard(channel)
        p=self.player.currentData(); p=None if p==-1 else p; filters=Filters(p,self.map.currentData(),self.civ.currentData(),self.opponent.currentData(),self.sort.currentIndex()==0,self.mode.currentData(),self.result.currentData(),self.duration.currentData(),self.min_elo.value(),self.max_elo.value(),self.include_unrated.isChecked())
        self.current_filters=filters
        if self.pending_action=='player':
            self.mark_busy('main','Loading filter choices…'); self.current_operation='options'; self.request_generation=self.jobs.submit(self.path,'options',{'player_id':p})
        else:
            self.mark_busy('main','Loading matches…'); self.current_operation='matches'; self.request_generation=self.jobs.submit(self.path,'matches',{'filters':filters.__dict__})
    def show_matches(self,matches,total):
        population=self.player.currentData()==-1
        self.count.setText(f'Filtered player-games: {len(matches)} / {total}' if population else f'Filtered matches: {len(matches)} / {total}')
        if not matches:
            self.jobs.invalidate(('research','research_options'))
            self.pending_jobs.discard('research'); self.pending_jobs.discard('research_options')
        who=self.player.currentText(); elo=f'{self.min_elo.value()}–{self.max_elo.value()} Elo'+(' + unrated' if self.include_unrated.isChecked() else '')
        context=f'[{who} | {elo} | {self.civ.currentText()} | {self.map.currentText()} | vs {self.opponent.currentText()} | {self.mode.currentText()} | {self.result.currentText()} | {self.duration.currentText()}]'
        for view in (self.farms,self.apm,self.research): view.set_data(matches,context)
    def request_analysis(self,kind,payload,channel):
        if self.jobs.closed or not self.has_valid_player:return
        if kind=='research_options':
            self.jobs.invalidate(('research',)); self.pending_jobs.discard('research')
        filter_values=dict(self.current_filters.__dict__)
        if kind in ('research','research_options'):
            epoch=payload.get('unit_epoch'); unit=payload.get('unit_name')
            active=epoch is not None or unit is not None
            filter_values.update(unit_epoch=epoch,unit_name=unit,unit_rank=payload.get('unit_rank') if active else None)
            if kind=='research_options': payload['suggestion_rank']=payload.get('unit_rank')
        payload['filters']=filter_values
        if 'main' in self.pending_jobs:
            self.deferred_views[channel]=(kind,payload); return
        self.mark_busy(channel,'Recalculating '+channel+'…')
        operation='research_options' if kind=='research_options' else 'analytics'
        self.jobs.submit(self.path,operation,{'kind':kind,**payload},channel=channel)
    def closeEvent(self,event):
        self.jobs.close()
        self.pending_jobs.clear()
        while QApplication.overrideCursor() is not None: QApplication.restoreOverrideCursor()
        super().closeEvent(event)

def main():
    parser=argparse.ArgumentParser(description='Browse AoE2 replay analytics')
    parser.add_argument('--db',default=str(DEFAULT_DB),help='Schema 7 SQLite database path'); args=parser.parse_args()
    app=QApplication(sys.argv); window=MainWindow(args.db); window.show(); return app.exec()

if __name__=='__main__': raise SystemExit(main())
