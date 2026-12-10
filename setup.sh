#!/usr/bin/env bash
# MagentaStudio setup: engine venv (JAX + magenta-rt + mrt_linux), model downloads,
# desktop app and the `mrt-linux` command.
#
#   ./setup.sh                          everything: CUDA 13 JAX, all three models, desktop app
#   ./setup.sh --models small,mrt3      only some models (small, base, mrt3 | all | none)
#   ./setup.sh --magenta-home DIR       where model files go (default: ~/Documents/Magenta)
#   ./setup.sh --jax cuda12             JAX build: cuda13 (default), cuda12 or cpu
#   ./setup.sh --venv DIR               engine venv location (default: ~/.local/share/magentastudio-engine/venv)
#   ./setup.sh --no-app                 skip the desktop app (CLI only)
#   ./setup.sh --help
#
# Re-running is safe: existing files are reused, downloads skip what is already there.
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
ENGINE_HOME="$DATA_HOME/magentastudio-engine"
VENV="$ENGINE_HOME/venv"
MAGENTA_HOME_DIR="${MAGENTA_HOME:-$HOME/Documents/Magenta}"
MODELS="all"
JAX="cuda13"
APP=1

while [[ $# -gt 0 ]]; do
    case "$1" in
        --models)        MODELS="$2"; shift 2 ;;
        --magenta-home)  MAGENTA_HOME_DIR="$2"; shift 2 ;;
        --jax)           JAX="$2"; shift 2 ;;
        --venv)          VENV="$2"; shift 2 ;;
        --no-app)        APP=0; shift ;;
        -h|--help)       sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $1 (try --help)" >&2; exit 1 ;;
    esac
done

say()  { printf '\033[1;35m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!! \033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mxx \033[0m %s\n' "$*" >&2; exit 1; }

case "$JAX" in
    cuda13) JAX_SPEC='jax[cuda13]' ;;
    cuda12) JAX_SPEC='jax[cuda12]' ;;
    cpu)    JAX_SPEC='jax' ;;
    *) die "--jax must be cuda13, cuda12 or cpu" ;;
esac

[[ "$MODELS" == "all" ]] && MODELS="small,base,mrt3"
[[ "$MODELS" == "none" ]] && MODELS=""
for m in ${MODELS//,/ }; do
    [[ "$m" =~ ^(small|base|mrt3)$ ]] || die "unknown model '$m' (use small, base, mrt3, all or none)"
done

MAGENTA_HOME_DIR="$(mkdir -p "$MAGENTA_HOME_DIR" && cd "$MAGENTA_HOME_DIR" && pwd)"
ASSETS="$MAGENTA_HOME_DIR/magenta-rt-v3"

# ---------------------------------------------------------------- disk space
need_gb=0
for m in ${MODELS//,/ }; do
    case "$m" in small) need_gb=$((need_gb + 2)) ;; base) need_gb=$((need_gb + 10)) ;; mrt3) need_gb=$((need_gb + 10)) ;; esac
done
[[ -n "$MODELS" ]] && need_gb=$((need_gb + 2))   # shared resources
free_gb=$(df -Pk "$MAGENTA_HOME_DIR" | awk 'NR==2 {print int($4 / 1048576)}')
say "Model files → $ASSETS  (up to ~${need_gb} GB needed, ${free_gb} GB free)"
if (( free_gb < need_gb )); then
    warn "Not enough free space for all selected models - pick another --magenta-home or fewer --models."
fi

# ---------------------------------------------------------------- engine venv
mkdir -p "$(dirname "$VENV")" "$ENGINE_HOME"
if command -v uv >/dev/null; then
    say "Creating engine venv with uv (Python 3.12) → $VENV"
    [[ -x "$VENV/bin/python" ]] || uv venv --python 3.12 "$VENV"
    PIP=(uv pip install --python "$VENV/bin/python")
else
    PY=""
    for cand in python3.12 python3.13; do command -v "$cand" >/dev/null && { PY="$cand"; break; }; done
    [[ -n "$PY" ]] || die "Need uv (https://docs.astral.sh/uv/) or python3.12/3.13 to build the engine venv."
    say "Creating engine venv with $PY → $VENV"
    [[ -x "$VENV/bin/python" ]] || "$PY" -m venv "$VENV"
    "$VENV/bin/python" -m pip install -q --upgrade pip
    PIP=("$VENV/bin/python" -m pip install)
fi

say "Installing magenta-rt 3.0.x, $JAX_SPEC and mrt-linux (a few GB of wheels on first run)"
"${PIP[@]}" "magenta-rt[jax]>=3.0,<3.1" "$JAX_SPEC" "$SRC_DIR"

say "Checking JAX devices"
DEVICES="$("$VENV/bin/python" -c 'import jax; print(", ".join(str(d) for d in jax.devices()))' 2>/dev/null || true)"
echo "    $DEVICES"
if [[ "$JAX" != "cpu" && "$DEVICES" != *Cuda* && "$DEVICES" != *cuda* ]]; then
    warn "JAX does not see a CUDA GPU. Check the NVIDIA driver (nvidia-smi), or try --jax cuda12."
    warn "It will still run on the CPU, but very slowly."
fi

cat > "$ENGINE_HOME/engine.json" <<EOF
{
  "python": "$VENV/bin/python",
  "venv": "$VENV",
  "magenta_home": "$MAGENTA_HOME_DIR"
}
EOF

# ---------------------------------------------------------------- models
MRT="$VENV/bin/mrt"
export MAGENTA_HOME="$MAGENTA_HOME_DIR"
if [[ -n "$MODELS" ]]; then
    say "Downloading shared resources (MusicCoCa + SpectroStream, ~1.4 GB)"
    "$MRT" models init --download-path "$ASSETS"
fi
for m in ${MODELS//,/ }; do
    case "$m" in
        small) say "Downloading mrt2_small (1.1 GB)";  "$MRT" checkpoints download mrt2_small --download-path "$ASSETS" ;;
        base)  say "Downloading mrt2_base (9.8 GB)";   "$MRT" checkpoints download mrt2_base --download-path "$ASSETS" ;;
        mrt3)  say "Downloading mrt3_base (9.5 GB)";   "$MRT" models init --a2a --download-path "$ASSETS"
               "$MRT" checkpoints download mrt3_base --a2a --download-path "$ASSETS" ;;
    esac
done

# ---------------------------------------------------------------- commands + app
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/mrt-linux" <<EOF
#!/usr/bin/env bash
export MAGENTA_HOME="\${MAGENTA_HOME:-$MAGENTA_HOME_DIR}"
exec "$VENV/bin/mrt-linux" "\$@"
EOF
chmod 755 "$HOME/.local/bin/mrt-linux"
say "Command: mrt-linux  (try: mrt-linux generate --model mrt2_small --prompt 'disco funk' -o out.wav)"

if [[ $APP -eq 1 ]]; then
    # The window prefers the distro's PySide6; without one (Ubuntu/Debian ship it split
    # up or not at all) it gets the pip wheel inside the engine venv.
    if /usr/bin/python3 -c 'import PySide6.QtQuick, PySide6.QtQuickControls2, PySide6.QtMultimedia' 2>/dev/null; then
        say "Window: system Python's PySide6"
    else
        say "System Python has no complete PySide6 - installing PySide6 into the engine venv"
        "${PIP[@]}" "PySide6>=6.6"
        export MAGENTASTUDIO_PYTHON="$VENV/bin/python"
    fi
    "$SRC_DIR/install.sh"
fi

say "Done. Start MagentaStudio from your app menu, or run: magentastudio"
