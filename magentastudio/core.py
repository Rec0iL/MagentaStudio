"""MagentaStudio core: generation jobs, with no Qt in it.

A job is one generation request (settings snapshot). The heavy lifting runs in
`engine.py`, a separate process started with the Magenta RealTime venv's
Python. One engine holds one model and stays alive between jobs, so only the
first generation with a model pays the ~30-60 s load/compile cost. Switching
models restarts the engine, which frees the GPU memory.

Contract used by the GUI (droopy):
    SUPPORTED, ACCEPT_DIRS, OPTION_DEFAULTS, expand_inputs()  - input tracks
    job_options(settings)   snapshot settings for one job (picks the seed)
    job_title(opts)         one-line name for the job card / history
    process(src, out_dir, opts, progress=, cancel=) -> Result
    ENGINE                  shared EngineClient (unload, idle check, shutdown)
    main()                  CLI
"""
from __future__ import annotations

import collections
import json
import os
import queue
import random
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

# The engine (JAX + magenta-rt + mrt_linux) lives in its own venv, made by setup.sh,
# which also records where it put things in engine.json. Settings can override both.
_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
ENGINE_HOME = _DATA_HOME / "magentastudio-engine"


def _setup_defaults() -> tuple[str, str]:
    cfg: dict = {}
    try:
        cfg = json.loads((ENGINE_HOME / "engine.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    python = cfg.get("python") or str(ENGINE_HOME / "venv" / "bin" / "python")
    home = (cfg.get("magenta_home") or os.environ.get("MAGENTA_HOME")
            or str(Path.home() / "Documents" / "Magenta"))  # magenta-rt's own default
    return python, home


DEFAULT_ENGINE_PYTHON, DEFAULT_MAGENTA_HOME = _setup_defaults()

ENGINE_SCRIPT = Path(__file__).resolve().parent / "engine.py"
MODELS = ("mrt2_small", "mrt2_base", "mrt3_base")
MODEL_LABELS = {"mrt2_small": "Small", "mrt2_base": "Base", "mrt3_base": "MRT3"}
ROLE_NAMES = ("bass", "drums", "other", "bass+drums", "bass+other",
              "drums+other", "bass+drums+other")

SUPPORTED: set[str] = {".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif"}
ACCEPT_DIRS: bool = False
OPTION_DEFAULTS: dict = {
    "model": "mrt2_small",
    "prompt": "disco funk",
    "duration": 10,
    "inputTrack": "",
    "trackSeconds": 0,          # 0 = whole track
    "roleBass": True,
    "roleDrums": False,
    "roleOther": False,
    "writeMix": True,
    "randomSeed": True,
    "seed": 1234,
    # MRT2 sampling (defaults of `mrt jax generate`)
    "temperature2": 1.3,
    "topK2": 40,
    "cfgStyle2": 3.0,
    # MRT3 sampling (defaults of the official A2A example)
    "temperature3": 1.0,
    "topK3": 30,
    "cfgStyle3": 1.4,
    "cfgAudio3": 0.6,
    "cfgRole3": 3.6,
    "unloadMinutes": 10,        # 0 = keep the model loaded until the app closes
    "notify": True,
    "enginePython": DEFAULT_ENGINE_PYTHON,
    "magentaHome": DEFAULT_MAGENTA_HOME,
}

PRESETS = ["disco funk", "ambient pads", "lo-fi hip hop", "techno", "jazz trio",
           "synthwave", "orchestral strings", "acoustic guitar", "funky bass", "drum and bass"]

Progress = Callable[[float, str], None]


class CoreError(Exception):
    """A job failed for a reason worth showing to the user."""


class Cancelled(Exception):
    """The job was cancelled (app closing)."""


@dataclass
class Result:
    status: str                    # done | error | skipped
    output: Path | None            # main output (played, revealed)
    message: str                   # one line for the job card
    files: list[Path] = field(default_factory=list)
    in_place: bool = False


# --------------------------------------------------------------------------- inputs
def is_candidate(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in SUPPORTED


def expand_inputs(paths: Iterable[str | Path]) -> list[Path]:
    """Audio files given on the command line / "Open with" -> input tracks."""
    out: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if is_candidate(p) and p not in out:
            out.append(p)
    return out


def unique_path(path: Path, overwrite: str = "rename") -> Path:
    """`rename` -> name (2).ext, name (3).ext ... ; `overwrite` -> path as given."""
    if overwrite == "overwrite" or not path.exists():
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not cand.exists():
            return cand
        n += 1


def check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled()


# --------------------------------------------------------------------------- jobs
def role_of(opts: dict) -> str | None:
    """Three role switches -> MRT3 role name; all off = None (model decides)."""
    parts = [n for n, k in (("bass", "roleBass"), ("drums", "roleDrums"), ("other", "roleOther"))
             if opts.get(k)]
    return "+".join(parts) if parts else None


def job_options(settings: dict) -> dict:
    """Snapshot of the settings for one job; draws the seed if it is random."""
    opts = {k: settings.get(k, v) for k, v in OPTION_DEFAULTS.items()}
    opts["seed"] = random.randrange(0, 2**31 - 1) if opts["randomSeed"] else int(opts["seed"])
    if opts["model"] not in MODELS:
        opts["model"] = OPTION_DEFAULTS["model"]
    return opts


def job_title(opts: dict) -> str:
    prompt = (opts.get("prompt") or "").strip()
    if opts["model"] == "mrt3_base":
        track = Path(opts.get("inputTrack") or "?").name
        role = role_of(opts) or "auto"
        return f"{track}  →  {role}" + (f"  ·  “{prompt}”" if prompt else "")
    return f"“{prompt or 'music'}”  ·  {MODEL_LABELS[opts['model']]}  ·  {opts['duration']:g}s"


def slug(text: str, limit: int = 32) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:limit].rstrip("-")) or "untitled"


def output_dir(opts: dict, custom_dir: str = "", mode: str = "magenta") -> Path:
    if mode == "custom" and custom_dir:
        return Path(custom_dir)
    return Path(opts.get("magentaHome") or DEFAULT_MAGENTA_HOME) / "magenta-rt-v3" / "outputs"


def build_request(opts: dict, out_dir: Path, overwrite: str = "rename") -> dict:
    """Settings snapshot -> engine request with resolved output paths."""
    model = opts["model"]
    seed = int(opts["seed"])
    if model == "mrt3_base":
        track = Path(opts.get("inputTrack") or "")
        if not opts.get("inputTrack"):
            raise CoreError("Choose an input track for MRT3 first")
        if not track.is_file():
            raise CoreError(f"Input track not found: {track}")
        role = role_of(opts)
        base = f"{slug(track.stem, 24)}_{(role or 'auto').replace('+', '-')}_{slug(opts['prompt'], 24)}_s{seed}"
        out = unique_path(out_dir / f"{base}.wav", overwrite)
        req = {
            "input": str(track), "role": role, "prompt": (opts.get("prompt") or "").strip(),
            "track_seconds": float(opts.get("trackSeconds") or 0),
            "temperature": float(opts["temperature3"]), "top_k": int(opts["topK3"]),
            "cfg_style": float(opts["cfgStyle3"]), "cfg_audio": float(opts["cfgAudio3"]),
            "cfg_role": float(opts["cfgRole3"]), "seed": seed, "out": str(out),
            "mix_out": str(unique_path(out_dir / f"{out.stem}_mix.wav", overwrite))
                       if opts.get("writeMix") else "",
        }
    else:
        prompt = (opts.get("prompt") or "").strip()
        if not prompt:
            raise CoreError("Type a style prompt first")
        duration = float(opts["duration"])
        if not 0.5 <= duration <= 600:
            raise CoreError("Duration must be between 0.5 and 600 seconds")
        out = unique_path(out_dir / f"{model}_{slug(prompt)}_s{seed}.wav", overwrite)
        req = {
            "prompt": prompt, "duration": duration,
            "temperature": float(opts["temperature2"]), "top_k": int(opts["topK2"]),
            "cfg_style": float(opts["cfgStyle2"]), "seed": seed, "out": str(out),
        }
    return {"cmd": "generate", "model": model, **req}


# --------------------------------------------------------------------------- engine
class EngineClient:
    """Owns the engine process. Thread-safe; one job at a time."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._events: queue.Queue = queue.Queue()
        self._stderr: collections.deque[str] = collections.deque(maxlen=60)
        self.model: str | None = None
        self.last_used = 0.0
        self.busy = False

    # ---- process management
    @staticmethod
    def _python(python: str) -> Path:
        py = Path(python).expanduser()
        if not py.is_file():
            raise CoreError(f"Engine Python not found: {py} - run setup.sh, or pick it in Settings")
        return py

    def _start(self, model: str, python: str, magenta_home: str,
               progress: Progress, cancel: threading.Event | None) -> None:
        self.stop()
        env = dict(os.environ)
        env.update({
            "MAGENTA_HOME": magenta_home,
            # Grow GPU memory as needed instead of grabbing 75% up front, so the
            # desktop and other GPU apps keep working next to MagentaStudio.
            "XLA_PYTHON_CLIENT_PREALLOCATE": "false",
            "PYTHONUNBUFFERED": "1",
            "TF_CPP_MIN_LOG_LEVEL": "2",
        })
        self._events = queue.Queue()
        self._stderr.clear()
        self._proc = subprocess.Popen(
            [str(self._python(python)), "-u", str(ENGINE_SCRIPT), "--model", model],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, env=env, cwd=str(Path.home()), start_new_session=True,
        )
        proc, events = self._proc, self._events

        def pump_out() -> None:
            for line in proc.stdout:
                try:
                    events.put(json.loads(line))
                except ValueError:
                    pass
            events.put(None)  # process ended

        def pump_err() -> None:
            for line in proc.stderr:
                line = line.rstrip()
                if line and not re.match(r"^[WI]\d{4} ", line):  # glog warnings/info
                    self._stderr.append(line)
                    print(f"[engine] {line}", file=sys.stderr, flush=True)

        threading.Thread(target=pump_out, daemon=True).start()
        threading.Thread(target=pump_err, daemon=True).start()

        progress(0.01, f"Starting {MODEL_LABELS[model]} engine")
        while True:
            ev = self._next(cancel)
            if ev["event"] == "status":
                progress(0.02, ev["msg"])
            elif ev["event"] == "ready":
                self.model = model
                return
            elif ev["event"] == "error":
                self.stop()
                raise CoreError(ev["message"])

    def _next(self, cancel: threading.Event | None) -> dict:
        """Next engine event; raises if the engine died or the app is closing."""
        while True:
            if cancel is not None and cancel.is_set() and self._proc and not self.busy:
                self.stop()
                raise Cancelled()
            try:
                ev = self._events.get(timeout=0.25)
            except queue.Empty:
                continue
            if ev is None:
                tail = self.stderr_tail()
                self._proc = None
                self.model = None
                raise CoreError("The engine stopped unexpectedly" + (f": {tail}" if tail else ""))
            return ev

    def stderr_tail(self) -> str:
        for line in reversed(self._stderr):
            if re.search(r"(Error|error|Exception)", line):
                return line.strip()[:240]
        return ""

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            self.model = None
            if proc is None or proc.poll() is not None:
                return
            try:
                proc.stdin.write('{"cmd": "quit"}\n')
                proc.stdin.flush()
                proc.wait(timeout=5)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                proc.wait(timeout=5)

    def unload_if_idle(self, minutes: float) -> bool:
        """Stops the engine if it has been idle for `minutes` (0 = never)."""
        with self._lock:
            if (minutes and self._proc is not None and not self.busy
                    and time.time() - self.last_used > minutes * 60):
                self.stop()
                return True
        return False

    # ---- jobs
    def run(self, request: dict, python: str, magenta_home: str, progress: Progress,
            cancel: threading.Event | None) -> dict:
        with self._lock:
            model = request["model"]
            if self._proc is None or self._proc.poll() is not None or self.model != model:
                self._start(model, python, magenta_home, progress, cancel)
            self.busy = True
            try:
                self._proc.stdin.write(json.dumps(request) + "\n")
                self._proc.stdin.flush()
                sent_cancel = False
                while True:
                    if cancel is not None and cancel.is_set() and not sent_cancel:
                        self._proc.stdin.write('{"cmd": "cancel"}\n')
                        self._proc.stdin.flush()
                        sent_cancel = True
                    ev = self._next(None)
                    kind = ev["event"]
                    if kind == "progress":
                        progress(ev["frac"], ev["msg"])
                    elif kind == "done":
                        return ev
                    elif kind == "cancelled":
                        raise Cancelled()
                    elif kind == "error":
                        raise CoreError(ev["message"])
            finally:
                self.busy = False
                self.last_used = time.time()


ENGINE = EngineClient()


# --------------------------------------------------------------------------- the job
def process(src: Path | None, out_dir: Path, opts: dict, *, progress: Progress | None = None,
            cancel: threading.Event | None = None) -> Result:
    """Run one generation. `opts` is a job_options() snapshot plus `overwrite`.

    `src` is unused (the input track, if any, is opts["inputTrack"]); it exists
    for the droopy worker contract.
    """
    progress = progress or (lambda f, m: None)
    check(cancel)
    req = build_request(opts, out_dir, opts.get("overwrite", "rename"))
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        done = ENGINE.run(req, opts.get("enginePython") or DEFAULT_ENGINE_PYTHON,
                          opts.get("magentaHome") or DEFAULT_MAGENTA_HOME, progress, cancel)
    except Cancelled:
        for key in ("out", "mix_out"):
            if req.get(key):
                Path(req[key]).unlink(missing_ok=True)
        raise
    files = [Path(f) for f in done["files"]]
    main_out = files[1] if req.get("mix_out") and len(files) > 1 else files[0]
    msg = f"{done['seconds']:.1f}s generated in {done['elapsed']:.0f}s  ·  seed {opts['seed']}"
    if len(files) > 1:
        msg += "  ·  + mix"
    progress(1.0, "Done")
    return Result("done", main_out, msg, files)


# --------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    """`python3 -m magentastudio.core --prompt "..."` - terminal use without the GUI."""
    import argparse
    import sys

    d = OPTION_DEFAULTS
    ap = argparse.ArgumentParser(description="Generate music with Magenta RealTime (JAX).")
    ap.add_argument("--model", choices=MODELS, default=d["model"])
    ap.add_argument("--prompt", default=d["prompt"])
    ap.add_argument("--duration", type=float, default=d["duration"], help="seconds (MRT2)")
    ap.add_argument("--input", default="", help="input track (MRT3)")
    ap.add_argument("--track-seconds", type=float, default=0, help="use only the first N s (MRT3)")
    ap.add_argument("--role", choices=ROLE_NAMES, default=None, help="MRT3 role (default: model decides)")
    ap.add_argument("--no-mix", action="store_true", help="MRT3: do not write the mix")
    ap.add_argument("--seed", type=int, default=None, help="default: random")
    ap.add_argument("--temperature", type=float, default=None)
    ap.add_argument("--top-k", type=int, default=None)
    ap.add_argument("--cfg-style", type=float, default=None)
    ap.add_argument("--cfg-audio", type=float, default=None)
    ap.add_argument("--cfg-role", type=float, default=None)
    ap.add_argument("-o", "--out", help="output folder (default: $MAGENTA_HOME/magenta-rt-v3/outputs)")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--engine-python", default=d["enginePython"], help="python of the engine venv")
    ap.add_argument("--magenta-home", default=os.environ.get("MAGENTA_HOME", d["magentaHome"]))
    a = ap.parse_args(argv)

    s = dict(d, model=a.model, prompt=a.prompt, duration=a.duration, inputTrack=a.input,
             trackSeconds=a.track_seconds, writeMix=not a.no_mix, enginePython=a.engine_python,
             magentaHome=a.magenta_home, randomSeed=a.seed is None, seed=a.seed or 0)
    if a.role:
        s.update(roleBass="bass" in a.role, roleDrums="drums" in a.role, roleOther="other" in a.role)
    elif a.model == "mrt3_base":
        s.update(roleBass=False, roleDrums=False, roleOther=False)
    suffix = "3" if a.model == "mrt3_base" else "2"
    for arg, key in (("temperature", "temperature"), ("top_k", "topK"), ("cfg_style", "cfgStyle"),
                     ("cfg_audio", "cfgAudio"), ("cfg_role", "cfgRole")):
        if getattr(a, arg) is not None:
            s[key + suffix] = getattr(a, arg)
    opts = job_options(s)
    opts["overwrite"] = "overwrite" if a.overwrite else "rename"
    out_dir = Path(a.out) if a.out else output_dir(opts)

    def show(frac: float, msg: str) -> None:
        print(f"\r[{frac * 100:5.1f}%] {msg:<60}", end="", file=sys.stderr, flush=True)

    print(job_title(opts), file=sys.stderr)
    try:
        res = process(None, out_dir, opts, progress=show)
    except CoreError as exc:
        print(f"\n[FAIL] {exc}", file=sys.stderr)
        return 1
    finally:
        ENGINE.stop()
    print(f"\n[ok  ] {res.message}")
    for f in res.files:
        print(f"       {f}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
