"""QObject exposed to QML: generation queue + settings."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import (Property, QAbstractListModel, QModelIndex, QObject,
                            Qt, QThread, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QDesktopServices

from . import core
from .settings import Store
from .worker import Worker


class JobModel(QAbstractListModel):
    _FIELDS = ["jobId", "name", "source", "sourceDir", "output", "progress", "status",
               "message", "modelName", "seed"]
    ROLE = {Qt.UserRole + 1 + i: f.encode() for i, f in enumerate(_FIELDS)}

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, Any]] = []

    def roleNames(self):  # noqa: N802
        return self.ROLE

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        name = self.ROLE.get(role)
        return self.rows[index.row()].get(name.decode()) if name else None

    def prepend(self, row: dict[str, Any]) -> None:
        """Newest generation on top."""
        self.beginInsertRows(QModelIndex(), 0, 0)
        self.rows.insert(0, row)
        self.endInsertRows()

    def find(self, job_id: int) -> int:
        for i, r in enumerate(self.rows):
            if r["jobId"] == job_id:
                return i
        return -1

    def update(self, job_id: int, **fields: Any) -> None:
        i = self.find(job_id)
        if i < 0:
            return
        self.rows[i].update(fields)
        idx = self.index(i)
        roles = [r for r, n in self.ROLE.items() if n.decode() in fields]
        self.dataChanged.emit(idx, idx, roles)

    def remove_where(self, pred) -> None:
        for i in range(len(self.rows) - 1, -1, -1):
            if pred(self.rows[i]):
                self.beginRemoveRows(QModelIndex(), i, i)
                del self.rows[i]
                self.endRemoveRows()


class Backend(QObject):
    settingsChanged = Signal()
    stateChanged = Signal()
    historyChanged = Signal()
    engineChanged = Signal()
    toast = Signal(str)
    _startJob = Signal(int, str, dict)

    def __init__(self) -> None:
        super().__init__()
        self.store = Store()
        self.model = JobModel()
        self._next_id = 1
        self._running: int | None = None

        self.thread = QThread()
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self._startJob.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.thread.start()

        # Free the GPU after `unloadMinutes` without generating.
        self._idle = QTimer(self)
        self._idle.setInterval(30_000)
        self._idle.timeout.connect(self._check_idle)
        self._idle.start()

    # ------------------------------------------------------------------ lifecycle
    def shutdown(self) -> None:
        self.worker.cancel_event.set()
        self.worker.stop_current()
        self.thread.quit()
        self.thread.wait(8000)
        core.ENGINE.stop()

    # ------------------------------------------------------------------ properties
    @Property("QVariantMap", notify=settingsChanged)
    def settings(self):
        return dict(self.store.data)

    @Property(QObject, constant=True)
    def jobs(self):
        return self.model

    @Property("QVariantList", constant=True)
    def presets(self):
        return list(core.PRESETS)

    @Property(str, constant=True)
    def defaultOutputDir(self):  # noqa: N802
        return str(core.output_dir(self.store.data))

    @Property(float, notify=stateChanged)
    def overallProgress(self):  # noqa: N802
        rows = self.model.rows
        if not rows:
            return 0.0
        return sum(1.0 if r["status"] in ("done", "error", "skipped") else r["progress"]
                   for r in rows) / len(rows)

    @Property(bool, notify=stateChanged)
    def busy(self):
        return any(r["status"] in ("queued", "working") for r in self.model.rows)

    @Property(int, notify=stateChanged)
    def jobCount(self):  # noqa: N802
        return len(self.model.rows)

    @Property(int, notify=stateChanged)
    def doneCount(self):  # noqa: N802
        return sum(1 for r in self.model.rows if r["status"] in ("done", "error", "skipped"))

    @Property(int, notify=stateChanged)
    def failedCount(self):  # noqa: N802
        return sum(1 for r in self.model.rows if r["status"] == "error")

    @Property(str, notify=stateChanged)
    def mascotState(self):  # noqa: N802
        rows = self.model.rows
        if any(r["status"] in ("queued", "working") for r in rows):
            return "working"
        if rows and rows[0]["status"] == "error":
            return "error"
        return "done" if any(r["status"] == "done" for r in rows) else "idle"

    @Property(str, notify=engineChanged)
    def engineModel(self):  # noqa: N802
        """Model currently loaded on the GPU ("" = none)."""
        return core.ENGINE.model or ""

    @Property("QVariantList", notify=historyChanged)
    def history(self):
        out = []
        hist = self.store.history
        for i in range(len(hist) - 1, max(-1, len(hist) - 101), -1):
            h = hist[i]
            out.append({"index": i, "name": h.get("name") or Path(h.get("source", "")).name,
                        "output": h.get("output", ""), "status": h.get("status", ""),
                        "time": h.get("time", 0), "model": h.get("opts", {}).get("model", ""),
                        "seed": h.get("opts", {}).get("seed", ""),
                        "canReuse": bool(h.get("opts"))})
        return out

    # ------------------------------------------------------------------ settings
    @Slot(str, "QVariant")
    def setSetting(self, key: str, value: Any) -> None:  # noqa: N802
        if isinstance(value, float) and key in ("duration", "trackSeconds", "topK2", "topK3",
                                                "seed", "unloadMinutes"):
            value = int(round(value)) if key != "duration" else round(value, 1)
        if self.store.set(key, value):
            self.settingsChanged.emit()

    @Slot(str)
    def setInputTrack(self, url_or_path: str) -> None:  # noqa: N802
        path = QUrl(url_or_path).toLocalFile() if "://" in url_or_path else url_or_path
        if not path:
            return
        self.store.set("inputTrack", path)
        self.store.set("lastDir", str(Path(path).parent))
        self.store.set("model", "mrt3_base")
        self.settingsChanged.emit()

    @Slot(int)
    def reuseHistory(self, index: int) -> None:  # noqa: N802
        """Load the settings of a past generation (same seed) back into the panel."""
        if not 0 <= index < len(self.store.history):
            return
        opts = self.store.history[index].get("opts") or {}
        for k, v in opts.items():
            if k in core.OPTION_DEFAULTS and k not in ("enginePython", "magentaHome"):
                self.store.set(k, v)
        self.store.set("randomSeed", False)
        self.settingsChanged.emit()
        self.toast.emit(f"Settings and seed {opts.get('seed', '')} loaded")

    # ------------------------------------------------------------------ queue
    @Slot("QVariantList")
    def addUrls(self, urls: list) -> None:  # noqa: N802
        paths = [u.toLocalFile() if isinstance(u, QUrl) else QUrl(str(u)).toLocalFile() or str(u)
                 for u in urls]
        self.addPaths([p for p in paths if p])

    def addPaths(self, paths: list[str]) -> None:  # noqa: N802
        """Audio files from the command line / "Open with" become the MRT3 input track."""
        tracks = core.expand_inputs(paths)
        if not tracks:
            if paths:
                self.toast.emit("Not an audio file MRT3 can read")
            return
        self.setInputTrack(str(tracks[0]))
        self.toast.emit(f"Input track: {tracks[0].name}")

    @Slot()
    def generate(self) -> None:
        opts = core.job_options(self.store.data)
        try:  # validate now so mistakes show up as a toast, not a failed card
            core.build_request(opts, Path("/nonexistent"), "overwrite")
        except core.CoreError as exc:
            self.toast.emit(str(exc))
            return
        track = opts.get("inputTrack") if opts["model"] == "mrt3_base" else ""
        self.model.prepend({
            "jobId": self._next_id, "name": core.job_title(opts), "source": track or "",
            "sourceDir": str(Path(track).parent) if track else "", "output": "",
            "progress": 0.0, "status": "queued", "message": "Waiting…",
            "modelName": opts["model"], "seed": opts["seed"], "opts": opts,
        })
        self._next_id += 1
        self.stateChanged.emit()
        self._pump()

    @Slot(int)
    def removeJob(self, job_id: int) -> None:  # noqa: N802
        i = self.model.find(job_id)
        if i < 0:
            return
        if self.model.rows[i]["status"] == "working":
            self.worker.stop_current()   # finishes as "Stopped", card stays
            return
        self.model.remove_where(lambda r: r["jobId"] == job_id)
        self.stateChanged.emit()

    @Slot()
    def clearFinished(self) -> None:  # noqa: N802
        self.model.remove_where(lambda r: r["status"] in ("done", "error", "skipped"))
        self.stateChanged.emit()

    @Slot()
    def retryFailed(self) -> None:  # noqa: N802
        for r in self.model.rows:
            if r["status"] == "error":
                self.model.update(r["jobId"], status="queued", progress=0.0, output="",
                                  message="Waiting…")
        self.stateChanged.emit()
        self._pump()

    @Slot()
    def unloadEngine(self) -> None:  # noqa: N802
        if self._running is None:
            core.ENGINE.stop()
            self.engineChanged.emit()
            self.toast.emit("Model unloaded - GPU memory freed")

    def _out_dir(self) -> str:
        s = self.store.data
        return str(core.output_dir(s, s.get("customDir", ""), s.get("outputMode", "magenta")))

    def _pump(self) -> None:
        if self._running is not None:
            return
        for r in reversed(self.model.rows):  # oldest queued first
            if r["status"] == "queued":
                self._running = r["jobId"]
                self.model.update(r["jobId"], status="working", message="Starting…")
                self.stateChanged.emit()
                opts = dict(r["opts"])
                opts.update({"outDir": self._out_dir(), "overwrite": self.store.data["overwrite"]})
                self._startJob.emit(r["jobId"], r["source"], opts)
                return
        self.stateChanged.emit()

    @Slot(int, float, str)
    def _on_progress(self, job_id: int, frac: float, msg: str) -> None:
        self.model.update(job_id, progress=frac, message=msg)
        self.stateChanged.emit()
        self.engineChanged.emit()

    @Slot(int, str, str, str, bool)
    def _on_finished(self, job_id: int, status: str, output: str, message: str, in_place: bool) -> None:
        i = self.model.find(job_id)
        self._running = None
        if i >= 0:
            row = self.model.rows[i]
            self.model.update(job_id, status=status, output=output, message=message,
                              progress=1.0 if status != "error" else row["progress"])
            self.store.add_history(row["source"], output, status, name=row["name"], opts=row["opts"])
            self.historyChanged.emit()
            if self.store.data.get("notify") and message != "Stopped":
                self._notify(row["name"], status, message)
        self.stateChanged.emit()
        self.engineChanged.emit()
        self._pump()

    def _notify(self, title: str, status: str, message: str) -> None:
        exe = shutil.which("notify-send")
        if not exe:
            return
        head = "Generation finished" if status == "done" else "Generation failed"
        try:
            subprocess.Popen([exe, "-a", "MagentaStudio", "-i", "magentastudio",
                              head, f"{title}\n{message}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def _check_idle(self) -> None:
        if self._running is None and core.ENGINE.unload_if_idle(
                float(self.store.data.get("unloadMinutes") or 0)):
            self.engineChanged.emit()

    # ------------------------------------------------------------------ misc
    @Slot(str)
    def reveal(self, path: str) -> None:
        if not path:
            return
        p = Path(path)
        target = p.parent if p.is_file() or not p.exists() else p
        while not target.exists() and target != target.parent:
            target = target.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    @Slot()
    def revealOutputs(self) -> None:  # noqa: N802
        d = Path(self._out_dir())
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    @Slot(str)
    def openExternally(self, path: str) -> None:  # noqa: N802
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @Slot(str, result=str)
    def fileName(self, path: str) -> str:  # noqa: N802
        return Path(path).name if path else ""

    @Slot(str, result=bool)
    def fileExists(self, path: str) -> bool:  # noqa: N802
        return bool(path) and Path(path).is_file()

    @Slot(int, result=str)
    def timeAgo(self, stamp: int) -> str:  # noqa: N802
        d = max(0, int(time.time()) - int(stamp or 0))
        for unit, sec in (("d", 86400), ("h", 3600), ("min", 60)):
            if d >= sec:
                return f"{d // sec} {unit} ago"
        return "just now"

    @Slot()
    def clearHistory(self) -> None:  # noqa: N802
        self.store.clear_history()
        self.historyChanged.emit()

    @Slot(str, result=str)
    def toLocalPath(self, url: str) -> str:  # noqa: N802
        return QUrl(url).toLocalFile()
