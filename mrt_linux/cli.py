"""mrt-linux: command-line generation with Magenta RealTime on Linux (JAX).

    mrt-linux generate --model mrt2_base --prompt "jazz trio" --seconds 20 -o jazz.wav
    mrt-linux accompany song.wav -o bass.wav --role bass --prompt "funky bass" --mix mix.wav
"""
from __future__ import annotations

import argparse
import logging
import os
import random
import sys
import time

ROLE_NAMES = ('bass', 'drums', 'other', 'bass+drums', 'bass+other',
              'drums+other', 'bass+drums+other')


def _bar(i: int, n: int) -> None:
  print(f'\r  {i}/{n} frames', end='', file=sys.stderr, flush=True)


def _dtype(args):
  import jax.numpy as jnp
  return None if args.float32 else jnp.bfloat16


def cmd_generate(args) -> int:
  import soundfile as sf
  from .system import generate_mrt2, load_system

  system = load_system(args.model, weights_dtype=_dtype(args))
  seed = args.seed if args.seed is not None else random.randrange(2**31 - 1)
  print(f'Generating {args.seconds:g}s of "{args.prompt}" with {args.model}, seed {seed}',
        file=sys.stderr)
  t0 = time.time()
  out = generate_mrt2(system, args.prompt, args.seconds, seed=seed,
                      temperature=args.temperature, top_k=args.top_k,
                      cfg_style=args.cfg_style, progress=_bar)
  dt = time.time() - t0
  sf.write(args.output, out.samples, out.sample_rate, subtype='PCM_16')
  print(f'\nWrote {out.seconds:.1f}s to {args.output} in {dt:.1f}s '
        f'({out.seconds / dt:.2f}x real-time)', file=sys.stderr)
  return 0


def cmd_accompany(args) -> int:
  import numpy as np
  import soundfile as sf
  from .a2a import (DEFAULT_CFG, DEFAULT_TEMPERATURE, DEFAULT_TOP_K, SAMPLE_RATE,
                    MagentaRTA2AJax, load_audio)

  track = load_audio(args.input)
  if args.seconds:
    track = track[:int(args.seconds * 25) * 1920]
  mrt = MagentaRTA2AJax(weights_dtype=_dtype(args))
  seed = args.seed if args.seed is not None else random.randrange(2**31 - 1)
  print(f'Accompanying {args.input} ({len(track) / SAMPLE_RATE:.1f}s), '
        f'role {args.role or "auto"}, seed {seed}', file=sys.stderr)
  t0 = time.time()
  out = mrt.generate(
      track, prompt=args.prompt or None, role=args.role, seed=seed,
      temperature=args.temperature if args.temperature is not None else DEFAULT_TEMPERATURE,
      top_k=args.top_k if args.top_k is not None else DEFAULT_TOP_K,
      cfg_scales={'musiccoca': args.cfg_style if args.cfg_style is not None else DEFAULT_CFG['musiccoca'],
                  'audio': args.cfg_audio, 'role': args.cfg_role},
      progress=_bar,
  )
  dt = time.time() - t0
  sf.write(args.output, out.samples, SAMPLE_RATE, subtype='PCM_16')
  print(f'\nWrote {out.seconds:.1f}s to {args.output} in {dt:.1f}s', file=sys.stderr)
  if args.mix:
    acc = out.samples[:len(track)]
    mix = 0.5 * track[:len(acc)] + 0.5 * acc
    mix /= max(1.0, float(np.abs(mix).max()))
    sf.write(args.mix, mix, SAMPLE_RATE, subtype='PCM_16')
    print(f'Wrote mix to {args.mix}', file=sys.stderr)
  return 0


def main(argv=None) -> int:
  ap = argparse.ArgumentParser(prog='mrt-linux', description=__doc__.split('\n\n')[0])
  sub = ap.add_subparsers(dest='cmd', required=True)

  def common(p):
    p.add_argument('--seed', type=int, default=None, help='default: random (printed)')
    p.add_argument('--temperature', type=float, default=None)
    p.add_argument('--top-k', type=int, default=None)
    p.add_argument('--cfg-style', type=float, default=None, help='prompt guidance')
    p.add_argument('--float32', action='store_true',
                   help='keep float32 weights (2x GPU memory, same compute precision)')

  g = sub.add_parser('generate', help='MRT2: text prompt -> music')
  g.add_argument('--model', choices=['mrt2_small', 'mrt2_base'], default='mrt2_base')
  g.add_argument('--prompt', required=True)
  g.add_argument('--seconds', type=float, default=10.0)
  g.add_argument('-o', '--output', required=True)
  common(g)
  g.set_defaults(fn=cmd_generate)

  a = sub.add_parser('accompany', help='MRT3: input track -> accompaniment')
  a.add_argument('input')
  a.add_argument('-o', '--output', required=True)
  a.add_argument('--prompt', default='', help='style of the part (optional)')
  a.add_argument('--role', choices=ROLE_NAMES, default=None, help='default: model decides')
  a.add_argument('--seconds', type=float, default=None, help='only the first N s of the input')
  a.add_argument('--cfg-audio', type=float, default=0.6, help='input-track guidance')
  a.add_argument('--cfg-role', type=float, default=3.6, help='role guidance')
  a.add_argument('--mix', default=None, help='also write input + accompaniment here')
  common(a)
  a.set_defaults(fn=cmd_accompany)

  args = ap.parse_args(argv)
  # Take GPU memory as needed instead of 75% up front (jax is imported after this).
  os.environ.setdefault('XLA_PYTHON_CLIENT_PREALLOCATE', 'false')
  logging.getLogger('absl').setLevel(logging.ERROR)  # bf16/f32 spec warnings
  return args.fn(args)


if __name__ == '__main__':
  sys.exit(main())
