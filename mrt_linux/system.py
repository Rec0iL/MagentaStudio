"""Loading and sampling helpers on top of magenta_rt's JAX MagentaRTSystem.

- load_system(): builds a MagentaRTSystem whose Depthformer weight matrices are
  stored in bfloat16 (the model computes in bfloat16 anyway), roughly halving
  GPU memory: mrt2_base / mrt3_base need ~5 GB instead of ~10 GB.
- seeded_initial_state(): the upstream system always samples with the same
  PRNG key, so identical settings give identical audio. This gives a fresh
  stream state from any seed.
- generate_mrt2(): text-to-music with a seed, progress and cancel support.

These use a few private members of magenta_rt.jax.system.MagentaRTSystem
(`_sampler`, `_params`, `_build_conditioning`, `_jit_streaming_step`), so
they are pinned to magenta-rt 3.0.x.
"""
from __future__ import annotations

import contextlib
from collections.abc import Callable

import jax
import jax.numpy as jnp
import numpy as np
import safetensors
from flax import traverse_util as flaxtu

from magenta_rt import audio
from magenta_rt.config import MUSICCOCA
from magenta_rt.jax import system as _system_mod
from magenta_rt.jax.system import MagentaRTSystem

FRAME_RATE = 25
SAMPLE_RATE = 48_000


def _load_weights_cast(path, weights_dtype) -> dict:
  """Loads a checkpoint on the CPU, casting Depthformer matrices, then moves it to the device."""
  flat = {}
  with safetensors.safe_open(str(path), framework='numpy') as f:
    for k in f.keys():
      v = f.get_tensor(k)
      if ('/depthformer/' in k and v.ndim >= 2
          and np.issubdtype(v.dtype, np.floating)):
        v = v.astype(weights_dtype)
      flat[k] = jnp.asarray(v)
  return flaxtu.unflatten_dict({tuple(k.split('/')): v for k, v in flat.items()})


@contextlib.contextmanager
def _weights_dtype(weights_dtype):
  """Temporarily routes MagentaRTSystem's checkpoint loader through the cast."""
  if weights_dtype is None:
    yield
    return
  original = _system_mod._load_jax_weights
  _system_mod._load_jax_weights = lambda path, *a, **k: _load_weights_cast(path, weights_dtype)
  try:
    yield
  finally:
    _system_mod._load_jax_weights = original


def load_system(size: str = 'mrt2_base', *, checkpoint: str | None = None,
                temperature: float = 1.3, top_k: int = 40,
                cfg_scales: dict[str, float] | None = None,
                weights_dtype=jnp.bfloat16) -> MagentaRTSystem:
  """MagentaRTSystem for `size` (mrt2_small, mrt2_base, mrt3_base).

  weights_dtype=None keeps the checkpoint's float32 weights.
  """
  if cfg_scales is None:
    cfg_scales = ({'musiccoca': 1.4, 'audio': 0.6, 'role': 3.6} if size == 'mrt3_base'
                  else {'musiccoca': 3.0, 'notes': 1.0, 'drums': 1.0})
  with _weights_dtype(weights_dtype):
    return MagentaRTSystem(size=size, checkpoint=checkpoint, temperature=temperature,
                           top_k=top_k, cfg_scales=cfg_scales)


def seeded_initial_state(system: MagentaRTSystem, seed: int):
  """Fresh streaming state whose sampling RNG comes from `seed` (MRT2 and MRT3)."""
  fn = getattr(system, '_seeded_init_fn', None)
  if fn is None:
    sampler = system._sampler
    spec = jax.ShapeDtypeStruct([system._num_channels], jnp.int32)

    @jax.jit
    def fn(params, key):
      return sampler.apply(
          params, 1, spec, constants={}, training=False,
          rngs={'params': jax.random.PRNGKey(42), 'random': key},
          method=sampler.get_initial_state,
      )
    system._seeded_init_fn = fn
  return fn(system._params, jax.random.PRNGKey(int(seed)))


def generate_mrt2(
    system: MagentaRTSystem,
    prompt: str | audio.Waveform,
    seconds: float,
    *,
    seed: int = 0,
    temperature: float | None = None,
    top_k: int | None = None,
    cfg_style: float | None = None,
    progress: Callable[[int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> audio.Waveform:
  """Text (or audio) prompt -> `seconds` of music from an MRT2 system.

  Returns the audio generated so far if should_stop() turns True.
  """
  emb = system.embed_style(prompt, use_mapper=True)
  tokens = [int(t) for t in system._style_model.tokenize(emb)]
  cfg = next(c for c in system._model.input_configs if c.key == MUSICCOCA.key)
  tokens = (tokens + [-1] * cfg.rvq_truncation_level)[:cfg.rvq_truncation_level]
  scales = None if cfg_style is None else {'musiccoca': cfg_style}
  block, constants = system._build_conditioning(
      {MUSICCOCA.key: tokens}, scales, temperature, top_k)
  state = seeded_initial_state(system, seed)
  total = max(1, int(round(seconds * FRAME_RATE)))
  frames = []
  for i in range(total):
    if should_stop is not None and should_stop():
      break
    out, state, _ = system._jit_streaming_step(system._params, block, constants, state)
    frames.append(out.values)
    if progress is not None and (i % 5 == 4 or i == total - 1):
      jax.block_until_ready(out.values)  # progress tracks compute, not dispatch
      progress(i + 1, total)
  if not frames:
    return audio.Waveform(np.zeros((0, 2), np.float32), sample_rate=SAMPLE_RATE)
  samples = np.concatenate([np.asarray(f[0]) for f in frames], axis=0)
  return audio.Waveform(samples.astype(np.float32) / 32768.0, sample_rate=SAMPLE_RATE)
