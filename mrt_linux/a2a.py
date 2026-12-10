"""Audio-to-audio (MRT3) generation with the JAX backend.

The official A2A path (`MagentaRTA2AMlxfn`) needs MLX, which only runs on
Apple Silicon. This module does the same job on any JAX device (e.g. an NVIDIA
GPU), offline:

1. The input track is encoded to SpectroStream tokens with the JAX
   SpectroStream encoder (weights from resources/spectrostream/).
2. The mrt3_base Depthformer runs one 40 ms step per input frame, conditioned
   on that frame's input tokens, the MusicCoCa style tokens and the role.
   CFG scales are passed as the model's discretized CFG tokens.

Example::

    from mrt_linux import MagentaRTA2AJax, load_audio
    mrt = MagentaRTA2AJax()
    out = mrt.generate(load_audio('song.wav'), prompt='flute', role='bass')
    out.write('out.wav')
"""

from __future__ import annotations

import dataclasses
import logging
import time
from collections.abc import Callable
from pathlib import Path

import jax
import jax.numpy as jnp
import librosa
import numpy as np
import scipy.fft
import soundfile as sf
from flax import traverse_util as flaxtu
from safetensors import flax as safetensors_flax
import sequence_layers.jax as sl

from magenta_rt import audio, paths
from magenta_rt.config import INPUT_SPECTROSTREAM, MUSICCOCA, ROLE, ROLE_NAMES
from magenta_rt.jax import spectrostream

from .system import load_system, seeded_initial_state

logger = logging.getLogger(__name__)

SAMPLE_RATE = 48_000
FRAME_SAMPLES = 1920  # 40 ms at 48 kHz, one model step.

# Defaults from the official MLX A2A example (docs/audio_to_audio.md).
DEFAULT_CFG = {'musiccoca': 1.4, 'audio': 0.6, 'role': 3.6}
DEFAULT_TEMPERATURE = 1.0
DEFAULT_TOP_K = 30


def load_audio(path: str | Path) -> np.ndarray:
  """Loads an audio file as float32 (num_samples, 2) at 48 kHz, whole frames.

  Mirrors magenta_rt.mlx.spectrostream.encode.load_audio without needing MLX.
  Any format libsndfile reads works (wav, flac, ogg, mp3).
  """
  samples, sr = sf.read(str(path), dtype='float32', always_2d=True)
  if samples.shape[1] == 1:
    samples = np.concatenate([samples, samples], axis=1)
  elif samples.shape[1] > 2:
    samples = samples[:, :2]
  if sr != SAMPLE_RATE:
    n = samples.shape[0]
    padded = np.pad(samples, [(0, scipy.fft.next_fast_len(n, real=True) - n), (0, 0)])
    ys = librosa.resample(padded.T, orig_sr=sr, target_sr=SAMPLE_RATE, res_type='scipy')
    ys = librosa.util.fix_length(ys, size=int(np.ceil(n * SAMPLE_RATE / sr)))
    samples = ys.T
  num_frames = samples.shape[0] // FRAME_SAMPLES
  return np.ascontiguousarray(samples[:num_frames * FRAME_SAMPLES], dtype=np.float32)


@dataclasses.dataclass(frozen=True)
class _StereoSpectroStreamConfig(spectrostream.SpectroStream.Config):
  """SpectroStream config whose STFT front end accepts [b, t, 2] stereo input.

  The upstream STFT post-processing Lambda declares a mono (481,) input spec,
  although its function already handles a trailing channel axis.
  """

  @property
  def stft(self):
    cfg = super().stft
    first, post, *rest = cfg.layers
    num_audio_channels = self.num_channels // 2
    post = dataclasses.replace(
        post,
        expected_input_spec=sl.ShapeDType(
            (self.stft_fft_length // 2 + 1, num_audio_channels), jnp.complex64),
    )
    return dataclasses.replace(cfg, layers=[first, post, *rest])


class SpectroStreamJax:
  """JAX SpectroStream codec (encoder + quantizer + decoder) from resources/."""

  def __init__(self, num_codes: int = INPUT_SPECTROSTREAM.rvq_truncation_level):
    self.num_codes = num_codes
    base = spectrostream.stft_spectrostream_40ms_generic_48khz_stereo_config(
        encoded_truncation_level=num_codes, use_unique_codes=False,
    )
    self._model = _StereoSpectroStreamConfig(
        **{f.name: getattr(base, f.name) for f in dataclasses.fields(base)}
    ).make()
    params = {}
    for name in ('encoder', 'decoder', 'quantizer'):
      path = paths.spectrostream_dir() / f'{name}.safetensors'
      for key, value in safetensors_flax.load_file(str(path)).items():
        parts = key.split('/')
        # quantizer.safetensors is keyed params/soundstream/quantizer/...
        if parts[1] == 'soundstream':
          parts = [parts[0]] + parts[2:]
        params[tuple(parts)] = value
    self._params = flaxtu.unflatten_dict(params)
    self._encode = jax.jit(self._encode_impl)
    self._decode = jax.jit(self._decode_impl)

  def _encode_impl(self, params, waveform):
    seq = sl.Sequence.from_values(waveform)
    codes = self._model.apply(
        params, seq, training=False, method=self._model.waveform_to_codes)
    return codes.values

  def _decode_impl(self, params, codes):
    seq = sl.Sequence.from_values(codes)
    wav = self._model.apply(
        params, seq, training=False, method=self._model.codes_to_waveform)
    return wav.values

  def encode(self, samples: np.ndarray) -> np.ndarray:
    """(num_samples, 2) float32 at 48 kHz -> (num_frames, num_codes) int tokens."""
    codes = self._encode(self._params, jnp.asarray(samples[None]))
    codes = np.asarray(codes)[0, :, :self.num_codes].astype(np.int64)
    return codes[:samples.shape[0] // FRAME_SAMPLES]

  def decode(self, codes: np.ndarray) -> np.ndarray:
    """(num_frames, num_codes) tokens -> (num_samples, 2) float32."""
    wav = self._decode(self._params, jnp.asarray(codes[None], dtype=jnp.int32))
    return np.asarray(wav, dtype=np.float32)[0]


class MagentaRTA2AJax:
  """MRT3 audio-to-audio accompaniment with the JAX backend."""

  def __init__(
      self,
      checkpoint: str | None = None,
      temperature: float = DEFAULT_TEMPERATURE,
      top_k: int = DEFAULT_TOP_K,
      cfg_scales: dict[str, float] | None = None,
      weights_dtype=jnp.bfloat16,
  ):
    """Loads mrt3_base and the SpectroStream codec.

    Args:
      checkpoint: Checkpoint filename in checkpoints/ (default mrt3_base).
      temperature: Sampling temperature.
      top_k: Top-k sampling threshold.
      cfg_scales: Guidance scales (musiccoca, audio, role).
      weights_dtype: Storage dtype for Depthformer weight matrices. bfloat16
        (default) needs ~5 GB of GPU memory instead of ~10 GB; pass None for
        float32.
    """
    self.cfg_scales = dict(DEFAULT_CFG, **(cfg_scales or {}))
    self.system = load_system(
        'mrt3_base', checkpoint=checkpoint, temperature=temperature,
        top_k=top_k, cfg_scales=self.cfg_scales, weights_dtype=weights_dtype,
    )
    self.codec = SpectroStreamJax()

  def style_tokens(self, prompt: str | audio.Waveform | None,
                   style_rvq_levels: int | None = 6) -> list[int]:
    """Text or audio prompt -> MusicCoCa tokens, levels past style_rvq_levels masked."""
    num_rvq = MUSICCOCA.rvq_truncation_level
    if prompt is None or (isinstance(prompt, str) and not prompt.strip()):
      return [-1] * num_rvq
    emb = self.system.embed_style(prompt, use_mapper=True)
    tokens = [int(t) for t in self.system.tokenize_style(emb)]
    tokens = (tokens + [-1] * num_rvq)[:num_rvq]
    if style_rvq_levels is not None:
      tokens[style_rvq_levels:] = [-1] * (num_rvq - style_rvq_levels)
    return tokens

  def generate(
      self,
      input_samples: np.ndarray,
      prompt: str | audio.Waveform | None = 'flute',
      role: str | None = None,
      cfg_scales: dict[str, float] | None = None,
      temperature: float | None = None,
      top_k: int | None = None,
      style_rvq_levels: int | None = 6,
      seed: int | None = None,
      progress: Callable[[int, int], None] | None = None,
      should_stop: Callable[[], bool] | None = None,
  ) -> audio.Waveform:
    """Generates an accompaniment for (num_samples, 2) float32 48 kHz input.

    Args:
      input_samples: Input track, e.g. from `load_audio`.
      prompt: Text (or audio Waveform) style prompt; None/empty masks style.
      role: One of config.ROLE_NAMES; None masks it (model picks).
      cfg_scales: Overrides for musiccoca / audio / role guidance.
      temperature: Overrides the sampling temperature.
      top_k: Overrides top-k.
      style_rvq_levels: Style RVQ levels kept (rest masked), as in the MLX path.
      seed: Sampling seed; None uses the system's fixed default key.
      progress: Called as progress(done_frames, total_frames).
      should_stop: Polled each frame; returning True stops early.

    Returns:
      The accompaniment (one 1920-sample frame per input frame), 48 kHz stereo.
    """
    if role is not None and role not in ROLE_NAMES:
      raise ValueError(f'role must be one of {ROLE_NAMES}, got {role!r}')

    t0 = time.time()
    in_tokens = self.codec.encode(input_samples)
    logger.info('Encoded %d input frames in %.1fs', len(in_tokens), time.time() - t0)

    conditioning = {
        MUSICCOCA.key: self.style_tokens(prompt, style_rvq_levels),
        ROLE.key: [-1] if role is None else [ROLE_NAMES.index(role)],
    }
    sys_ = self.system
    if seed is None:
      state = sys_._jit_init_state(sys_._params, {})
    else:
      state = seeded_initial_state(sys_, seed)
    total = len(in_tokens)
    frames = []
    t0 = time.time()
    for i, tokens in enumerate(in_tokens):
      if should_stop is not None and should_stop():
        break
      conditioning[INPUT_SPECTROSTREAM.key] = [int(t) for t in tokens]
      block, constants = sys_._build_conditioning(
          conditioning, cfg_scales, temperature, top_k)
      out, state, _ = sys_._jit_streaming_step(sys_._params, block, constants, state)
      frames.append(out)
      if progress is not None and (i % 5 == 4 or i == total - 1):
        # Wait for the device so progress tracks compute, not async dispatch.
        jax.block_until_ready(out.values)
        progress(i + 1, total)
    if frames:
      samples = np.concatenate([np.asarray(f.values[0]) for f in frames], axis=0)
    else:
      samples = np.zeros((0, 2), dtype=np.int16)
    elapsed = time.time() - t0
    if frames:
      logger.info('Generated %d frames in %.1fs (%.1f steps/s)',
                  len(frames), elapsed, len(frames) / max(elapsed, 1e-9))
    return audio.Waveform(samples.astype(np.float32) / 32768.0, sample_rate=SAMPLE_RATE)
