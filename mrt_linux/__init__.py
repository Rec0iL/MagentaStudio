"""mrt_linux: run Magenta RealTime's MRT2 and MRT3 models offline on Linux (JAX).

Unofficial add-on for the `magenta-rt` package (3.0.x); not affiliated with Google.

    from mrt_linux import load_system, generate_mrt2, MagentaRTA2AJax, load_audio
"""
from .system import generate_mrt2, load_system, seeded_initial_state
from .a2a import MagentaRTA2AJax, SpectroStreamJax, load_audio

__version__ = "0.1.0"
__all__ = ["load_system", "generate_mrt2", "seeded_initial_state",
           "MagentaRTA2AJax", "SpectroStreamJax", "load_audio"]
