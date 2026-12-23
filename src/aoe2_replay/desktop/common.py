from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QSpinBox, QDialog, QVBoxLayout, QPushButton
from PySide6.QtCore import QTimer
from shiboken6 import isValid
import pyqtgraph as pg
from aoe2_replay.analytics.analytics import format_time, format_delta

class TimeAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        return [format_time(v) for v in values]


class SortableItem(QTableWidgetItem):
    def __lt__(self, other):
        left=self.data(Qt.ItemDataRole.UserRole); right=other.data(Qt.ItemDataRole.UserRole)
        # Keep a total order even when a column mixes values and NULLs. NULLs
        # sort after known values ascending (and before them descending).
        return _sort_key(left, self.text()) < _sort_key(right, other.text())


def _sort_key(value, fallback):
    if value is None:
        return (1, 0, '')
    if isinstance(value, bool):
        return (0, 0, int(value))
    if isinstance(value, (int, float)):
        return (0, 0, value)
    if isinstance(value, (tuple, list)):
        # Multi-opponent Elo is compared numerically and deterministically.
        return (0, 1, tuple(_sort_key(v, '') for v in value))
    return (0, 2, str(value).casefold())


def chart(time_axis=False):
    axes = {'left': TimeAxis(orientation='left')} if time_axis else None
    plot = pg.PlotWidget(axisItems=axes)
    plot.setBackground('w')
    plot.showGrid(x=True, y=True, alpha=.2)
    for axis_name in ('left','bottom'):
        axis=plot.getAxis(axis_name); axis.setPen(pg.mkPen('#64748b')); axis.setTextPen(pg.mkPen('#334155'))
        axis.enableAutoSIPrefix(False)
    plot.setLabel('bottom', 'Chronological batch')
    plot.setMinimumHeight(170)
    return plot


def draw(plot, series):
    plot.clear()
    plot.setLabel('bottom', 'Chronological batch')
    plot.addLegend(clear=True)
    colors = ['#2563eb', '#d97706', '#059669', '#be185d']
    for index, (name, batches) in enumerate(series):
        points = [b for b in batches if b.value is not None]
        if not points: continue
        xs = [b.index - 1 for b in points]
        plot.plot(xs, [b.value for b in points], pen=pg.mkPen(colors[index % len(colors)], width=2), symbol='o', symbolBrush=colors[index % len(colors)], name=name, connect='finite')
        for b in points:
            date_range = f'{b.start_date}..{b.end_date}' if b.start_date else 'date unavailable'
            # Keep the canvas clean; the exact dates and sample count are available on hover.
            value_text = (format_time(b.value) if isinstance(plot.getAxis('left'), TimeAxis)
                          else f'{b.value:.1f}%' if '%' in name or 'winrate' in name.casefold()
                          else f'{b.value:.1f}')
            hover_text = f'Batch {b.index} | {date_range} | n={b.n}/{b.games} games | {value_text}'
            spot = pg.ScatterPlotItem(size=14, brush=colors[index % len(colors)], pen=pg.mkPen('w'),
                                      hoverable=True, tip=lambda x, y, data: str(data))
            spot.setData([b.index - 1], [b.value], data=[hover_text])
            plot.addItem(spot)
    all_batches = max((batches for _,batches in series),key=len,default=[])
    plot.getAxis('bottom').setTicks([[(i, f'Batch {b.index}') for i,b in enumerate(all_batches)]])
    if all_batches:
        plot.setXRange(-0.5, max(0.5, len(all_batches)-0.5), padding=0)
    else:
        plot.setXRange(-0.5, 0.5, padding=0)
    plot.enableAutoRange(axis=pg.ViewBox.XAxis, enable=False)


def draw_brackets(plot, groups, *, time_axis=False, name='Metric', colors=None):
    plot.clear(); plot.addLegend(clear=True); plot.setLabel('bottom','Starting Elo bracket')
    colors=colors or ['#2563eb']
    points=[(i,g) for i,g in enumerate(groups) if g.get('value') is not None]
    for i,g in points:
        color=colors[i % len(colors)]
        value=g['value']; label=format_time(value) if time_axis else f'{value:.1f}'
        item=pg.ScatterPlotItem(size=14,brush=color,pen=pg.mkPen('w'),hoverable=True,
            tip=lambda x,y,data:str(data))
        item.setData([i],[value],data=[f"{g['label']} | {name}: {label} | n={g['n']} (unrated excluded)"])
        plot.addItem(item)
    plot.addItem(pg.PlotDataItem([i for i,g in points],[g['value'] for i,g in points],pen=pg.mkPen(colors[0],width=2),connect='finite'))
    plot.getAxis('bottom').setTicks([[(i,g['label']) for i,g in enumerate(groups)]])
    set_categorical_bounds(plot,len(groups))


def set_categorical_bounds(plot, count):
    """Keep every category visible after switching from a batch chart."""
    right=max(0.5,count-0.5)
    plot.setXRange(-0.5,right,padding=0)
    plot.enableAutoRange(axis=pg.ViewBox.XAxis,enable=False)


def summary(name, groups, timing=False, context=''):
    if not groups: return 'No matches for the current filters.'
    def render(b):
        value = format_time(b.value) if timing else ('—' if b.value is None else f'{b.value:.1f}')
        return f'{value} (n={b.n}, {b.games} games)'
    current = groups[-1]
    if len(groups) == 1: return f'{name} {context}: Current batch = {render(current)}; no previous batch.'
    previous = groups[-2]
    change = '—' if previous.value is None or current.value is None else (format_delta(current.value - previous.value) if timing else f'{current.value - previous.value:+.1f}')
    return f'{name} {context}: Previous batch = {render(previous)} → Current batch = {render(current)} | Change: {change}'


def table(headers):
    result = QTableWidget(0, len(headers))
    result.setHorizontalHeaderLabels(headers)
    result.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    result.horizontalHeader().setDefaultSectionSize(120)
    result.horizontalHeader().setStretchLastSection(True)
    result.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    result.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    result.setAlternatingRowColors(True)
    result.setSortingEnabled(False)
    return result


def fill(widget, rows, sortable=False):
    widget._source_rows=rows
    widget.setSortingEnabled(False)
    widget.setUpdatesEnabled(False)
    widget.setRowCount(len(rows))
    generation=getattr(widget,'_fill_generation',0)+1; widget._fill_generation=generation; widget._fill_pending=True
    def chunk(start):
        if not isValid(widget) or widget._fill_generation != generation: return
        for i in range(start,min(start+100,len(rows))):
            for j,value in enumerate(rows[i]):
                item=SortableItem()
                if isinstance(value,dict) and 'text' in value:
                    item.setText(str(value['text']))
                    item.setData(Qt.ItemDataRole.UserRole,value.get('sort'))
                elif isinstance(value,(float,int)):
                    item.setData(Qt.ItemDataRole.DisplayRole,value)
                    item.setData(Qt.ItemDataRole.UserRole,value)
                else:
                    item.setText(str(value))
                    item.setData(Qt.ItemDataRole.UserRole,value if value not in ('Unrated','—','Unknown','') else None)
                if item.text().strip()=='WIN': item.setForeground(Qt.GlobalColor.darkGreen)
                elif item.text().strip()=='LOSS': item.setForeground(Qt.GlobalColor.darkRed)
                widget.setItem(i,j,item)
        if start+100 < len(rows): QTimer.singleShot(1,lambda:chunk(start+100))
        elif sortable and isValid(widget) and widget._fill_generation==generation:
            widget.horizontalHeader().setSortIndicator(-1,Qt.SortOrder.AscendingOrder); widget.setSortingEnabled(True)
        widget.setUpdatesEnabled(True)
        if start+100 >= len(rows) and isValid(widget) and widget._fill_generation==generation:
            widget._fill_pending=False
            callbacks=getattr(widget,'_fill_callbacks',[]); widget._fill_callbacks=[]
            for callback in callbacks: callback()
    chunk(0)


def spin():
    s = QSpinBox(); s.setRange(5, 1000); s.setValue(100); s.setSuffix(' games / batch'); return s


def outcome(value):
    return {1: 'WIN', 0: 'LOSS', None: 'UNKNOWN'}.get(value, 'UNKNOWN')


def person(p):
    return f'{p.name} ({p.elo if p.elo is not None else "Unrated"}, {p.civ}) · {outcome(p.winner)}'


def match_columns(m):
    opponent_elos=tuple(sorted((o.elo for o in m.opponents if o.elo is not None)))
    return [
        {'text':m.played_at,'sort':m.played_at}, m.player.name,
        {'text':m.player.elo if m.player.elo is not None else 'Unrated','sort':m.player.elo},
        {'text':format_time(m.duration_ms),'sort':m.duration_ms}, m.map_name,
        f'{m.player.civ} vs ' + (', '.join(o.civ for o in m.opponents) or 'Unknown'),
        {'text':', '.join(str(o.elo) if o.elo is not None else 'Unrated' for o in m.opponents) or 'Unknown','sort':opponent_elos if opponent_elos else None},
        {'text':outcome(m.player.winner),'sort':m.player.winner},
    ]

BASE_HEADERS = ['Date', 'Player', 'Player Elo', 'Duration', 'Map', 'Matchup', 'Opponent Elo', 'Result']


class TablePopout(QDialog):
    def __init__(self, source, parent=None):
        super().__init__(parent); self.setWindowTitle('Match history'); self.resize(1100,600)
        layout=QVBoxLayout(self); self.copy=table([source.horizontalHeaderItem(i).text() for i in range(source.columnCount())]); layout.addWidget(self.copy)
    def update_rows(self, source):
        rows=getattr(source,'_source_rows',None)
        if rows is not None:
            self.copy.setColumnCount(source.columnCount()); self.copy.setHorizontalHeaderLabels([source.horizontalHeaderItem(i).text() for i in range(source.columnCount())])
            fill(self.copy,rows,True); return
        if getattr(source,'_fill_pending',False):
            callbacks=getattr(source,'_fill_callbacks',[]); callbacks.append(lambda: self.update_rows(source) if isValid(self) else None); source._fill_callbacks=callbacks; return
        self.copy.setColumnCount(source.columnCount()); self.copy.setHorizontalHeaderLabels([source.horizontalHeaderItem(i).text() for i in range(source.columnCount())])
        rows=[[source.item(r,c).text() if source.item(r,c) else '' for c in range(source.columnCount())] for r in range(source.rowCount())]
        fill(self.copy,rows,True)
