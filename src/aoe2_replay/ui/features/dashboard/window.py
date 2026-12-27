"""Main window and navigation for the AoE2 replay dashboard."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from aoe2_replay.application.library import DEFAULT_DB
from aoe2_replay.application.queries import Filters, match_from_dict
from aoe2_replay.ui.features.dashboard.apm_view import ApmView
from aoe2_replay.ui.features.dashboard.farms_view import FarmsView
from aoe2_replay.ui.features.dashboard.games_view import GamesView
from aoe2_replay.ui.features.dashboard.imports import DashboardImports
from aoe2_replay.ui.features.dashboard.match_summary_view import MatchSummaryView
from aoe2_replay.ui.features.dashboard.research_view import ResearchView
from aoe2_replay.ui.workers.import_queue import ImportQueue
from aoe2_replay.ui.workers.jobs import JobRunner
from aoe2_replay.ui.workers.profile_collection import ProfileCollector


class MainWindow(DashboardImports, QMainWindow):
    def __init__(self, path, *, managed=False):
        super().__init__()
        self.managed_session = managed
        self.pending_managed = managed
        self.import_refresh_dirty = False
        self.profile_refresh_dirty = False
        self.path = Path(path).expanduser().resolve()
        self.managed_path = Path(DEFAULT_DB).expanduser().resolve()
        self.pending_path = None
        self.import_log_path = self.managed_path.with_name("imports.log")
        self.import_queue = ImportQueue(self.managed_path, self)
        self.import_queue.item_done.connect(self.import_item_done)
        self.import_queue.batch_done.connect(self.import_finished)
        self.profile_collector = ProfileCollector(self)
        self.profile_collector.progress.connect(self.profile_progress)
        self.profile_collector.finished.connect(self.profile_finished)
        self.profile_collector.committed.connect(self.profile_committed)
        self.profile_collector.check_saved.connect(self.profile_committed)
        self.refresh_player_id = None
        self.import_history = []
        self.jobs = JobRunner(self)
        self.request_generation = None
        self.player_rows = []
        self.pending_jobs = set()
        self.deferred_views = {}
        self.has_valid_player = False
        self.setWindowTitle("AoE2 Replay Analytics")
        self.resize(1350, 850)
        self.content_scroll = QScrollArea()
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        root = QWidget()
        root.setMinimumSize(0, 0)
        self.content_scroll.setWidget(root)
        self.setCentralWidget(self.content_scroll)
        layout = QVBoxLayout(root)
        self.setStyleSheet(
            "QMainWindow, QWidget { background: #f7f9fc; color: #172033; font-size: 10pt; } QGroupBox { background: #f8fafc; border: 1px solid #d6deea; border-radius: 8px; margin-top: 9px; padding: 7px; font-weight: 600; } QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #334155; } QComboBox, QSpinBox { background: #ffffff; padding: 4px 8px; border: 1px solid #cbd5e1; border-radius: 5px; min-height: 22px; } QComboBox:hover, QSpinBox:hover { border-color: #3b82f6; } QComboBox::drop-down { border: 0px; width: 20px; } QTableWidget { background: #ffffff; alternate-background-color: #f1f5f9; color: #172033; gridline-color: #dbe3ee; selection-background-color: #dbeafe; selection-color: #172033; border: 1px solid #d6deea; border-radius: 5px; } QHeaderView::section { background: #e8eef6; color: #263449; padding: 5px; border: 0; border-right: 1px solid #d2dbe7; border-bottom: 1px solid #c7d2e0; font-weight: 600; } QPushButton { padding: 5px 9px; border: 1px solid #cbd5e1; border-radius: 5px; background: #ffffff; color: #1e293b; } QPushButton:hover { background: #e8f0fb; border-color: #94a3b8; } QPushButton:checked { background: #dbeafe; border-color: #3b82f6; color: #1d4ed8; font-weight: 600; } QPushButton:disabled { background: #e8edf3; color: #788493; border-color: #d3dae2; }"
        )
        source_box = QGroupBox("Library")
        source = QHBoxLayout(source_box)
        layout.addWidget(source_box)
        source.addWidget(QLabel("Database:"))
        self.path_label = QLabel(str(self.path))
        self.path_label.setTextInteractionFlags(
            self.path_label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse
        )
        source.addWidget(self.path_label, 1)
        self.mode_label = QLabel("Managed library" if managed else "Read only")
        source.addWidget(self.mode_label)
        browse = QPushButton("Browse…")
        source.addWidget(browse)
        browse.clicked.connect(self.browse)
        self.managed_button = QPushButton("Use managed library")
        source.addWidget(self.managed_button)
        self.managed_button.clicked.connect(self.open_managed_library)

        self.build_import_controls(layout, managed)
        filter_box = QGroupBox("Game filters")
        controls = QGridLayout(filter_box)
        layout.addWidget(filter_box)
        self.player = QComboBox()
        self.player.setMinimumWidth(280)
        self.player.setMinimumContentsLength(28)
        self.player.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.map = QComboBox()
        self.civ = QComboBox()
        self.opponent = QComboBox()
        self.sort = QComboBox()
        self.sort.addItems(["Date: Newest First (DESC)", "Date: Oldest First (ASC)"])
        self.mode = QComboBox()
        self.mode.addItem("All Modes", None)
        self.mode.addItem("1v1", "1v1")
        self.mode.addItem("Team", "team")
        self.result = QComboBox()
        self.result.addItem("All Results", None)
        self.result.addItem("Wins Only", 1)
        self.result.addItem("Losses Only", 0)
        self.duration = QComboBox()
        self.duration.addItem("All Durations", None)
        self.duration.addItem("< 20 min (Early/Rush)", "short")
        self.duration.addItem("20–35 min (Castle)", "medium")
        self.duration.addItem("> 35 min (Imperial)", "long")
        self.min_elo = QSpinBox()
        self.min_elo.setRange(0, 3000)
        self.min_elo.setValue(0)
        self.max_elo = QSpinBox()
        self.max_elo.setRange(0, 3000)
        self.max_elo.setValue(3000)
        self.include_unrated = QCheckBox("Include unrated")
        self.include_unrated.setChecked(True)
        filter_widgets = [
            ("Player", self.player),
            ("Map", self.map),
            ("Player civ", self.civ),
            ("Opponent civ", self.opponent),
            ("Mode", self.mode),
            ("Result", self.result),
            ("Duration", self.duration),
            ("Sort", self.sort),
            ("Min Elo", self.min_elo),
            ("Max Elo", self.max_elo),
            ("", self.include_unrated),
        ]
        for i, (label, w) in enumerate(filter_widgets):
            row = i // 4
            col = (i % 4) * 2
            controls.addWidget(QLabel(label), row, col)
            controls.addWidget(w, row, col + 1)
        self.count = QLabel("Filtered matches: 0 / 0")
        controls.addWidget(self.count, 1, 8, 1, 2)
        self.last_checked = QLabel("Last checked: Unknown")
        controls.addWidget(self.last_checked, 0, 8, 1, 4)
        self.status = QLabel("")
        self.profile_collector.detail.connect(self.profile_detail)
        controls.addWidget(self.status, 4, 0, 1, 12)
        reset = QPushButton("Reset Filters")
        controls.addWidget(reset, 1, 10, 1, 1)
        reset.clicked.connect(self.reset)
        self.global_filter_widgets = [
            self.player,
            self.map,
            self.civ,
            self.opponent,
            self.mode,
            self.result,
            self.duration,
            self.sort,
            self.min_elo,
            self.max_elo,
            self.include_unrated,
            reset,
        ]
        navigation_box = QGroupBox("Analysis")
        navigation = QHBoxLayout(navigation_box)
        navigation.addStretch(1)
        layout.addWidget(navigation_box)
        self.stack = QStackedWidget()
        self.farms = FarmsView()
        self.apm = ApmView()
        self.research = ResearchView()
        self.match_summary = MatchSummaryView()
        self.games = GamesView()
        self.games.open_summary.connect(self.open_game_summary)
        self.match_summary.selector.currentIndexChanged.connect(self.request_match_summary)
        for view in (self.farms, self.apm, self.research):
            view.async_request = self.request_analysis
        self.back_to_games = QPushButton("← Back to Games")
        self.match_summary.layout().insertWidget(0, self.back_to_games)
        self.back_to_games.clicked.connect(lambda: self.stack.setCurrentWidget(self.games))
        self.nav_buttons = []
        for i, (name, view) in enumerate(
            [
                ("Games", self.games),
                ("Farm Timings", self.farms),
                ("APM & eAPM", self.apm),
                ("Research Timings", self.research),
            ]
        ):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            navigation.addWidget(b)
            self.nav_buttons.append(b)
            b.clicked.connect(lambda checked=False, index=i: self.navigate(index))
            self.stack.addWidget(view)
            if i == 0:
                b.setChecked(True)
        navigation.addStretch(1)
        self.stack.addWidget(self.match_summary)
        layout.addWidget(self.stack, 1)
        self.player.currentIndexChanged.connect(self.player_changed)
        for w in (
            self.map,
            self.civ,
            self.opponent,
            self.sort,
            self.mode,
            self.result,
            self.duration,
        ):
            w.currentIndexChanged.connect(self.refresh)
        for w in (self.min_elo, self.max_elo):
            w.valueChanged.connect(self.refresh)
        self.include_unrated.toggled.connect(self.refresh)
        self.filter_timer = QTimer(self)
        self.filter_timer.setSingleShot(True)
        self.filter_timer.setInterval(150)
        self.filter_timer.timeout.connect(self.dispatch_filter_request)
        self.pending_action = "filters"
        self.jobs.signals.complete.connect(self.job_complete)
        self.open_db(self.path)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select replay database",
            str(self.path.parent),
            "SQLite database (*.db *.sqlite *.sqlite3);;All files (*)",
        )
        if path:
            self.open_db(path, managed=False)

    def open_db(self, path, *, managed=None):
        requested = Path(path).expanduser().resolve()
        self.pending_managed = (
            managed
            if managed is not None
            else (self.managed_session if requested == self.path else False)
        )
        self.refresh_player_id = (
            self.player.currentData()
            if hasattr(self, "player")
            and self.player.currentData() is not None
            and requested == self.path
            else None
        )
        self.filter_timer.stop()
        self.jobs.invalidate(
            ("main", "games", "farm", "apm", "research", "research_options", "match_summary")
        )
        self.games.set_loading()
        self.match_summary.set_matches([])
        self.pending_jobs.clear()
        self.deferred_views.clear()
        self.clear_busy()
        self.pending_path = Path(path).expanduser().resolve()
        self.current_operation = "players"
        self.mark_busy("main", "Checking database…")
        self.request_generation = self.jobs.submit(self.pending_path, "players", {})
        for widget in self.global_filter_widgets:
            widget.setEnabled(False)

    def populate(self, widget, label, values):
        selected = widget.currentData()
        widget.blockSignals(True)
        widget.clear()
        widget.addItem(label, None)
        for value in sorted(set(values), key=str.casefold):
            widget.addItem(value, value)
        if selected is not None:
            index = widget.findData(selected)
            if index >= 0:
                widget.setCurrentIndex(index)
        widget.blockSignals(False)

    def reset(self):
        for w in (
            self.map,
            self.civ,
            self.opponent,
            self.sort,
            self.mode,
            self.result,
            self.duration,
        ):
            w.blockSignals(True)
            w.setCurrentIndex(0)
            w.blockSignals(False)
        self.min_elo.setValue(0)
        self.max_elo.setValue(3000)
        self.include_unrated.setChecked(True)
        self.refresh()

    def show_busy(self, message="Updating…"):
        self.status.setText(message)
        if QApplication.overrideCursor() is None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def clear_busy(self):
        if not self.pending_jobs:
            self.status.clear()
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

    def mark_busy(self, channel, message):
        self.pending_jobs.add(channel)
        self.status.setText(message)
        if QApplication.overrideCursor() is None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def job_complete(self, channel, generation, result, error):
        if generation != self.jobs.generations.get(channel):
            return
        self.pending_jobs.discard(channel)
        self.clear_busy()
        if channel == "main" and self.current_operation == "players":
            for widget in self.global_filter_widgets:
                widget.setEnabled(True)
        if error:
            if channel == "main" and self.current_operation == "players":
                self.pending_path = None
                self.pending_managed = self.managed_session
            if channel in ("main", "games"):
                self.games.set_rows([], "Could not load games for this database or filter.")
            self.status.setText(f"Query failed: {error}")
            return
        if channel == "research_options":
            self.research.apply_choices(result)
            return
        if channel in ("farm", "apm", "research"):
            {"farm": self.farms, "apm": self.apm, "research": self.research}[
                channel
            ].apply_analysis(result)
            return
        if channel == "games":
            if generation == self.jobs.generations.get("games"):
                self.games.set_rows(result)
            return
        if channel == "match_summary":
            self.match_summary.set_summary(result)
            return
        if generation != self.request_generation:
            return
        if self.current_operation == "players":
            self.path = self.pending_path
            self.pending_path = None
            self.managed_session = self.pending_managed
            self.path_label.setText(str(self.path))
            self.mode_label.setText("Managed library" if self.managed_session else "Read only")
            self.import_results.setPlaceholderText(
                "Drop .aoe2record files here" if self.managed_session else "Read-only database"
            )
            self.managed_button.setEnabled(not self.managed_session)
            self.profile_button.setEnabled(
                self.managed_session and not self.profile_collector.running
            )
            self.import_button.setEnabled(self.managed_session and not self.import_queue.active)
            self.player_rows = result
            self.player.blockSignals(True)
            self.player.clear()
            if result:
                self.player.addItem("All Players (Population)", -1)
            for p in result:
                external = (
                    f"[{p['aoe_user_id']}]" if p.get("aoe_user_id") is not None else "[unknown id]"
                )
                self.player.addItem(f"{p['current_name']} {external} ({p['games']} games)", p["id"])
            selected = (
                next(
                    (i + 1 for i, p in enumerate(result) if p["id"] == self.refresh_player_id), None
                )
                if self.refresh_player_id not in (None, -1)
                else (0 if self.refresh_player_id == -1 and result else None)
            )
            selected = selected if selected is not None else (1 if result else -1)
            self.player.setCurrentIndex(selected if result else -1)
            self.player.blockSignals(False)
            self.refresh_player_id = None
            self.player_changed()
            if self.profile_refresh_dirty:
                QTimer.singleShot(0, self.refresh_profile_commits)
            return
        if self.current_operation == "options":
            self.populate(self.map, "All Maps", result["maps"])
            self.populate(self.civ, "All Civs", result["civs"])
            self.populate(self.opponent, "All Opponent Civs", result["opponents"])
            self.pending_action = "filters"
            self.refresh()
            return
        matches = [match_from_dict(m) for m in result]
        total = (
            sum(r["games"] for r in self.player_rows)
            if self.player.currentData() == -1
            else next(
                (r["games"] for r in self.player_rows if r["id"] == self.player.currentData()), 0
            )
        )
        self.deferred_views.clear()
        self.show_matches(matches, total)

    def player_changed(self):
        if self.pending_path is not None:
            return
        selected_id = self.player.currentData()
        selected = next((row for row in self.player_rows if row["id"] == selected_id), None)
        if selected_id in (None, -1):
            self.last_checked.clear()
            self.last_checked.setVisible(False)
        else:
            self.last_checked.setVisible(True)
            self.last_checked.setText(
                "Last checked: "
                + self.format_last_checked(selected.get("last_checked_at") if selected else None)
            )
        if self.player.currentData() is None:
            self.has_valid_player = False
            self.jobs.invalidate(("farm", "apm", "research", "research_options"))
            for channel in ("farm", "apm", "research", "research_options"):
                self.pending_jobs.discard(channel)
            for widget, label in (
                (self.map, "All Maps"),
                (self.civ, "All Civs"),
                (self.opponent, "All Opponent Civs"),
            ):
                self.populate(widget, label, [])
            for widget in (self.mode, self.result, self.duration, self.sort):
                widget.setCurrentIndex(0)
            self.show_matches([], 0)
            self.clear_busy()
            return
        self.queue_filter_request("player")

    def refresh(self):
        if self.pending_path is not None:
            return
        if self.player.currentData() is None:
            return
        self.queue_filter_request("filters")

    def queue_filter_request(self, action):
        if action == "player":
            self.pending_action = "player"
        elif self.pending_action != "player" and self.current_operation != "options":
            self.pending_action = "filters"
        self.jobs.invalidate(
            ("main", "games", "farm", "apm", "research", "research_options", "match_summary")
        )
        self.games.set_loading()
        self.match_summary.set_matches([])
        self.pending_jobs.clear()
        self.mark_busy("main", "Updating filters…")
        self.filter_timer.start()

    def dispatch_filter_request(self):
        if self.pending_path is not None or self.player.currentData() is None:
            return
        self.has_valid_player = True
        self.jobs.invalidate(("farm", "apm", "research", "research_options"))
        for channel in ("farm", "apm", "research", "research_options"):
            self.pending_jobs.discard(channel)
        p = self.player.currentData()
        p = None if p == -1 else p
        filters = Filters(
            p,
            self.map.currentData(),
            self.civ.currentData(),
            self.opponent.currentData(),
            self.sort.currentIndex() == 0,
            self.mode.currentData(),
            self.result.currentData(),
            self.duration.currentData(),
            self.min_elo.value(),
            self.max_elo.value(),
            self.include_unrated.isChecked(),
        )
        self.current_filters = filters
        if self.pending_action == "player":
            self.mark_busy("main", "Loading filter choices…")
            self.current_operation = "options"
            self.request_generation = self.jobs.submit(self.path, "options", {"player_id": p})
        else:
            self.mark_busy("main", "Loading matches…")
            self.current_operation = "matches"
            self.request_generation = self.jobs.submit(
                self.path, "matches", {"filters": filters.__dict__}
            )

    def show_matches(self, matches, total):
        population = self.player.currentData() == -1
        self.count.setText(
            f"Filtered player-games: {len(matches)} / {total}"
            if population
            else f"Filtered matches: {len(matches)} / {total}"
        )
        if not matches:
            self.jobs.invalidate(("research", "research_options"))
            self.pending_jobs.discard("research")
            self.pending_jobs.discard("research_options")
        who = self.player.currentText()
        elo = f"{self.min_elo.value()}–{self.max_elo.value()} Elo" + (
            " + unrated" if self.include_unrated.isChecked() else ""
        )
        context = f"[{who} | {elo} | {self.civ.currentText()} | {self.map.currentText()} | vs {self.opponent.currentText()} | {self.mode.currentText()} | {self.result.currentText()} | {self.duration.currentText()}]"
        for view in (self.farms, self.apm, self.research):
            view.set_data(matches, context)
        match_id = self.match_summary.set_matches(matches)
        self.request_match_summary(match_id=match_id)
        if matches:
            self.jobs.submit(
                self.path, "games", {"filters": self.current_filters.__dict__}, channel="games"
            )
        else:
            self.games.set_rows([])

    def navigate(self, index):
        view = self.stack.widget(index)
        if view is self.games and self.player.currentData() == -1 and self.player_rows:
            # players() is ordered by games descending, then name, so ties are stable.
            best = self.player_rows[0]
            selected = self.player.findData(best["id"])
            if selected >= 0:
                self.player.setCurrentIndex(selected)
        self.stack.setCurrentIndex(index)
        if index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)

    def open_game_summary(self, match_id):
        self.match_summary.selector.blockSignals(True)
        index = self.match_summary.selector.findData(match_id)
        if index < 0:
            self.match_summary.selector.addItem(f"Game {match_id}", match_id)
            index = self.match_summary.selector.count() - 1
        self.match_summary.selector.setCurrentIndex(index)
        self.match_summary.selector.blockSignals(False)
        self.request_match_summary(match_id=match_id)
        self.stack.setCurrentWidget(self.match_summary)
        self.nav_buttons[0].setChecked(True)

    def request_match_summary(self, index=None, match_id=None):
        match_id = self.match_summary.selector.currentData() if match_id is None else match_id
        self.jobs.invalidate(("match_summary",))
        self.match_summary.clear_summary()
        if match_id is None:
            self.match_summary.clear_summary("No matches for the current filters.")
            return
        self.jobs.submit(
            self.path, "game_summary", {"match_id": int(match_id)}, channel="match_summary"
        )

    def request_analysis(self, kind, payload, channel):
        if self.jobs.closed or not self.has_valid_player:
            return
        if kind == "research_options":
            self.jobs.invalidate(("research",))
            self.pending_jobs.discard("research")
        filter_values = dict(self.current_filters.__dict__)
        if kind in ("research", "research_options"):
            epoch = payload.get("unit_epoch")
            unit = payload.get("unit_name")
            active = epoch is not None or unit is not None
            filter_values.update(
                unit_epoch=epoch,
                unit_name=unit,
                unit_rank=payload.get("unit_rank") if active else None,
            )
            if kind == "research_options":
                payload["suggestion_rank"] = payload.get("unit_rank")
        payload["filters"] = filter_values
        if "main" in self.pending_jobs:
            self.deferred_views[channel] = (kind, payload)
            return
        self.mark_busy(channel, "Recalculating " + channel + "…")
        operation = "research_options" if kind == "research_options" else "analytics"
        self.jobs.submit(self.path, operation, {"kind": kind, **payload}, channel=channel)

    def closeEvent(self, event):
        self.profile_collector.close()
        self.import_queue.close()
        self.jobs.close()
        self.pending_jobs.clear()
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        super().closeEvent(event)
