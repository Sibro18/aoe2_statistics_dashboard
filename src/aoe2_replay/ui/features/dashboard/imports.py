"""Import and profile collection controls for the dashboard window."""

from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
)

from aoe2_replay.application.library import initialize_managed_library
from aoe2_replay.ui.shared.formatting import format_time


class DashboardImports:
    def build_import_controls(self, layout, managed):
        """Create the dashboard's import and profile controls."""
        import_box = QGroupBox("Import recordings and collect profiles")
        self.import_box = import_box
        import_row = QGridLayout(import_box)
        self.import_toggle = QPushButton("Show import and profile tools ▾")
        self.import_toggle.setCheckable(True)
        self.import_toggle.toggled.connect(self.toggle_import_tools)
        layout.addWidget(self.import_toggle)
        import_box.setVisible(False)
        layout.addWidget(import_box)

        self.import_button = QPushButton("Import files…")
        import_row.addWidget(self.import_button, 0, 0)
        self.import_button.clicked.connect(self.choose_import_files)
        self.cancel_import_button = QPushButton("Cancel pending")
        import_row.addWidget(self.cancel_import_button, 0, 1)
        self.cancel_import_button.clicked.connect(self.cancel_pending_imports)
        self.cancel_import_button.setEnabled(False)

        self.profile_ids = QLineEdit()
        self.profile_ids.setPlaceholderText("World’s Edge profile IDs, comma or space separated")
        import_row.addWidget(self.profile_ids, 1, 0, 1, 3)
        self.profile_mode = QComboBox()
        self.profile_mode.addItem("1v1", "1v1")
        self.profile_mode.addItem("Team", "team")
        self.profile_mode.addItem("All ranked", "all")
        self.profile_mode.addItem("Any match", "any")
        import_row.addWidget(self.profile_mode, 1, 3)
        self.profile_limit = QSpinBox()
        self.profile_limit.setRange(1, 500)
        self.profile_limit.setValue(50)
        import_row.addWidget(self.profile_limit, 1, 4)
        self.profile_persistent = QCheckBox("Persistent")
        self.profile_persistent.setToolTip(
            "Continue through paginated Companion history until this many new imports "
            "are saved or available history ends."
        )
        import_row.addWidget(self.profile_persistent, 1, 5)
        self.profile_button = QPushButton("Collect profiles")
        self.profile_button.setEnabled(managed)
        import_row.addWidget(self.profile_button, 1, 6)
        self.profile_button.clicked.connect(self.collect_profiles)
        self.profile_cancel_button = QPushButton("Cancel collection")
        import_row.addWidget(self.profile_cancel_button, 1, 7)
        self.profile_cancel_button.clicked.connect(self.profile_collector.cancel)
        self.profile_cancel_button.setEnabled(False)

        self.import_results = QComboBox()
        self.import_results.setMinimumContentsLength(32)
        self.import_results.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        import_row.addWidget(self.import_results, 0, 2, 1, 5)
        self.import_results.currentIndexChanged.connect(self.import_result_selected)
        self.open_match_button = QPushButton("Open match")
        import_row.addWidget(self.open_match_button, 0, 7)
        self.open_match_button.setEnabled(False)
        self.open_match_button.clicked.connect(self.open_imported_match)
        self.setAcceptDrops(True)
        self.import_results.setPlaceholderText(
            "Drop .aoe2record files here" if managed else "Read-only database"
        )
        self.import_button.setEnabled(False)

    def open_managed_library(self):
        try:
            initialize_managed_library(self.managed_path)
        except Exception as exc:
            QMessageBox.critical(self, "Managed library unavailable", str(exc))
            return
        self.open_db(self.managed_path, managed=True)

    def toggle_import_tools(self, visible):
        self.import_box.setVisible(visible)
        self.import_toggle.setText(
            "Hide import and profile tools ▴" if visible else "Show import and profile tools ▾"
        )

    def choose_import_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Import replay recordings", "", "AoE2 recordings (*.aoe2record)"
        )
        if files:
            self.queue_import(files)

    def queue_import(self, paths):
        accepted = [
            str(Path(p).expanduser().resolve())
            for p in paths
            if str(p).lower().endswith(".aoe2record")
        ]
        if not accepted:
            return
        if not self.managed_session:
            self.status.setText("Switch to the managed library before importing.")
            return
        if self.pending_path is not None:
            self.status.setText("Wait for the current database to finish opening before importing.")
            return
        try:
            self.import_queue.enqueue(accepted)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.import_button.setEnabled(False)
        self.cancel_import_button.setEnabled(True)
        self.status.setText(f"Queued {len(accepted)} recording(s)…")

    def cancel_pending_imports(self):
        self.import_queue.cancel_pending()
        self.status.setText("Cancelled recordings waiting in the import queue.")

    def collect_profiles(self):
        if not self.managed_session or self.pending_path is not None:
            self.status.setText("Switch to the managed library before collecting profiles.")
            return
        try:
            self.profile_collector.start(
                self.path,
                self.profile_ids.text().replace(",", " ").split(),
                mode=self.profile_mode.currentData(),
                limit=self.profile_limit.value(),
                persistent=self.profile_persistent.isChecked(),
            )
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.profile_button.setEnabled(False)
        self.profile_cancel_button.setEnabled(True)
        self.status.setText("Collecting profile match history…")

    def profile_progress(self, current, total, imported, skipped, errors):
        if not self.managed_session or self.pending_path not in (None, self.path):
            return
        self.status.setText(
            f"Profile {current}/{total}: {imported} imported, {skipped} skipped, {errors} failures"
        )

    @staticmethod
    def format_last_checked(value):
        try:
            timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                return "Unknown"
            return timestamp.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        except (AttributeError, TypeError, ValueError, OverflowError):
            return "Unknown"

    def profile_detail(self, detail):
        if not self.managed_session or self.pending_path not in (None, self.path):
            return
        self.import_results.addItem(detail)
        self.import_results.setCurrentIndex(self.import_results.count() - 1)

    def profile_committed(self, database):
        if Path(database) == self.path and self.managed_session:
            self.profile_refresh_dirty = True
            self.refresh_profile_commits()

    def refresh_profile_commits(self):
        if self.profile_refresh_dirty and self.managed_session and self.pending_path is None:
            self.profile_refresh_dirty = False
            self.open_db(self.path)

    def profile_finished(self, database, totals):
        self.profile_button.setEnabled(self.managed_session and self.pending_path is None)
        self.profile_cancel_button.setEnabled(False)
        if (
            Path(database) != self.path
            or self.pending_path not in (None, self.path)
            or not self.managed_session
        ):
            return
        for profile in totals.get("profiles", []):
            self.profile_detail(
                f"Profile {profile['profile_id']} Last checked: "
                f"{self.format_last_checked(profile.get('last_checked_at'))}"
            )
        reasons = {
            "history_exhausted": "available history ended",
            "no_progress_page": "a page had no new match IDs",
            "page_bound": "the 50 page safety limit was reached",
            "page_error": "a history page request failed",
        }
        reason_text = "; ".join(
            f"profile {pid}: {reasons.get(reason, reason)}"
            for pid, reason in totals.get("stop_reasons", [])
            if reason not in {"target_met", "cancelled"}
        )
        self.status.setText(
            f"Profile collection {'cancelled; ' if totals['cancelled'] else ''}finished: "
            f"{totals['imported']} imported, {totals['skipped']} skipped, {totals['errors']} failures"
            + (f", {totals.get('shortfall', 0)} short of target" if totals.get("shortfall") else "")
            + (f" — {reason_text}" if reason_text else "")
            + (f" — {totals['failure']}" if totals.get("failure") else "")
        )

    def log_import(self, filename, result):
        self.import_history.append((filename, result))
        label = f"{filename}: {result['status']}" + (
            f" — {result['reason']}" if result.get("reason") else ""
        )
        self.import_results.addItem(label, len(self.import_history) - 1)
        self.import_results.setItemData(
            self.import_results.count() - 1, result.get("reason", ""), Qt.ItemDataRole.ToolTipRole
        )
        self.import_results.setCurrentIndex(self.import_results.count() - 1)
        self.open_match_button.setEnabled(result.get("match_id") is not None)
        try:
            self.import_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.import_log_path.open("a", encoding="utf-8") as log:
                log.write(
                    f"{datetime.now(timezone.utc).isoformat()} | {filename} | {result['status']} | {result.get('reason', '')}\n"
                )
        except OSError as exc:
            self.status.setText(f"Import log could not be written: {exc}")

    def import_item_done(self, library, path, result):
        self.log_import(Path(path).name, result)
        if Path(library) != self.path:
            return
        self.status.setText(f"{Path(path).name}: {result['status']}")
        if result["status"] in ("imported", "duplicate"):
            self.import_refresh_dirty = True

    def import_finished(self):
        self.import_button.setEnabled(self.managed_session)
        self.cancel_import_button.setEnabled(False)
        if self.import_refresh_dirty and self.managed_session and self.pending_path is None:
            self.import_refresh_dirty = False
            self.open_db(self.path)

    def open_imported_match(self):
        index = self.import_results.currentData()
        if index is None or index >= len(self.import_history):
            return
        filename, result = self.import_history[index]
        summary = result.get("summary", {})
        lines = [f"{filename} · {result['status']}"]
        if summary.get("summary_error"):
            lines.append(f"Could not load match details. {summary['summary_error']}")
        else:
            lines.append(
                f"{summary.get('map_name') or 'Unknown map'} · "
                f"{format_time(summary.get('duration_ms'))} · {summary.get('played_at', '')}"
            )
        for player in summary.get("roster", []):
            outcome = {1: "win", 0: "loss"}.get(player["winner"], "unknown result")
            apm = player["apm_median"]
            lines.extend(
                [
                    "",
                    f"{player['current_name']} · {player['civ_name'] or 'Unknown civ'} · {outcome}",
                    f"Median APM {apm if apm is not None else '—'} · "
                    f"First farm estimate {format_time(player['first_farm_ms'])}",
                ]
            )
        message = "\n".join(lines)
        box = QMessageBox(self)
        box.setWindowTitle("Import result")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setDetailedText(f"Match UUID: {result.get('match_uuid') or 'unknown'}")
        box.exec()

    def import_result_selected(self, index):
        result_index = self.import_results.itemData(index) if index >= 0 else None
        valid = result_index is not None and result_index < len(self.import_history)
        self.open_match_button.setEnabled(
            bool(valid and self.import_history[result_index][1].get("match_id") is not None)
        )

    def dragEnterEvent(self, event):
        if (
            self.managed_session
            and self.pending_path is None
            and event.mimeData().hasUrls()
            and any(
                u.toLocalFile().lower().endswith(".aoe2record") for u in event.mimeData().urls()
            )
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [
            u.toLocalFile()
            for u in event.mimeData().urls()
            if u.toLocalFile().lower().endswith(".aoe2record")
        ]
        self.queue_import(paths)
        event.acceptProposedAction()
