"""Background worker that runs generation jobs off the GUI thread."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from . import core


class Worker(QObject):
    progress = Signal(int, float, str)               # job id, 0..1, message
    finished = Signal(int, str, str, str, bool)      # id, status, output, message, in_place

    def __init__(self) -> None:
        super().__init__()
        self.cancel_event = threading.Event()        # app is closing
        self._job_stop = threading.Event()           # stop the current job only

    def stop_current(self) -> None:
        """Thread-safe: ask the running job to stop at the next frame."""
        self._job_stop.set()

    @Slot(int, str, dict)
    def run(self, job_id: int, src: str, opts: dict) -> None:
        if self.cancel_event.is_set():
            self.finished.emit(job_id, "error", "", "Cancelled", False)
            return
        stop = threading.Event()
        self._job_stop = stop
        if self.cancel_event.is_set():
            stop.set()
        last = [0.0, ""]

        def cb(frac: float, msg: str) -> None:
            if abs(frac - last[0]) >= 0.004 or msg != last[1] or frac >= 1.0:
                last[0], last[1] = frac, msg
                self.progress.emit(job_id, max(0.0, min(1.0, frac)), msg)

        try:
            out_dir = Path(opts.pop("outDir"))
            res = core.process(Path(src) if src else None, out_dir, opts, progress=cb, cancel=stop)
            self.finished.emit(job_id, res.status, str(res.output or ""), res.message, res.in_place)
        except core.Cancelled:
            self.finished.emit(job_id, "skipped", "", "Stopped", False)
        except core.CoreError as exc:
            self.finished.emit(job_id, "error", "", str(exc), False)
        except Exception as exc:  # noqa: BLE001 - never kill the worker thread
            self.finished.emit(job_id, "error", "", f"{type(exc).__name__}: {exc}", False)
