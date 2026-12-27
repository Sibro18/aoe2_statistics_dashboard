"""Spawn-safe dashboard jobs and Qt delivery coordination."""

from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path
from PySide6.QtCore import QObject, Signal
from aoe2_replay.application.queries import run_query
from aoe2_replay.ui.shared.formatting import match_columns
from aoe2_replay.ui.shared.formatting import format_time


def child_job(db_path, operation, payload):
    result = run_query(db_path, operation, payload)
    if operation != "analytics":
        return result
    kind = payload["kind"]
    matches = result.pop("matches", [])
    if kind == "apm":
        rows = []
        for m in matches:
            vals = [
                m.apm.get(k)
                for k in ("apm_min", "apm_median", "apm_max", "eapm_min", "eapm_median", "eapm_max")
            ]
            eff = m.apm.get("apm_efficiency")
            rows.append(
                match_columns(m)
                + [v if v is not None else "—" for v in vals]
                + [round(eff * 100, 1) if eff is not None else "—"]
            )
        result["table_rows"] = rows
    elif kind == "research":
        tech = payload["tech"]
        category = payload.get("category")
        result["table_rows"] = [
            match_columns(m)
            + [
                {"text": format_time(r.get(k)), "sort": r.get(k)}
                for k in ("clicked_at_ms", "started_at_ms", "finished_at_ms")
            ]
            for m in matches
            for r in m.researches
            if r.get("tech_name") == tech and (category is None or r.get("category") == category)
        ]
        result["quartiles"] = [
            q | {"label": f"{q['label']} {format_time(q['low_ms'])}–{format_time(q['high_ms'])}"}
            for q in result["quartiles"]
        ]
    return result


class JobSignals(QObject):
    complete = Signal(str, int, object, object)


class JobRunner:
    def __init__(self, parent=None, max_workers=1, executor=None):
        self.signals = JobSignals(parent)
        self.executor = executor or ProcessPoolExecutor(
            max_workers=max_workers, mp_context=multiprocessing.get_context("spawn")
        )
        self.generations = {}
        self.closed = False
        self.pending = {}

    def submit(self, db_path, operation, payload, channel="main"):
        if self.closed:
            return None
        generation = self.generations.get(channel, 0) + 1
        self.generations[channel] = generation
        previous = self.pending.get(channel)
        if previous is not None:
            previous.cancel()
        future = self.executor.submit(child_job, str(Path(db_path).resolve()), operation, payload)
        self.pending[channel] = future

        def done(f):
            if self.pending.get(channel) is f:
                self.pending.pop(channel, None)
            try:
                result = f.result()
                error = None
            except BaseException as exc:
                result = None
                error = f"{type(exc).__name__}: {exc}"
            if not self.closed and self.generations.get(channel) == generation:
                self.signals.complete.emit(channel, generation, result, error)

        future.add_done_callback(done)
        return generation

    def invalidate(self, channels):
        for channel in channels:
            self.generations[channel] = self.generations.get(channel, 0) + 1
            future = self.pending.pop(channel, None)
            if future is not None:
                future.cancel()

    def close(self):
        self.closed = True
        for f in tuple(self.pending.values()):
            f.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
