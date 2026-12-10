"""MagentaStudio generation engine.

Runs inside the engine venv (JAX + magenta-rt + mrt_linux), never in the GUI
process. One process holds one model; the GUI restarts it to switch models,
which also gives the GPU memory back.

    python engine.py --model mrt2_small|mrt2_base|mrt3_base

Protocol (JSON, one object per line):
  stdin   {"cmd": "generate", ...job}   {"cmd": "cancel"}   {"cmd": "quit"}
  stdout  {"event": "status", "msg"}          while loading
          {"event": "ready", "model", "load_s"}
          {"event": "progress", "frac", "msg"}
          {"event": "done", "files", "seconds", "elapsed"}
          {"event": "cancelled"}   {"event": "error", "message"}
Library output goes to stderr so stdout stays clean.
"""
from __future__ import annotations

import argparse
import json
import logging
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

# mrt_linux ships next to this package; use that copy so GUI and engine match.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_OUT = sys.stdout
sys.stdout = sys.stderr  # anything the libraries print must not corrupt the protocol

FRAME_RATE = 25
SAMPLE_RATE = 48_000
ROLE_NAMES = ('bass', 'drums', 'other', 'bass+drums', 'bass+other',
              'drums+other', 'bass+drums+other')


def emit(**event) -> None:
    _OUT.write(json.dumps(event) + "\n")
    _OUT.flush()


class Stop(Exception):
    pass


class Engine:
    def __init__(self, model: str):
        logging.getLogger("absl").setLevel(logging.ERROR)  # bf16/f32 spec warnings
        self.model = model
        t0 = time.time()
        if model == "mrt3_base":
            from mrt_linux import MagentaRTA2AJax
            emit(event="status", msg="Loading MRT3 + codec (first run compiles, ~1 min)")
            self.a2a = MagentaRTA2AJax()
            self.system = self.a2a.system
        else:
            from mrt_linux import load_system
            emit(event="status", msg=f"Loading {model} (first run compiles, ~1 min)")
            self.a2a = None
            self.system = load_system(model)
        self.load_s = time.time() - t0

    # ------------------------------------------------------------------ jobs
    def run(self, job: dict, cancel: threading.Event) -> dict:
        import soundfile as sf

        t0 = time.time()

        def progress(frac: float, msg: str) -> None:
            emit(event="progress", frac=round(float(frac), 4), msg=msg)

        if self.a2a is not None:
            samples, extra = self._run_a2a(job, progress, cancel.is_set)
        else:
            samples, extra = self._run_mrt2(job, progress, cancel.is_set)
        if cancel.is_set():
            raise Stop()

        progress(0.99, "Writing WAV")
        sf.write(job["out"], samples, SAMPLE_RATE, subtype="PCM_16")
        written = [job["out"]]
        for path, data in extra:
            sf.write(path, data, SAMPLE_RATE, subtype="PCM_16")
            written.append(path)
        return {"files": written, "seconds": round(len(samples) / SAMPLE_RATE, 2),
                "elapsed": round(time.time() - t0, 1)}

    def _run_mrt2(self, job, progress, should_stop):
        from mrt_linux import generate_mrt2

        progress(0.01, "Embedding the prompt")
        out = generate_mrt2(
            self.system, job["prompt"] or "music", job["duration"], seed=job["seed"],
            temperature=job["temperature"], top_k=job["top_k"], cfg_style=job["cfg_style"],
            progress=lambda i, n: progress(0.03 + 0.95 * i / n, f"Frame {i}/{n}"),
            should_stop=should_stop,
        )
        return out.samples.astype("float32"), []

    def _run_a2a(self, job, progress, should_stop):
        import numpy as np
        from mrt_linux import load_audio

        progress(0.01, "Reading the input track")
        track = load_audio(job["input"])
        if job.get("track_seconds"):
            track = track[:int(job["track_seconds"] * FRAME_RATE) * 1920]
        if len(track) < 1920:
            raise ValueError("The input track is shorter than 40 ms")
        progress(0.03, "Encoding the input track")
        out = self.a2a.generate(
            track, prompt=job["prompt"] or None, role=job["role"],
            cfg_scales={"musiccoca": job["cfg_style"], "audio": job["cfg_audio"],
                        "role": job["cfg_role"]},
            temperature=job["temperature"], top_k=job["top_k"], seed=job["seed"],
            progress=lambda i, n: progress(0.05 + 0.93 * i / n, f"Frame {i}/{n}"),
            should_stop=should_stop,
        )
        acc = out.samples.astype(np.float32)
        extra = []
        if job.get("mix_out"):
            n = min(len(acc), len(track))
            mix = 0.5 * track[:n] + 0.5 * acc[:n]
            mix /= max(1.0, float(np.abs(mix).max()))
            extra.append((job["mix_out"], mix))
        return acc, extra


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=["mrt2_small", "mrt2_base", "mrt3_base"])
    args = ap.parse_args()

    cancel = threading.Event()
    jobs: queue.Queue = queue.Queue()

    def reader() -> None:
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("cmd") == "cancel":
                cancel.set()
            else:
                jobs.put(msg)
        jobs.put({"cmd": "quit"})  # GUI went away

    threading.Thread(target=reader, daemon=True).start()

    try:
        engine = Engine(args.model)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        emit(event="error", message=f"Could not load {args.model}: {type(exc).__name__}: {exc}")
        return 1
    emit(event="ready", model=args.model, load_s=round(engine.load_s, 1))

    while True:
        msg = jobs.get()
        if msg.get("cmd") == "quit":
            return 0
        if msg.get("cmd") != "generate":
            continue
        cancel.clear()
        try:
            emit(event="done", **engine.run(msg, cancel))
        except Stop:
            emit(event="cancelled")
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            text = f"{type(exc).__name__}: {exc}"
            if "RESOURCE_EXHAUSTED" in text or "out of memory" in text.lower():
                text = "Out of GPU memory - close other GPU apps or use a smaller model"
            emit(event="error", message=text.splitlines()[0][:300])


if __name__ == "__main__":
    sys.exit(main())
