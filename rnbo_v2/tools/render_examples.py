"""
render_examples.py — offline prototype of pasco v2: loops played by trajectories.

    uv run --with numpy --with scipy --with soundfile --with matplotlib \
        python rnbo_v2/tools/render_examples.py [palette ...]

A fake hand (bridge/sim.py, scenario "tour": approach, sweep, hold, two hands,
then nobody) goes through the real trajectory reader (bridge/trajectory.py).
Its values play 3 or 4 loops through the effects planned for the RNBO patch:

  bed     wakes with the first hand, sleeps after the last tail: silence if nobody
  group   one per patte: granular reading of its loop.
            presence  -> level, low-pass opens
            approach  -> pitch glides up coming, down leaving (tape-like)
            position  -> where the grains read in the loop (a hand sliding scrubs)
            sweep     -> more, shorter, more scattered grains + echo send
            still     -> the reading freezes, long grains, slow drift
            spread    -> stereo width, detune
            tail      -> a faint trace and a reverb bloom after the hand leaves
            the follower patte (not lead) feeds the leader's echoes and reverb
  accent  opens with two hands together and with the tails of leaving hands

Compositions and interactions come from settings.json (chosen at installation);
--interactions base|complet overrides. The two pattes can act on each other:
  distance  the follower plays a fourth (hands a bit apart) or a fifth (far) above
  cross filter  the follower's height opens / closes the leader's filter, resonant
  mirror    same zone on both pattes: both freeze, some grains shimmer an octave up
  handover  a hand going from one patte to the other carries the sound across:
            it travels in stereo, the patte left keeps a longer trace, echoes burst

Writes renders/examples/<palette>.wav (48 kHz stereo, 24 bit) and a .png:
spectrogram of the mix over the trajectory lanes, to see what did what.
"""

from __future__ import annotations

import os
import sys

import numpy as np
import soundfile as sf
from scipy import signal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))
sys.path.insert(0, HERE)

from sim import SCENARIO_LENGTH, frame, scenario_hands  # noqa: E402
from trajectory import STATES, Settings, Trajectory  # noqa: E402

SR = 48000
CTRL = 100  # control rate, Hz
OUT = os.path.join(HERE, "..", "renders", "examples")

import interactions  # noqa: E402
import loops  # noqa: E402

SETTINGS = loops.load_settings()
PALETTES = SETTINGS["compositions"]  # the compositions to choose from at installation


# -- trajectories ---------------------------------------------------------------
def trajectory_curves(scenario: str, dur: float) -> dict[str, np.ndarray]:
    s = Settings()
    tr = Trajectory(s)
    rate = 60.0
    ts, rows = [], []
    for k in range(int(dur * rate) + 1):
        t = k / rate
        raw = frame(scenario_hands(scenario, t), s.groups) if t <= SCENARIO_LENGTH[scenario] else [0] * 12
        rows.append(tr.update(raw, t))
        ts.append(t)
    ts = np.array(ts)
    grid = np.arange(int(dur * CTRL)) / CTRL
    return {k: np.interp(grid, ts, [r[k] for r in rows]) for k in rows[0]} | {"t": grid}


# -- sources --------------------------------------------------------------------
def load_source(comp: dict, name: str, seamless: bool = True) -> np.ndarray:
    x = loops.load_mono(loops.layer_path(SETTINGS, comp, name), SR)
    if seamless:
        x = loops.seamless(x, SETTINGS.get("loop_xfade_s", 3.0), SR)
    rms = np.sqrt(np.mean(x ** 2)) + 1e-12
    return x * (10 ** (-20 / 20) / rms)  # all sources at -20 dBFS RMS


def read_wrapped(src: np.ndarray, idx: np.ndarray) -> np.ndarray:
    n = len(src)
    i0 = np.floor(idx).astype(np.int64)
    fr = idx - i0
    a = src[i0 % n]
    b = src[(i0 + 1) % n]
    return a + fr * (b - a)


# -- one granular layer ---------------------------------------------------------
def granular(src, dur, ctl, pan_c, seed):
    """ctl: dict of control arrays at CTRL rate: scan, offset_s, size_s, overlap,
    scatter_s, semis, detune_c, width."""
    rng = np.random.default_rng(seed)
    n_out = int(dur * SR)
    L = np.zeros(n_out + SR * 3)
    R = np.zeros_like(L)
    # Read pointer: integral of the scan rate (1 = real time, 0 = frozen).
    p = np.cumsum(ctl["scan"]) / CTRL  # seconds into the loop
    t = 0.0
    while t < dur:
        k = min(int(t * CTRL), len(p) - 1)
        size = ctl["size_s"][k]
        ov = ctl["overlap"][k]
        n = max(int(size * SR), 64)
        pos = p[k] + ctl["offset_s"][k] + rng.uniform(-1, 1) * ctl["scatter_s"][k]
        semis = ctl["semis"][k] + rng.uniform(-1, 1) * ctl["detune_c"][k] / 100
        if "octave_p" in ctl and rng.random() < ctl["octave_p"][k]:
            semis += 12.0  # mirror shimmer: some grains an octave up
        rate = 2 ** (semis / 12)
        g = read_wrapped(src, pos * SR + np.arange(n) * rate) * np.hanning(n) * (2.0 / ov)
        pc = pan_c[k] if isinstance(pan_c, np.ndarray) else pan_c
        pan = np.clip(pc + rng.uniform(-1, 1) * ctl["width"][k], 0, 1)
        s0 = int(t * SR)
        L[s0:s0 + n] += g * np.cos(pan * np.pi / 2)
        R[s0:s0 + n] += g * np.sin(pan * np.pi / 2)
        t += (size / ov) * rng.uniform(0.8, 1.2)
    return np.stack([L[:n_out], R[:n_out]])


def lowpass_tv(x, cutoff, q_arr=None, block=480):
    """Time-varying RBJ low-pass, coefficients per 10 ms block, state carried."""
    out = np.zeros_like(x)
    zi = np.zeros((x.shape[0], 2))
    for b in range(0, x.shape[1], block):
        k = min(b * CTRL // SR, len(cutoff) - 1)
        fc = float(np.clip(cutoff[k], 40, SR * 0.45))
        q = float(q_arr[k]) if q_arr is not None else 0.8
        w = 2 * np.pi * fc / SR
        al = np.sin(w) / (2 * q)
        cw = np.cos(w)
        bb = np.array([(1 - cw) / 2, 1 - cw, (1 - cw) / 2]) / (1 + al)
        aa = np.array([1, -2 * cw / (1 + al), (1 - al) / (1 + al)])
        for c in range(x.shape[0]):
            out[c, b:b + block], zi[c] = signal.lfilter(bb, aa, x[c, b:b + block], zi=zi[c])
    return out


def ctrl_to_audio(c, n):
    return np.interp(np.arange(n) / SR, np.arange(len(c)) / CTRL, c)


# -- shared effects -------------------------------------------------------------
def echo(x, fb_ctrl, times=(0.42, 0.56), damp_hz=3500, block=480):
    """Stereo feedback delay; feedback follows fb_ctrl; damped repeats."""
    n = x.shape[1]
    y = np.zeros_like(x)
    wet = np.zeros_like(x)
    b_lp, a_lp = signal.butter(1, damp_hz / (SR / 2))
    zi = [np.zeros(1), np.zeros(1)]
    for c, dt in enumerate(times):
        d = int(dt * SR)
        for s in range(0, n, block):
            e = min(s + block, n)
            fb = fb_ctrl[min(s * CTRL // SR, len(fb_ctrl) - 1)]
            past = y[c, s - d:e - d] if s - d >= 0 else np.zeros(e - s)
            past, zi[c] = signal.lfilter(b_lp, a_lp, past, zi=zi[c])
            wet[c, s:e] = past
            y[c, s:e] = x[c, s:e] + fb * past
    return wet


def reverb_ir(rt60=5.0, seed=7):
    rng = np.random.default_rng(seed)
    n = int(rt60 * 1.2 * SR)
    t = np.arange(n) / SR
    env = np.exp(-6.9 * t / rt60)
    ir = []
    for c in range(2):
        noise = rng.standard_normal(n)
        # Darker as it decays: blend a bright and a dark version.
        dark = signal.lfilter(*signal.butter(2, 1500 / (SR / 2)), noise)
        bright = signal.lfilter(*signal.butter(2, 7000 / (SR / 2)), noise)
        mix = np.exp(-t / (rt60 * 0.25))
        h = (bright * mix + dark * (1 - mix)) * env
        h[: int(0.02 * SR)] = 0  # 20 ms pre-delay
        ir.append(h / np.sqrt(np.sum(h ** 2)))
    return np.stack(ir)


def reverb(x, ir):
    return np.stack([signal.oaconvolve(x[c], ir[c])[: x.shape[1]] for c in range(2)])


# -- mapping: trajectories -> layer controls -------------------------------------
def ema(x, tau_s):
    a = 1 - np.exp(-1 / (tau_s * CTRL))
    return signal.lfilter([a], [1, a - 1], x, zi=[x[0] * (1 - a)])[0]


def interval_steps(distance):
    """Distance between the hands -> a consonant interval for the follower (semitones)."""
    return np.select([distance < 0.2, distance < 0.5], [0.0, 5.0], 7.0)


def group_controls(f, gi, other, pans, amt=None):
    g = lambda k: f[f"g{gi + 1}_{k}"]  # noqa: E731
    o = lambda k: f[f"g{other + 1}_{k}"]  # noqa: E731
    n = len(f["t"])
    pres, appr, pos, sweep = g("presence"), g("approach"), g("position"), g("sweep")
    still, spread, tail, lead = g("still"), g("spread"), g("tail"), g("lead")
    follower_pres = o("presence") * (1 - o("lead"))
    # Drift while frozen: slow wobble that only exists when still.
    drift = still * 0.35 * np.sin(2 * np.pi * 0.07 * f["t"])
    ctl = {
        "scan": 1.0 - 0.97 * still,
        "offset_s": (pos - 0.5) * 6.0,          # hand position picks a moment in the loop
        "size_s": (0.22 + 0.45 * still + 0.12 * spread) * (1 - 0.6 * sweep),
        "overlap": 4 + 6 * sweep,
        "scatter_s": 0.02 + 0.6 * sweep + 0.25 * still,
        "semis": 1.8 * appr + drift,            # coming = up, leaving = down
        "detune_c": 4 + 18 * spread,
        "width": 0.08 + 0.4 * spread,
    }
    tail_keep = 0.3 * tail
    cutoff = 220 * (45 ** np.clip(pres + 0.25 * spread, 0, 1))  # 220 Hz .. ~10 kHz
    q = np.full(n, 0.8)
    pan = np.full(n, pans[gi])
    send_rev = 0.12 + 0.55 * tail + 0.3 * still + 0.35 * follower_pres
    send_echo = 0.45 * sweep + 0.4 * follower_pres
    amt = amt or interactions.BUILTIN_PRESETS["base"]
    # Each block only runs when its amount is > 0: all at 0 gives exactly the base version.
    tog = f["together"]
    follower = ema((1 - lead) * (tog > 0.5), 0.3)
    leader = lead * tog
    if amt["interval"] > 0:
        # Distance between the hands -> the follower plays a fourth or a fifth above.
        ctl["semis"] = ctl["semis"] + amt["interval"] * follower * ema(interval_steps(f["distance"]), 0.25)
    if amt["cross_filter"] > 0:
        # The follower's height opens / closes the leader's filter, resonant. The loops'
        # fundamentals sit around 150-600 Hz: the sweep must cross them to be heard.
        # follower 0.05 -> 160 Hz (muffled), 0.4 -> 380 Hz, 0.75 -> 900 Hz, 1 -> 1.7 kHz.
        op = np.clip(o("presence"), 0, 1)
        swept = 140 * 2 ** (3.6 * op)
        w = amt["cross_filter"] * leader
        cutoff = np.exp(np.log(cutoff) * (1 - w) + np.log(swept) * w)
        q = 0.8 + 2.4 * op * w
    if amt["mirror"] > 0:
        # Same zone on both pattes -> both freeze and shimmer an octave up.
        m = amt["mirror"] * f["mirror"]
        ctl["scan"] = 1.0 - 0.97 * np.maximum(still, m)
        ctl["size_s"] = ctl["size_s"] * (1 + 0.8 * m)
        ctl["octave_p"] = 0.3 * m
        send_rev = send_rev + 0.45 * m
    if amt["handover"] > 0:
        # The sound travels from the patte left to the patte reached.
        h = amt["handover"] * f["handover"]
        incoming = h * (np.round(f["handover_to"]) == gi + 1)
        leaving = h * (np.round(f["handover_to"]) == other + 1)
        pan = pans[gi] + (pans[other] - pans[gi]) * incoming ** 0.7
        ctl["width"] = ctl["width"] + 0.25 * incoming
        tail_keep = 0.3 * tail * (1 + 1.6 * leaving)
        send_echo = send_echo + 0.55 * (incoming + leaving)
    level = 1.3 * np.maximum(pres ** 0.8, tail_keep) * np.where(lead > 0.5, 1.0, 0.7) * (1 + 0.5 * still)
    fb = 0.3 + 0.4 * follower_pres + 0.15 * sweep
    return dict(ctl=ctl, level=level, cutoff=cutoff, q=q, pan=pan, rev=send_rev, echo=send_echo, fb=fb)


def bed_controls(f):
    n = len(f["t"])
    anyp = np.maximum(f["g1_presence"], f["g2_presence"])
    awake = np.clip(np.maximum(anyp, np.maximum(f["g1_tail"], f["g2_tail"])), 0, 1)
    ctl = {"scan": np.ones(n), "offset_s": np.zeros(n), "size_s": np.full(n, 0.45),
           "overlap": np.full(n, 4.0), "scatter_s": np.full(n, 0.05),
           "semis": np.zeros(n), "detune_c": np.full(n, 3.0), "width": np.full(n, 0.35)}
    # Nobody near: silent. A hand wakes the bed up, the last tail puts it back to sleep.
    level = 0.45 * awake ** 0.5 + 0.15 * f["together"]
    cutoff = 450 * (1 + 1.5 * awake) * (1 + 0.6 * f["together"])
    return dict(ctl=ctl, level=level, cutoff=cutoff, q=None, pan=0.5, rev=np.full(n, 0.25),
                echo=np.zeros(n), fb=np.full(n, 0.3))


def accent_controls(f):
    n = len(f["t"])
    tails = np.maximum(f["g1_tail"], f["g2_tail"])
    ctl = {"scan": np.full(n, 0.35), "offset_s": np.zeros(n), "size_s": np.full(n, 0.7),
           "overlap": np.full(n, 5.0), "scatter_s": np.full(n, 1.5),
           "semis": np.zeros(n), "detune_c": np.full(n, 6.0), "width": np.full(n, 0.45)}
    level = 0.8 * f["together"] + 0.45 * tails ** 1.5
    cutoff = 1500 + 6000 * f["together"]
    return dict(ctl=ctl, level=level, cutoff=cutoff, q=None, pan=0.5, rev=0.35 + 0.4 * tails,
                echo=0.2 * f["together"], fb=np.full(n, 0.4))


def silence_gate(f, release_s=6.0):
    """1 while a hand or a tail is there, then a linear fade over the reverb time to exactly 0.
    The sculpture must be silent when nobody is near it."""
    awake = np.maximum.reduce([f["g1_presence"], f["g2_presence"], f["g1_tail"], f["g2_tail"]]) > 0.001
    g = np.zeros(len(awake))
    level = 0.0
    for i, a in enumerate(awake):
        level = 1.0 if a else max(0.0, level - 1.0 / (release_s * CTRL))
        g[i] = level
    return g


# -- render ---------------------------------------------------------------------
def render(name: str, scenario: str = "tour", amt: dict | None = None, out_dir: str = OUT,
           tag: str = "", extra_s: float = 6.0, seamless: bool = True):
    pal = PALETTES[name]
    dur = SCENARIO_LENGTH[scenario] + extra_s
    f = trajectory_curves(scenario, dur)
    n = int(dur * SR)
    dry = np.zeros((2, n))
    to_rev = np.zeros((2, n))
    to_echo = np.zeros((2, n))
    fb_all = np.zeros(len(f["t"]))
    pans = {l["group"]: l["pan"] for l in pal["layers"] if l["role"] == "group"}
    for li, layer in enumerate(pal["layers"]):
        src = load_source(pal, layer["file"], seamless)
        if layer["role"] == "group":
            gi = layer["group"]
            c = group_controls(f, gi, 1 - gi, pans, amt)
        elif layer["role"] == "bed":
            c = bed_controls(f)
        else:
            c = accent_controls(f)
        level, s_rev, s_echo, fb = c["level"], c["rev"], c["echo"], c["fb"]
        x = granular(src, dur, c["ctl"], c["pan"], seed=li + 1)
        x = lowpass_tv(x, c["cutoff"], c["q"])
        # High-pass: the beds keep their body but lose the sub rumble that muds the mix.
        hp = 70 if layer["role"] == "bed" else 45
        x = signal.sosfilt(signal.butter(2, hp / (SR / 2), "highpass", output="sos"), x, axis=1)
        x *= ctrl_to_audio(level, n) * 10 ** (layer["gain_db"] / 20)
        dry += x
        to_rev += x * ctrl_to_audio(s_rev, n)
        to_echo += x * ctrl_to_audio(s_echo, n)
        fb_all = np.maximum(fb_all, fb)
        print(f"  {layer['role']:6s} {layer['file'][:50]}")
    wet_echo = echo(to_echo, np.clip(fb_all, 0, 0.8))
    wet_rev = reverb(to_rev + 0.5 * wet_echo, reverb_ir())
    mix = dry + 0.6 * wet_echo + 0.7 * wet_rev
    mix = signal.sosfilt(signal.butter(2, 35 / (SR / 2), "highpass", output="sos"), mix, axis=1)
    mix *= ctrl_to_audio(silence_gate(f), n)  # last: true zeros when nobody is near
    # Master: gentle soft clip, then level to -20 dBFS RMS with peaks under -1 dBFS.
    mix = np.tanh(mix * 0.9) / 0.9
    mix *= 10 ** (-20 / 20) / (np.sqrt(np.mean(mix ** 2)) + 1e-12)
    peak = np.max(np.abs(mix))
    if peak > 10 ** (-1 / 20):
        mix *= 10 ** (-1 / 20) / peak
    os.makedirs(out_dir, exist_ok=True)
    stem = name + tag
    wav = os.path.join(out_dir, f"{stem}.wav")
    sf.write(wav, mix.T, SR, subtype="PCM_24")
    plot(stem, pal, mix, f, out_dir, pair=scenario in ("duo", "pass", "duo_pass"))
    return wav, mix, f


def plot(name, pal, mix, f, out_dir=OUT, pair=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mono = mix.mean(0)
    fr, tt, S = signal.spectrogram(mono, SR, nperseg=4096, noverlap=3072, mode="magnitude")
    db = 20 * np.log10(S + 1e-9)
    fig, ax = plt.subplots(3, 1, figsize=(14, 8.5), sharex=True,
                           gridspec_kw={"height_ratios": [3.2, 1.3, 0.6]})
    m = fr > 25
    ax[0].pcolormesh(tt, fr[m], db[m], shading="auto", cmap="magma", vmin=db.max() - 85, vmax=db.max())
    ax[0].set_yscale("log")
    ax[0].set_ylim(30, 16000)
    ax[0].set_ylabel("Hz")
    ax[0].set_title(f"{name} — {pal['doc']}", fontsize=10)
    t = f["t"]
    lanes = (("g1_presence", "tab:orange", "patte 1 présence"),
             ("g2_presence", "tab:cyan", "patte 2 présence"),
             ("g1_sweep", "tab:red", "patte 1 balayage"),
             ("g2_still", "tab:blue", "patte 2 immobile"),
             ("together", "tab:green", "deux mains"),
             ("idle", "0.5", "personne"))
    if pair:
        lanes = (("g1_presence", "tab:orange", "patte 1 présence"),
                 ("g2_presence", "tab:cyan", "patte 2 présence"),
                 ("distance", "tab:red", "écart des mains"),
                 ("mirror", "tab:blue", "miroir"),
                 ("handover", "tab:purple", "passage"),
                 ("together", "tab:green", "deux mains"))
    for k, c, lab in lanes:
        ax[1].plot(t, f[k], color=c, label=lab, lw=1.3)
    ax[1].legend(fontsize=7, ncol=6, loc="upper right")
    ax[1].set_ylim(-0.05, 1.1)
    colors = {"off": "0.92", "approach": "tab:orange", "hover": "gold", "sweep": "tab:red",
              "hold": "tab:blue", "leave": "tab:purple"}
    for row, gk in enumerate(("g1_state", "g2_state")):
        st = f[gk].round().astype(int)
        start = 0
        for i in range(1, len(st) + 1):
            if i == len(st) or st[i] != st[start]:
                ax[2].axvspan(t[start], t[min(i, len(t) - 1)], ymin=row / 2 + 0.05, ymax=row / 2 + 0.45,
                              color=colors[STATES[st[start]]], lw=0)
                start = i
    ax[2].set_yticks([0.25, 0.75], ["patte 1", "patte 2"])
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in colors.values()]
    ax[2].legend(handles, ["rien", "approche", "plane", "balaie", "reste", "part"], fontsize=7,
                 ncol=6, loc="upper right", bbox_to_anchor=(1, -0.35))
    ax[2].set_xlabel("secondes")
    fig.tight_layout()
    fig.savefig(os.path.join(out_dir, f"{name}.png"), dpi=85)
    plt.close(fig)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("compositions", nargs="*", default=list(PALETTES))
    ap.add_argument("--scenario", default="tour")
    ap.add_argument("--interactions", default=None,
                    help="preset name (base, complet...), default: settings.json")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--tag", default="")
    ap.add_argument("--raw-loops", action="store_true", help="loops cut as recorded (no seam crossfade)")
    a = ap.parse_args()
    choice = a.interactions or SETTINGS.get("interactions")
    amt = interactions.resolve(choice, SETTINGS.get("interaction_presets"))
    for nm in a.compositions:
        print(nm, a.scenario, choice)
        wav, mix, _ = render(nm, a.scenario, amt, a.out, a.tag, seamless=not a.raw_loops)
        print(f"  -> {wav}  peak {20 * np.log10(np.max(np.abs(mix))):.1f} dBFS")
