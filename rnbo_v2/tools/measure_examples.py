"""
measure_examples.py — does each gesture change the sound, and how?

    uv run --with numpy --with scipy --with soundfile python rnbo_v2/tools/measure_examples.py

For each render in renders/examples, level, brightness (spectral centroid),
low-end share (< 80 Hz) and top share (> 2 kHz) in windows of the "tour"
scenario, against the "nobody" window. A gesture that does nothing audible
shows up as a row close to "personne".
"""

import glob
import os

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = [  # (label, start s, end s) in the tour scenario
    ("main arrive+plane p1", 2.0, 5.0),
    ("balaie p1", 8.0, 13.0),
    ("reste p2", 16.0, 20.0),
    ("part (traîne)", 20.5, 22.0),
    ("deux mains", 24.0, 28.0),
    ("personne (fin)", 41.0, 50.0),
    ("avant (personne)", 0.0, 0.6),
]


def stats(x, sr):
    mono = x.mean(1)
    rms = 20 * np.log10(np.sqrt(np.mean(mono ** 2)) + 1e-12) if np.any(mono) else -np.inf
    spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono)))) ** 2
    f = np.fft.rfftfreq(len(mono), 1 / sr)
    tot = spec.sum() + 1e-20
    cent = (f * spec).sum() / tot
    return rms, cent, 100 * spec[f < 80].sum() / tot, 100 * spec[f > 2000].sum() / tot


for path in sorted(glob.glob(os.path.join(HERE, "..", "renders", "examples", "*.wav"))):
    x, sr = sf.read(path, always_2d=True)
    print(f"\n{os.path.basename(path)}")
    print(f"  {'moment':22s} {'niveau dB':>9s} {'brillance Hz':>12s} {'<80Hz %':>8s} {'>2kHz %':>8s}")
    for lab, a, b in WINDOWS:
        r, c, lo, hi = stats(x[int(a * sr):int(b * sr)], sr)
        print(f"  {lab:22s} {r:9.1f} {c:12.0f} {lo:8.1f} {hi:8.1f}")
