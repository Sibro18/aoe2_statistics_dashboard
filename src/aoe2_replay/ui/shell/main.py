"""Desktop application entry point."""

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from aoe2_replay.application.library import (
    DEFAULT_DB,
    SchemaUpgradeRequired,
    initialize_managed_library,
)
from aoe2_replay.ui.features.dashboard.window import MainWindow


def main():
    parser = argparse.ArgumentParser(description="Browse AoE2 replay analytics")
    parser.add_argument(
        "--db",
        default=None,
        help="Schema 7 or 8 SQLite database path, opened read-only; use aoe2-replay --upgrade-db to upgrade",
    )
    args = parser.parse_args()
    app = QApplication(sys.argv)
    path = Path(args.db).expanduser().resolve() if args.db else DEFAULT_DB
    managed = args.db is None
    guidance = ""
    if managed:
        try:
            initialize_managed_library(DEFAULT_DB)
        except SchemaUpgradeRequired as exc:
            managed = False
            guidance = str(exc)
        except Exception as exc:
            QMessageBox.critical(None, "Managed library unavailable", str(exc))
            return 2
    window = MainWindow(path, managed=managed)
    if guidance:
        QMessageBox.information(window, "Schema 7 library is read only", guidance)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
