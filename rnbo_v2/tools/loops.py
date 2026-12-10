"""
loops.py — make every sound loop without a cut.

Most of the PROP SON PASCO files were not cut as loops: their end does not
meet their start (up to 26 dB level jump, different spectrum). Read in a loop,
the wrap point clicks or jumps. Here the last `xfade` seconds are blended into
the first ones (equal-power crossfade), and the loop is shortened by that much:

    loop[i]           = src[i]                          for xfade <= i < n - xfade
    loop[i < xfade]   = src[i] * fade_in + src[n - xfade + i] * fade_out

so loop[-1] = src[n - xfade - 1] is followed by loop[0] ~ src[n - xfade]: the
recording simply goes on, and drifts back to its start over `xfade` seconds.

    uv run --with numpy --with scipy --with soundfile \
        python rnbo_v2/tools/loops.py [composition ...]     # report + write loops

writes rnbo_v2/sounds/loops/<composition>/<file>.wav (48 kHz mono, the files
to load in the RNBO patch) and prints each seam before / after.
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np
import soundfile as sf
from scipy import signal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SR = 48000


def load_settings(path: str | None = None) -> dict:
    with open(path or os.path.join(ROOT, "settings.json")) as f:
        return json.load(f)


def layer_path(settings: dict, comp: dict, file: str) -> str:
    if comp.get("dir"):
        return os.path.join(ROOT, comp["dir"], file)
    dirs = settings["sounds_dir"]
    dirs = [dirs] if isinstance(dirs, str) else dirs
    for d in dirs:  # the first folder that exists on this machine
        d = os.path.expanduser(d)
        d = d if os.path.isabs(d) else os.path.join(ROOT, d)
        if os.path.isdir(d):
            return os.path.join(d, file)
    raise FileNotFoundError(f"none of sounds_dir {dirs} exists here")


def load_mono(path: str, sr: int = SR) -> np.ndarray:
    x, r = sf.read(path, always_2d=True)
    x = x.mean(axis=1)
    if r != sr:
        x = signal.resample_poly(x, sr, r)
    return x.astype(np.float64)


def seamless(x: np.ndarray, xfade_s: float = 3.0, sr: int = SR) -> np.ndarray:
    n = len(x)
    k = int(min(xfade_s * sr, n // 4))
    if k < 2:
        return x.copy()
    t = (np.arange(k) + 0.5) / k
    fade_in = np.sin(0.5 * np.pi * t)   # equal power: the two parts are unrelated noise-like nappes
    fade_out = np.cos(0.5 * np.pi * t)
    loop = x[: n - k].copy()
    loop[:k] = x[:k] * fade_in + x[n - k:] * fade_out
    return loop


def seam_report(loop: np.ndarray, sr: int = SR) -> tuple[float, float, float]:
    """Across the wrap point: level jump (dB), spectral distance (dB), sample step / rms."""
    k = int(0.25 * sr)
    a, b = loop[-k:], loop[:k]
    lvl = 20 * np.log10((np.sqrt(np.mean(a ** 2)) + 1e-12) / (np.sqrt(np.mean(b ** 2)) + 1e-12))
    fa = 20 * np.log10(np.abs(np.fft.rfft(a * np.hanning(k))) + 1e-9)
    fb = 20 * np.log10(np.abs(np.fft.rfft(b * np.hanning(k))) + 1e-9)
    sd = float(np.sqrt(np.mean((fa - fb) ** 2)))
    rms = np.sqrt(np.mean(loop ** 2)) + 1e-12
    # Typical step between neighbouring samples vs the step at the wrap.
    step = abs(loop[0] - loop[-1]) / (np.median(np.abs(np.diff(loop))) + 1e-12)
    return float(lvl), sd, float(step)


def main(names: list[str]):
    s = load_settings()
    comps = s["compositions"]
    for name in names or list(comps):
        comp = comps[name]
        out_dir = os.path.join(ROOT, "sounds", "loops", name)
        os.makedirs(out_dir, exist_ok=True)
        print(name)
        for layer in comp["layers"]:
            x = load_mono(layer_path(s, comp, layer["file"]))
            loop = seamless(x, s.get("loop_xfade_s", 3.0))
            b, a = seam_report(x), seam_report(loop)
            print(f"  {layer['file'][:46]:46s} saut {b[0]:+6.1f} -> {a[0]:+5.1f} dB | spectre {b[1]:5.1f} -> {a[1]:5.1f} dB"
                  f" | marche {b[2]:6.1f} -> {a[2]:4.1f} x")
            # Every loop at -20 dBFS RMS, like the offline renders, so the patch's slot
            # gains (gain_db) mean the same thing there as here. Float: no clipping.
            loop = loop * (10 ** (-20 / 20) / (np.sqrt(np.mean(loop ** 2)) + 1e-12))
            sf.write(os.path.join(out_dir, os.path.basename(layer["file"]).strip()), loop.astype(np.float32), SR,
                     subtype="FLOAT")


if __name__ == "__main__":
    main(sys.argv[1:])
