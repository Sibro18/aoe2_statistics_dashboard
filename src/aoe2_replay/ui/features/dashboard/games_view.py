"""Sortable, selectable Games listing."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from aoe2_replay.ui.shared.formatting import format_time


class TypedItem(QTableWidgetItem):
    """Display text while sorting by the unformatted database value."""
    def __init__(self, text, value=None):
        super().__init__(str(text))
        self.value = value

    def __lt__(self, other):
        left, right = self.value, getattr(other, 'value', other.text())
        if left is None:
            return False
        if right is None:
            return True
        try:
            return left < right
        except TypeError:
            return str(left).casefold() < str(right).casefold()


class GamesView(QWidget):
    open_summary = Signal(int)

    HEADERS = ('Date', 'Player', 'Player / team Elo', 'Duration', 'Map', 'Result', 'Median eAPM', 'Opponent / team Elo')

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel('Games'))
        top.addStretch(1)
        self.open_button = QPushButton('Open game summary')
        self.open_button.setEnabled(False)
        top.addWidget(self.open_button)
        layout.addLayout(top)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Keep the query's selected date order until the user chooses a column.
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_clicked)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self.open_selected())
        self.open_button.clicked.connect(self.open_selected)
        layout.addWidget(self.table, 1)
        self.empty = QLabel('')
        layout.addWidget(self.empty)

    def set_rows(self, rows, message=None):
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicatorShown(False)
        self.table.clearContents()
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [
                (row.get('played_at') or 'Unknown date', row.get('played_at')),
                (row.get('player') or 'Unknown', row.get('player')),
                (str(row['team_elo'] if row.get('is_team') else row['player_elo']) if (row.get('team_elo') if row.get('is_team') else row.get('player_elo')) is not None else 'Unknown', row.get('team_elo') if row.get('is_team') else row.get('player_elo')),
                (format_time(row.get('duration_ms')), row.get('duration_ms')),
                (row.get('map') or 'Unknown', row.get('map')),
                ({1: 'Win', 0: 'Loss'}.get(row.get('result'), 'Unknown'), row.get('result')),
                (f"{row['eapm_median']:.1f}" if row.get('eapm_median') is not None else 'Unknown', row.get('eapm_median')),
                (str(row['opponent_team_elo'] if row.get('is_team') else row['opponent_elo']) if (row.get('opponent_team_elo') if row.get('is_team') else row.get('opponent_elo')) is not None else 'Unknown', row.get('opponent_team_elo') if row.get('is_team') else row.get('opponent_elo')),
            ]
            for col, (text, raw) in enumerate(values):
                item = TypedItem(text, raw)
                item.setData(Qt.ItemDataRole.UserRole, row['match_id'])
                if row.get('is_team') and col in (2, 7):
                    item.setToolTip('Team Elo is the average of stored Elo for recorded human participants on this identified side. It requires known team IDs and Elo for every recorded participant on this side, with exactly two identified sides. Unrecorded participants are not inferred.')
                self.table.setItem(i, col, item)
        self.table.setSortingEnabled(False)
        self.empty.setText(message or ('No games match the current filters.' if not rows else f'{len(rows)} games'))
        self.open_button.setEnabled(False)

    def set_loading(self):
        self.set_rows([], 'Loading games…')

    def _selection_changed(self):
        self.open_button.setEnabled(bool(self.table.selectedItems()))

    def _sort_clicked(self, column):
        if not self.table.isSortingEnabled():
            self.table.setSortingEnabled(True)
            self.table.sortItems(column, Qt.SortOrder.AscendingOrder)

    def selected_match_id(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        if item is None and row >= 0:
            item = next((self.table.item(row, c) for c in range(self.table.columnCount()) if self.table.item(row, c)), None)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def open_selected(self):
        match_id = self.selected_match_id()
        if match_id is not None:
            self.open_summary.emit(int(match_id))
