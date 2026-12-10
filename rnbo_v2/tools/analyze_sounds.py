"""
analyze_sounds.py — describe a folder of nappes so we can pick what combines.

    uv run --with numpy --with scipy --with soundfile --with matplotlib \
        python rnbo_v2/tools/analyze_sounds.py <folder> <out_dir>

Per file: register (band energies), brightness (spectral centroid), strongest
spectral peaks (to spot clashing pitches), how much it moves over time, and how
well its end joins its start (a loop seam). Writes analysis.csv, analysis.md
and spectrograms.png (one small spectrogram per file, log frequency).
"""

from __future__ import annotations

import csv
import os
import sys

import numpy as np
import soundfile as sf
from scipy import signal

BANDS = [("sub", 20, 80), ("low", 80, 250), ("lowmid", 250, 1000),
         ("mid", 1000, 4000), ("high", 4000, 16000)]
NOTE = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(f: float) -> str:
    if f <= 0:
        return "-"
    m = 69 + 12 * np.log2(f / 440.0)
    n = int(round(m))
    return f"{NOTE[n % 12]}{n // 12 - 1}{int(round((m - n) * 100)):+d}c"


def load(path: str, sr_out: int = 48000) -> np.ndarray:
    x, sr = sf.read(path, always_2d=True)
    x = x.mean(axis=1)
    if sr != sr_out:
        x = signal.resample_poly(x, sr_out, sr)
    return x.astype(np.float64)


def describe(path: str, sr: int = 48000) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray]:
    x = load(path, sr)
    n = len(x)
    rms = np.sqrt(np.mean(x ** 2)) + 1e-12
    f, t, S = signal.spectrogram(x, sr, nperseg=4096, noverlap=2048, mode="magnitude")
    P = S ** 2
    tot = P.sum() + 1e-20
    row = {
        "file": os.path.basename(path),
        "dur_s": round(n / sr, 1),
        "peak_db": round(20 * np.log10(np.max(np.abs(x)) + 1e-12), 1),
        "rms_db": round(20 * np.log10(rms), 1),
    }
    for name, lo, hi in BANDS:
        m = (f >= lo) & (f < hi)
        row[name + "_%"] = round(100 * P[m].sum() / tot, 1)
    cent = (f[:, None] * P).sum(0) / (P.sum(0) + 1e-20)
    row["centroid_hz"] = int(np.median(cent))
    # Strongest stable peaks of the mean spectrum (3, spaced by > a semitone).
    mean = P.mean(1)
    peaks, _ = signal.find_peaks(10 * np.log10(mean + 1e-20), distance=3, prominence=6)
    peaks = sorted(peaks, key=lambda i: -mean[i])
    chosen = []
    for i in peaks:
        if f[i] < 30:
            continue
        if all(abs(12 * np.log2(f[i] / f[j])) > 1 for j in chosen):
            chosen.append(i)
        if len(chosen) == 3:
            break
    row["peaks"] = " ".join(f"{int(f[i])}Hz({note_name(f[i])})" for i in chosen)
    # Movement: spread of the frame loudness and of the centroid over time.
    fr = 10 * np.log10(P.sum(0) + 1e-20)
    row["loud_move_db"] = round(float(np.percentile(fr, 90) - np.percentile(fr, 10)), 1)
    row["bright_move_%"] = round(float(100 * np.std(cent) / (np.mean(cent) + 1e-9)), 1)
    # Loop seam: last 0.5 s vs first 0.5 s (level and spectrum).
    k = int(0.5 * sr)
    a, b = x[-k:], x[:k]
    la = 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-12)
    lb = 20 * np.log10(np.sqrt(np.mean(b ** 2)) + 1e-12)
    fa = np.abs(np.fft.rfft(a * np.hanning(k)))
    fb = np.abs(np.fft.rfft(b * np.hanning(k)))
    sd = np.sqrt(np.mean((20 * np.log10(fa + 1e-9) - 20 * np.log10(fb + 1e-9)) ** 2))
    row["seam_level_db"] = round(la - lb, 1)
    row["seam_spec_db"] = round(float(sd), 1)
    return row, f, t, S


def main(folder: str, out_dir: str):
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for root, _, names in os.walk(folder):
        for nm in names:
            if nm.lower().endswith((".wav", ".aif", ".aiff")):
                files.append(os.path.join(root, nm))
    files.sort(key=lambda p: os.path.basename(p).lower())
    rows, specs = [], []
    for p in files:
        row, f, t, S = describe(p)
        rows.append(row)
        specs.append((row["file"], f, t, S))
        print(f"{row['file'][:44]:44s} {row['dur_s']:6.1f}s cent {row['centroid_hz']:5d}Hz "
              f"sub {row['sub_%']:4.1f} low {row['low_%']:4.1f} lmid {row['lowmid_%']:4.1f} "
              f"mid {row['mid_%']:4.1f} hi {row['high_%']:4.1f} | move {row['loud_move_db']:4.1f}dB "
              f"seam {row['seam_level_db']:+5.1f}dB/{row['seam_spec_db']:4.1f} | {row['peaks']}")
    with open(os.path.join(out_dir, "analysis.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cols = 5
    rows_n = (len(specs) + cols - 1) // cols
    fig, axes = plt.subplots(rows_n, cols, figsize=(cols * 4, rows_n * 2.6), squeeze=False)
    for ax, (name, f, t, S) in zip(axes.flat, specs):
        db = 20 * np.log10(S + 1e-9)
        m = f > 20
        ax.pcolormesh(t, f[m], db[m], shading="auto", vmin=db.max() - 80, vmax=db.max(), cmap="magma")
        ax.set_yscale("log")
        ax.set_ylim(30, 16000)
        ax.set_title(name[:38], fontsize=7)
        ax.tick_params(labelsize=6)
    for ax in list(axes.flat)[len(specs):]:
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(os.path.join(out_dir, "spectrograms.png"), dpi=90)
    print("wrote", out_dir)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
