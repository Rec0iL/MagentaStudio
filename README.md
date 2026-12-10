<p align="center">
  <img src="packaging/magentastudio.svg" width="96" alt="MagentaStudio icon">
</p>

<h1 align="center">MagentaStudio</h1>

<p align="center">
  <b>Generate music with Magenta RealTime on Linux: text-to-music <i>and</i> MRT3 accompaniment, on your NVIDIA GPU.</b><br>
  A desktop app plus the <code>mrt-linux</code> command-line tool and Python package.
</p>

<p align="center">
  <img src="docs/mrt3-dark.png" width="49%" alt="MRT3 accompaniment mode, dark theme">
  <img src="docs/mrt2-light.png" width="49%" alt="Text-to-music mode, light theme">
</p>

> **Unofficial.** This is a community project. It is not made, endorsed or supported by Google
> or the Magenta team. It builds on the open-source [Magenta RealTime](https://github.com/magenta/magenta-realtime)
> package and its published model weights.

## Why

[Magenta RealTime](https://github.com/magenta/magenta-realtime) 3.0 ships two model families:

| | What it does | Upstream on Linux |
|---|---|---|
| **MRT2** (`mrt2_small`, `mrt2_base`) | text prompt → music | ✅ JAX |
| **MRT3** (`mrt3_base`) | your track → a new part that plays along (bass, drums, other) | ❌ MLX only, Apple Silicon |

This repo adds **MRT3 audio-to-audio on JAX**, so the accompaniment model runs on an NVIDIA GPU
under Linux, and wraps all three models in a simple app.

- **Generate**: type a style ("disco funk", "jazz trio"…) or pick a preset, set a length, go.
- **Accompany** (MRT3): pick a song, choose which parts to play (bass / drums / other) and an optional
  style. The result follows your track's tempo and harmony, and is saved alone and as a mix.
- **Results list** with ▶ play, stop, reveal, retry, and the **seed** of every result.
  Same seed + same settings = same music.
- **History** of past generations: play them, or **Reuse** to load their settings back.
- **All the knobs on the main panel**: temperature, top-k, style / input / role guidance, with a reset button.
- Desktop notification when a job finishes, prompt presets, light and dark theme, an animated
  waveform background, "Open with → MagentaStudio" for audio files.
- **Half the GPU memory**: weights are kept in bfloat16 (the models compute in bfloat16 anyway),
  so Base and MRT3 fit in about 5 GB instead of 10 GB.

## Requirements

- Linux x86-64 with an **NVIDIA GPU** and a recent driver (`nvidia-smi` should work).
  About **6 GB of free GPU memory** for Base / MRT3, 2 GB for Small. (CPU works too, but very slowly.)
- **~25 GB of disk** for all three models (1.1 GB Small, 9.8 GB Base, 9.5 GB MRT3, plus shared files),
  and ~6 GB for the Python environment.
- [`uv`](https://docs.astral.sh/uv/) (recommended) or Python 3.12 / 3.13.
- For the window: PySide6 6.6+ with QtQuick and QtMultimedia. The distro package is used if it is
  there (Fedora: `python3-pyside6`, Arch: `pyside6`); otherwise `setup.sh` installs it into the
  engine environment for you.

## Install

```bash
git clone https://github.com/Rec0iL/MagentaStudio.git
cd MagentaStudio
./setup.sh
```

`setup.sh` creates the engine environment (JAX with CUDA + `magenta-rt` + this package),
downloads the models, installs the `mrt-linux` command and adds **MagentaStudio** to your
application menu. Re-running it is safe; downloads skip what is already there.

| Option | Default | |
|---|---|---|
| `--models small,base,mrt3` | `all` | which models to download (`all` / `none` / any of the three) |
| `--magenta-home DIR` | `~/Documents/Magenta` | where model files go: pick a big drive |
| `--venv DIR` | `~/.local/share/magentastudio-engine/venv` | where the engine environment goes |
| `--jax cuda12` | `cuda13` | JAX build: `cuda13`, `cuda12` or `cpu` |
| `--no-app` | | command-line tool only, no desktop app |

Example: small home partition, models and environment on a data drive:

```bash
./setup.sh --magenta-home /mnt/data/Magenta --venv /mnt/data/mrt-engine
```

Already using Magenta RealTime? Point `--magenta-home` at your existing `MAGENTA_HOME`
and the downloads are skipped.

## Using the app

Start **MagentaStudio** from the application menu, or run `magentastudio`.

1. Pick the model in the header: **Small**, **Base** or **MRT3 · accompany**.
2. **Small / Base**: type a style, set the length (2–60 s), press **Generate**.
3. **MRT3**: choose a track (wav, flac, ogg, mp3, aiff; or drop one on the window), switch on the
   parts it should play, optionally type a style, press **Generate**.
4. Results appear below. Press ▶ to listen, ↗ to show the file. Pressing Generate again while
   one is running queues the next job.

The first generation with a model takes about a minute, because it loads the model onto the GPU and
compiles it. After that it stays loaded: switching models or **Free GPU** gives the memory
back, and so does a configurable idle timeout.

| Control | Meaning |
|---|---|
| Temperature | higher = more surprising, lower = safer and more repetitive |
| Top-k | how many candidate tokens are considered per step |
| Style guidance | how strongly the prompt is followed |
| Input guidance (MRT3) | how tightly the part locks to your track |
| Role guidance (MRT3) | how strictly it sticks to the chosen parts |
| Seed | random each time, or fixed to reproduce a result |
| Use first N s (MRT3) | only accompany the start of a long song (0 = all of it) |
| Also save mix (MRT3) | also write `<name>_mix.wav` (your track + the new part) |

Files go to `$MAGENTA_HOME/magenta-rt-v3/outputs` (or a folder you choose in Settings) and are named
`<model>_<prompt>_s<seed>.wav` or `<track>_<parts>_<prompt>_s<seed>.wav`.

## Command line

```bash
# MRT2: text → music
mrt-linux generate --model mrt2_base --prompt "synthwave" --seconds 20 -o synthwave.wav

# MRT3: a bass line and drums for your song, plus a mix
mrt-linux accompany song.wav --role bass+drums --prompt "funk" -o parts.wav --mix mix.wav
```

Run `mrt-linux generate --help` / `mrt-linux accompany --help` for every option (`--seed`,
`--temperature`, `--top-k`, `--cfg-style`, `--cfg-audio`, `--cfg-role`, `--seconds`, `--float32`).
Roles: `bass`, `drums`, `other`, or any combination such as `bass+other`.

## Python

```python
from mrt_linux import MagentaRTA2AJax, load_audio, load_system, generate_mrt2

# MRT3 accompaniment
mrt3 = MagentaRTA2AJax()                      # bfloat16 weights by default
part = mrt3.generate(load_audio("song.wav"), prompt="funky bass", role="bass", seed=7)
part.write("bass.wav")

# MRT2 text-to-music
mrt2 = load_system("mrt2_small")
generate_mrt2(mrt2, "ambient pads", seconds=15, seed=1).write("pads.wav")
```

Both take `progress(i, n)` and `should_stop()` callbacks. `MAGENTA_HOME` must point at the model files
(the `mrt-linux` launcher sets it for you).

## How it works

- **MRT3 on JAX** (`mrt_linux/a2a.py`): your track is encoded with the JAX SpectroStream encoder
  (stereo, 48 kHz, 25 frames per second). The `mrt3_base` Depthformer then runs one 40 ms step per
  frame, conditioned on that frame's input tokens, the MusicCoCa style tokens and the role.
  Guidance is passed as the model's discretized CFG tokens, the same way the official MLX path does it.
  Defaults follow the official MLX example (temperature 1.0, top-k 30, guidance 1.4 / 0.6 / 3.6).
- **bfloat16 weights** (`mrt_linux/system.py`): the checkpoint is loaded on the CPU and its Depthformer
  matrices are cast to bfloat16 before they reach the GPU. The output matched a float32 run in level,
  brightness and tempo. Use `--float32` to compare.
- **Seeds**: upstream's JAX sampler always starts from the same random key, so a prompt always gives
  the same clip. `seeded_initial_state()` builds the stream state from a seed of your choice.
- **The app** runs its window on the system Python (or the engine venv's PySide6) and does all
  generation in a separate **engine** process inside the JAX environment. The two talk JSON over
  stdin/stdout. One engine holds one model; switching models restarts it, which frees the GPU memory.

Nothing in the upstream `magenta-rt` package is modified: `mrt_linux` installs next to it from PyPI
(`magenta-rt[jax]` 3.0.x). It uses a few private members of `MagentaRTSystem`, so it is pinned to 3.0.x.

## Speed

Measured on a Quadro RTX 5000 (16 GB, 2019 Turing card) after the first, compiling run:

| Model | 10 s of audio takes | Real-time factor |
|---|---|---|
| mrt2_small | ~8 s | ~1.3× |
| mrt2_base | ~20 s | ~0.5× |
| mrt3_base | ~25–35 s | ~0.3–0.5× |

Newer cards are faster. Generation is offline (file in, file out); live jamming is not supported.

## Troubleshooting

- **"Out of GPU memory"**: close other GPU apps (browsers and games hold memory too), use Small, or
  press **Free GPU** before switching. The engine does not grab all GPU memory up front.
- **JAX does not see the GPU** (`setup.sh` warns): check `nvidia-smi`. Older drivers may need
  `./setup.sh --jax cuda12`.
- **The window does not open**: run `magentastudio` in a terminal to see the error. Missing PySide6 parts:
  re-run `./setup.sh`, which installs PySide6 into the engine environment when the system one is incomplete.
- **Models are somewhere else**: *Settings → Model files (MAGENTA_HOME)* and *Engine Python* can be
  changed in the app; setup writes them to `~/.local/share/magentastudio-engine/engine.json`.
- **Engine log**: errors from the engine show on the job row; the full traceback is printed when you
  start `magentastudio` from a terminal.

## Uninstall

```bash
./uninstall.sh              # app, menu entry, commands
./uninstall.sh --engine     # also the engine environment (model files are kept)
./uninstall.sh --purge      # also settings and history
```

Model files stay in your `--magenta-home` folder; delete it by hand if you want the space back.

## Development

```bash
./install.sh --link                       # menu entry that runs this checkout
python3 -m unittest tests.test_core       # fast tests, no GPU
MAGENTASTUDIO_SLOW=1 python3 -m unittest tests.test_core   # plus one real generation
```

Layout: `mrt_linux/` (models, CLI), `magentastudio/` (`core.py` jobs and engine client, `engine.py`
the GPU process, `backend.py` the Qt bridge), `qml/` (UI), `shaders/bg.frag` (background; recompile with
`qsb-qt6 --glsl "100 es,120,150" --hlsl 50 --msl 12 -o shaders/bg.frag.qsb shaders/bg.frag`).
The app was scaffolded with the [droopy](https://github.com/Rec0iL/droopy) Claude Code skill;
`droopy.json` records its choices.

## License

The code in this repository is released under the [MIT License](LICENSE).

It depends on, and downloads, third-party work under its own terms:

- **Magenta RealTime** code: [Apache 2.0](https://github.com/magenta/magenta-realtime/blob/main/LICENSE).
- **Model weights**: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode), plus the
  terms of use in the model cards ([MRT2](https://github.com/magenta/magenta-realtime/blob/main/MODEL-MRT2.md#terms-of-use),
  [MRT3](https://github.com/magenta/magenta-realtime/blob/main/MODEL-MRT3.md#terms-of-use)).
  You are responsible for how you use what you generate.
- **PySide6 / Qt**: LGPL v3.

"Magenta" and "Magenta RealTime" are names of Google's project, used here only to say what this
tool works with.
