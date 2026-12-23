"""Bounded, serial process-backed replay import queue."""

import multiprocessing
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from aoe2_replay.application.ingestion import AnomalousReplayError, import_replay
from aoe2_replay.replay.loader import UnsupportedReplay
from aoe2_replay.storage.writer import MatchDatabase


def _import_one(library: str, replay_path: str) -> dict:
    try:
        writer = MatchDatabase(library)
        result = import_replay(replay_path, writer)
    except UnsupportedReplay as exc:
        return {"status": "unsupported", "reason": str(exc)}
    except AnomalousReplayError as exc:
        return {"status": "rejected", "reason": str(exc)}
    except Exception as exc:
        return {"status": "failed", "reason": str(exc)}
    summary = {}
    if result.match_id is not None:
        try:
            summary = writer.match_summary(result.match_id)
        except Exception as exc:
            summary = {"summary_error": str(exc)}
    return {
        "status": result.status,
        "match_id": result.match_id,
        "match_uuid": result.match_uuid,
        "summary": summary,
    }


class ImportQueue(QObject):
    item_done = Signal(str, str, dict)
    _future_done = Signal(str, object)
    batch_done = Signal()
    capacity = 128

    def __init__(self, library: str | Path, parent=None):
        super().__init__(parent)
        self.library = str(Path(library).expanduser().resolve())
        self.pending = deque()
        self.executor = ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        )
        self._future_done.connect(self._handle_future)
        self.active = False
        self.closed = False

    def enqueue(self, paths):
        if self.closed:
            raise RuntimeError("Import queue is closed")
        paths = [str(Path(p).expanduser().resolve()) for p in paths]
        if len(self.pending) + int(self.active) + len(paths) > self.capacity:
            raise ValueError(f"Import queue is limited to {self.capacity} recordings")
        self.pending.extend(paths)
        self._submit_next()

    def cancel_pending(self):
        self.pending.clear()
        if not self.active:
            self.batch_done.emit()

    def close(self):
        self.closed = True
        self.pending.clear()
        self.executor.shutdown(wait=False, cancel_futures=True)

    def _submit_next(self):
        if self.closed or self.active:
            return
        if not self.pending:
            self.batch_done.emit()
            return
        path = self.pending.popleft()
        self.active = True
        future = self.executor.submit(_import_one, self.library, path)

        def completed(future):
            if not self.closed:
                self._future_done.emit(path, future)

        future.add_done_callback(completed)

    def _handle_future(self, path, future):
        if self.closed:
            return
        try:
            result = future.result()
        except Exception as exc:
            result = {"status": "failed", "reason": str(exc)}
        self.item_done.emit(self.library, path, result)
        self.active = False
        self._submit_next()
