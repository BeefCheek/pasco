"""
make_patch.py — writes the pasco v2 RNBO patch from the offline prototype.

    python3 rnbo_v2/max/make_patch.py     # pasco_v2.rnbopat + pasco_v2_pi.maxpat

One codebox~ plays the four slots (buffer~ slot_bed, slot_patte1, slot_patte2,
slot_accent) the way tools/render_examples.py does: granular reading driven by
the trajectories, a resonant low-pass per layer, a feedback echo, a reverb,
then the silence gate (exact zeros when nobody is near) and a soft clip.

Everything the bridge sends is a param: the trajectories (g1_presence ...),
the interactions (x_interval ...), each slot's gain and pan, master, and the
IR remote's master_volume (0..1, default 0.8) and mute.
The files themselves are data refs, so changing the composition or a sound
never needs a re-export; only a change here does.

Outports: "gate" (1 awake .. 0 silent) and "level" (output level), 4 times
a second, to check the patch from the runner's OSC.
"""

import json
import os

from make_buftest import APP, Patch

HERE = os.path.dirname(os.path.abspath(__file__))

SLOTS = ("bed", "patte1", "patte2", "accent")
NV = 12          # grain voices per layer
NF = 8           # fields per voice: active, pos, rate, phase, inc, gl, gr, amp
CB = 32          # control block, samples

# (name, default, min, max), in codebox inlet order.
PARAMS = (
    [(f"g{g}_{k}", 0.0, -1.0 if k == "approach" else 0.0, 1.0)
     for g in (1, 2) for k in ("presence", "approach", "position", "sweep", "still", "spread", "tail", "lead")]
    + [("together", 0.0, 0.0, 1.0), ("distance", 0.0, 0.0, 1.0), ("mirror", 0.0, 0.0, 1.0),
       ("handover", 0.0, 0.0, 1.0), ("handover_to", 0.0, 0.0, 2.0)]
    + [(x, 0.0, 0.0, 1.0) for x in ("x_interval", "x_filter", "x_mirror", "x_handover")]
    + [(f"{s}_{k}", 1.0 if k == "gain" else 0.5, 0.0, 2.0 if k == "gain" else 1.0)
       for s in SLOTS for k in ("gain", "pan")]
    + [("master", 1.0, 0.0, 4.0)]
    # The IR remote (ir_volume.py) sends these two, as for the other sculptures.
    + [("master_volume", 0.8, 0.0, 1.0), ("mute", 0.0, 0.0, 1.0)]
)


def group_ctl(i: int) -> str:
    """Control mapping of patte i+1 (layer i+1), as group_controls() in the prototype."""
    g, o = i + 1, 2 - i
    return f"""
    // -- patte {g} (leader or follower of patte {o})
    let fp{g} = g{o}_presence * (1 - g{o}_lead);
    t_scan{g} = 1 - 0.97 * g{g}_still;
    t_offs{g} = (g{g}_position - 0.5) * 6;
    t_size{g} = (0.22 + 0.45 * g{g}_still + 0.12 * g{g}_spread) * (1 - 0.6 * g{g}_sweep);
    t_ov{g} = 4 + 6 * g{g}_sweep;
    t_scat{g} = 0.02 + 0.6 * g{g}_sweep + 0.25 * g{g}_still;
    t_semis{g} = 1.8 * g{g}_approach + g{g}_still * 0.35 * sin(6.283185307 * 0.07 * tsec);
    t_det{g} = 4 + 18 * g{g}_spread;
    t_width{g} = 0.08 + 0.4 * g{g}_spread;
    t_oct{g} = 0;
    let tk{g} = 0.3 * g{g}_tail;
    t_cut{g} = 220 * pow(45, clamp(g{g}_presence + 0.25 * g{g}_spread, 0, 1));
    t_q{g} = 0.8;
    t_pan{g} = patte{g}_pan;
    t_rev{g} = 0.12 + 0.55 * g{g}_tail + 0.3 * g{g}_still + 0.35 * fp{g};
    t_echo{g} = 0.45 * g{g}_sweep + 0.4 * fp{g};
    let tog{g} = 0;
    if (together > 0.5) {{ tog{g} = 1; }}
    fol{g} = fol{g} + (((1 - g{g}_lead) * tog{g}) - fol{g}) * k_fol;
    let lead{g} = g{g}_lead * together;
    let steps{g} = 7;
    if (distance < 0.5) {{ steps{g} = 5; }}
    if (distance < 0.2) {{ steps{g} = 0; }}
    ivl{g} = ivl{g} + (steps{g} - ivl{g}) * k_ivl;
    if (x_interval > 0) {{
        t_semis{g} = t_semis{g} + x_interval * fol{g} * ivl{g};
    }}
    if (x_filter > 0) {{
        let op{g} = clamp(g{o}_presence, 0, 1);
        let sw{g} = 140 * pow(2, 3.6 * op{g});
        let w{g} = x_filter * lead{g};
        t_cut{g} = exp(log(t_cut{g}) * (1 - w{g}) + log(sw{g}) * w{g});
        t_q{g} = 0.8 + 2.4 * op{g} * w{g};
    }}
    if (x_mirror > 0) {{
        let m{g} = x_mirror * mirror;
        t_scan{g} = 1 - 0.97 * max(g{g}_still, m{g});
        t_size{g} = t_size{g} * (1 + 0.8 * m{g});
        t_oct{g} = 0.3 * m{g};
        t_rev{g} = t_rev{g} + 0.45 * m{g};
    }}
    if (x_handover > 0) {{
        let h{g} = x_handover * handover;
        let to{g} = floor(handover_to + 0.5);
        let inc{g} = 0;
        let lv{g} = 0;
        if (to{g} == {g}) {{ inc{g} = h{g}; }}
        if (to{g} == {o}) {{ lv{g} = h{g}; }}
        t_pan{g} = patte{g}_pan + (patte{o}_pan - patte{g}_pan) * pow(inc{g}, 0.7);
        t_width{g} = t_width{g} + 0.25 * inc{g};
        tk{g} = 0.3 * g{g}_tail * (1 + 1.6 * lv{g});
        t_echo{g} = t_echo{g} + 0.55 * (inc{g} + lv{g});
    }}
    let lf{g} = 0.7;
    if (g{g}_lead > 0.5) {{ lf{g} = 1; }}
    t_lvl{g} = 1.3 * max(pow(g{g}_presence, 0.8), tk{g}) * lf{g} * (1 + 0.5 * g{g}_still) * patte{g}_gain;
    t_fb{g} = 0.3 + 0.4 * fp{g} + 0.15 * g{g}_sweep;
"""


CTL_BED = """
    // -- bed: wakes with the first hand, sleeps after the last tail
    let awake0 = clamp(max(max(g1_presence, g2_presence), max(g1_tail, g2_tail)), 0, 1);
    t_scan0 = 1; t_offs0 = 0; t_size0 = 0.45; t_ov0 = 4; t_scat0 = 0.05;
    t_semis0 = 0; t_det0 = 3; t_width0 = 0.35; t_oct0 = 0;
    t_lvl0 = (0.45 * sqrt(awake0) + 0.15 * together) * bed_gain;
    t_cut0 = 450 * (1 + 1.5 * awake0) * (1 + 0.6 * together);
    t_q0 = 0.8; t_pan0 = bed_pan; t_rev0 = 0.25; t_echo0 = 0; t_fb0 = 0.3;
"""

CTL_ACCENT = """
    // -- accent: two hands together, and the tails of leaving hands
    let tails3 = max(g1_tail, g2_tail);
    t_scan3 = 0.35; t_offs3 = 0; t_size3 = 0.7; t_ov3 = 5; t_scat3 = 1.5;
    t_semis3 = 0; t_det3 = 6; t_width3 = 0.45; t_oct3 = 0;
    t_lvl3 = (0.8 * together + 0.45 * pow(tails3, 1.5)) * accent_gain;
    t_cut3 = 1500 + 6000 * together;
    t_q3 = 0.8; t_pan3 = accent_pan; t_rev3 = 0.35 + 0.4 * tails3; t_echo3 = 0.2 * together; t_fb3 = 0.4;
"""


def biquad_coefs(i: int, hp_hz: int) -> str:
    return f"""
    s_cut{i} = s_cut{i} + (t_cut{i} - s_cut{i}) * k_blk;
    s_q{i} = s_q{i} + (t_q{i} - s_q{i}) * k_blk;
    {{
        let w = 6.283185307 * clamp(s_cut{i}, 40, sr * 0.45) / sr;
        let al = sin(w) / (2 * s_q{i});
        let cw = cos(w);
        let a0 = 1 + al;
        lb0_{i} = (1 - cw) * 0.5 / a0; lb1_{i} = (1 - cw) / a0; la1_{i} = -2 * cw / a0; la2_{i} = (1 - al) / a0;
        let wh = 6.283185307 * {hp_hz} / sr;
        let alh = sin(wh) / (2 * 0.7071);
        let cwh = cos(wh);
        let a0h = 1 + alh;
        hb0_{i} = (1 + cwh) * 0.5 / a0h; hb1_{i} = -(1 + cwh) / a0h; ha1_{i} = -2 * cwh / a0h; ha2_{i} = (1 - alh) / a0h;
    }}
"""


def layer_audio(i: int) -> str:
    """Per-sample: scan pointer, grain scheduler, voices, filters, sends."""
    vb = i * NV * NF
    return f"""
    // ---- layer {i} ({SLOTS[i]})
    {{
        let len = dim(B{i});
        s_lvl{i} = s_lvl{i} + (t_lvl{i} - s_lvl{i}) * k_smp;
        s_pan{i} = s_pan{i} + (t_pan{i} - s_pan{i}) * k_smp;
        s_rev{i} = s_rev{i} + (t_rev{i} - s_rev{i}) * k_smp;
        s_echo{i} = s_echo{i} + (t_echo{i} - s_echo{i}) * k_smp;
        ptr{i} = ptr{i} + t_scan{i};
        if (ptr{i} >= len) {{ ptr{i} = ptr{i} - len; }}
        cnt{i} = cnt{i} - 1;
        if (cnt{i} <= 0) {{
            let size = t_size{i} * sr;
            if (size < 64) {{ size = 64; }}
            cnt{i} = (size / t_ov{i}) * random(0.8, 1.2);
            if (s_lvl{i} > 0.00001) {{
                let pos = ptr{i} + (t_offs{i} + random(-1, 1) * t_scat{i}) * sr;
                pos = pos - floor(pos / len) * len;
                let semis = t_semis{i} + random(-1, 1) * t_det{i} / 100;
                if (random(0, 1) < t_oct{i}) {{ semis = semis + 12; }}
                let pan = clamp(s_pan{i} + random(-1, 1) * t_width{i}, 0, 1);
                let found = 0;
                for (var v = 0; v < {NV}; v += 1) {{
                    if (found == 0) {{
                        let b = {vb} + v * {NF};
                        if (peek(V, b, 0)[0] < 0.5) {{
                            poke(V, 1, b, 0, 0);
                            poke(V, pos, b + 1, 0, 0);
                            poke(V, pow(2, semis / 12), b + 2, 0, 0);
                            poke(V, 0, b + 3, 0, 0);
                            poke(V, 1 / size, b + 4, 0, 0);
                            poke(V, cos(pan * 1.570796327), b + 5, 0, 0);
                            poke(V, sin(pan * 1.570796327), b + 6, 0, 0);
                            poke(V, 2 / t_ov{i}, b + 7, 0, 0);
                            found = 1;
                        }}
                    }}
                }}
            }}
        }}
        let xl = 0;
        let xr = 0;
        for (var v = 0; v < {NV}; v += 1) {{
            let b = {vb} + v * {NF};
            if (peek(V, b, 0)[0] > 0.5) {{
                let pos = peek(V, b + 1, 0)[0];
                let ph = peek(V, b + 3, 0)[0];
                let i0 = floor(pos);
                let fr = pos - i0;
                let i1 = i0 + 1;
                if (i1 >= len) {{ i1 = 0; }}
                let a = peek(B{i}, i0, 0)[0];
                let c = peek(B{i}, i1, 0)[0];
                let s = (a + fr * (c - a)) * (0.5 - 0.5 * cos(6.283185307 * ph)) * peek(V, b + 7, 0)[0];
                xl = xl + s * peek(V, b + 5, 0)[0];
                xr = xr + s * peek(V, b + 6, 0)[0];
                pos = pos + peek(V, b + 2, 0)[0];
                if (pos >= len) {{ pos = pos - len; }}
                ph = ph + peek(V, b + 4, 0)[0];
                poke(V, pos, b + 1, 0, 0);
                poke(V, ph, b + 3, 0, 0);
                if (ph >= 1) {{ poke(V, 0, b, 0, 0); }}
            }}
        }}
        // resonant low-pass, then high-pass, per channel
        let yl = lb0_{i} * xl + lb1_{i} * lxl1_{i} + lb0_{i} * lxl2_{i} - la1_{i} * lyl1_{i} - la2_{i} * lyl2_{i};
        lxl2_{i} = lxl1_{i}; lxl1_{i} = xl; lyl2_{i} = lyl1_{i}; lyl1_{i} = yl;
        let yr = lb0_{i} * xr + lb1_{i} * lxr1_{i} + lb0_{i} * lxr2_{i} - la1_{i} * lyr1_{i} - la2_{i} * lyr2_{i};
        lxr2_{i} = lxr1_{i}; lxr1_{i} = xr; lyr2_{i} = lyr1_{i}; lyr1_{i} = yr;
        let zl = hb0_{i} * yl + hb1_{i} * hxl1_{i} + hb0_{i} * hxl2_{i} - ha1_{i} * hyl1_{i} - ha2_{i} * hyl2_{i};
        hxl2_{i} = hxl1_{i}; hxl1_{i} = yl; hyl2_{i} = hyl1_{i}; hyl1_{i} = zl;
        let zr = hb0_{i} * yr + hb1_{i} * hxr1_{i} + hb0_{i} * hxr2_{i} - ha1_{i} * hyr1_{i} - ha2_{i} * hyr2_{i};
        hxr2_{i} = hxr1_{i}; hxr1_{i} = yr; hyr2_{i} = hyr1_{i}; hyr1_{i} = zr;
        zl = zl * s_lvl{i};
        zr = zr * s_lvl{i};
        dryl = dryl + zl; dryr = dryr + zr;
        revl = revl + zl * s_rev{i}; revr = revr + zr * s_rev{i};
        echl = echl + zl * s_echo{i}; echr = echr + zr * s_echo{i};
    }}
"""


FX = """
    // ---- echo: 0.42 s left, 0.56 s right, damped repeats
    let fbk = clamp(max(max(t_fb0, t_fb1), max(t_fb2, t_fb3)), 0, 0.8);
    let elen = dim(EL);
    let erl = ewi - floor(0.42 * sr);
    if (erl < 0) { erl = erl + elen; }
    let err = ewi - floor(0.56 * sr);
    if (err < 0) { err = err + elen; }
    edl = edl + (peek(EL, erl, 0)[0] - edl) * k_damp;
    edr = edr + (peek(ER, err, 0)[0] - edr) * k_damp;
    poke(EL, echl + fbk * edl, ewi, 0, 0);
    poke(ER, echr + fbk * edr, ewi, 0, 0);
    ewi = ewi + 1;
    if (ewi >= elen) { ewi = 0; }
    // ---- reverb: two diffusers, then a 4-line feedback network, about 5 s
    let rin = (revl + revr + 0.5 * (edl + edr)) * 0.5;
    let rlen = dim(RV);
    let d1 = peek(RV, ap1w, 0)[0];
    let u1 = rin + 0.7 * d1;
    poke(RV, u1, ap1w, 0, 0);
    let o1 = d1 - 0.7 * u1;
    let d2 = peek(RV, 200 + ap2w, 0)[0];
    let u2 = o1 + 0.7 * d2;
    poke(RV, u2, 200 + ap2w, 0, 0);
    let o2 = d2 - 0.7 * u2;
    ap1w = ap1w + 1; if (ap1w >= 142) { ap1w = 0; }
    ap2w = ap2w + 1; if (ap2w >= 379) { ap2w = 0; }
    let r0 = peek(RV, 1000 + rw0, 0)[0];
    let r1 = peek(RV, 4000 + rw1, 0)[0];
    let r2 = peek(RV, 8000 + rw2, 0)[0];
    let r3 = peek(RV, 12000 + rw3, 0)[0];
    rd0 = rd0 + (r0 - rd0) * k_rdamp; rd1 = rd1 + (r1 - rd1) * k_rdamp;
    rd2 = rd2 + (r2 - rd2) * k_rdamp; rd3 = rd3 + (r3 - rd3) * k_rdamp;
    let h0 = (rd0 + rd1 + rd2 + rd3) * 0.5;
    let h1 = (rd0 - rd1 + rd2 - rd3) * 0.5;
    let h2 = (rd0 + rd1 - rd2 - rd3) * 0.5;
    let h3 = (rd0 - rd1 - rd2 + rd3) * 0.5;
    poke(RV, o2 + rg0 * h0, 1000 + rw0, 0, 0);
    poke(RV, -o2 + rg1 * h1, 4000 + rw1, 0, 0);
    poke(RV, o2 + rg2 * h2, 8000 + rw2, 0, 0);
    poke(RV, -o2 + rg3 * h3, 12000 + rw3, 0, 0);
    rw0 = rw0 + 1; if (rw0 >= 2473) { rw0 = 0; }
    rw1 = rw1 + 1; if (rw1 >= 3119) { rw1 = 0; }
    rw2 = rw2 + 1; if (rw2 >= 3767) { rw2 = 0; }
    rw3 = rw3 + 1; if (rw3 >= 3989) { rw3 = 0; }
    let wl = 0.6 * (r0 + r2);
    let wr = 0.6 * (r1 + r3);
    // ---- master: mix, 35 Hz high-pass, silence gate last, soft clip
    let ml = dryl + 0.6 * edl + 0.7 * wl;
    let mr = dryr + 0.6 * edr + 0.7 * wr;
    let ol = mb0 * ml + mb1 * mxl1 + mb0 * mxl2 - ma1 * myl1 - ma2 * myl2;
    mxl2 = mxl1; mxl1 = ml; myl2 = myl1; myl1 = ol;
    let orr = mb0 * mr + mb1 * mxr1 + mb0 * mxr2 - ma1 * myr1 - ma2 * myr2;
    mxr2 = mxr1; mxr1 = mr; myr2 = myr1; myr1 = orr;
    sgate = sgate + (gate - sgate) * k_gate;
    if (gate <= 0) { sgate = 0; }
    // remote volume: squared for a natural feel, 50 ms glide; mute glides to exactly 0
    svol = svol + ((master_volume * master_volume * (1 - mute)) - svol) * k_vol;
    if (mute > 0.5) { if (svol < 0.0001) { svol = 0; } }
    let fl = tanh(ol * sgate * 0.9) / 0.9 * master * svol;
    let fr2 = tanh(orr * sgate * 0.9) / 0.9 * master * svol;
    out1 = fl;
    out2 = fr2;
    out3 = gate;
    out4 = abs(fl) + abs(fr2);
"""


def code() -> str:
    lines = ["// pasco v2 — generated by rnbo_v2/max/make_patch.py: edit there, not here.",
             '@state B0 = new buffer("slot_bed");',
             '@state B1 = new buffer("slot_patte1");',
             '@state B2 = new buffer("slot_patte2");',
             '@state B3 = new buffer("slot_accent");',
             '@state V = new buffer("pv_voices");',
             '@state EL = new buffer("pv_echo_l");',
             '@state ER = new buffer("pv_echo_r");',
             '@state RV = new buffer("pv_reverb");']
    names = ["cb", "tsec", "gate", "sgate", "ewi", "edl", "edr", "ap1w", "ap2w",
             "rw0", "rw1", "rw2", "rw3", "rd0", "rd1", "rd2", "rd3",
             "mxl1", "mxl2", "myl1", "myl2", "mxr1", "mxr2", "myr1", "myr2",
             "fol1", "fol2", "ivl1", "ivl2"]
    for i in range(4):
        for k in ("scan", "offs", "size", "ov", "scat", "semis", "det", "width", "oct",
                  "lvl", "cut", "q", "pan", "rev", "echo", "fb"):
            names.append(f"t_{k}{i}")
        names += [f"s_{k}{i}" for k in ("lvl", "pan", "rev", "echo")]
        names += [f"ptr{i}", f"cnt{i}"]
        for pre in ("l", "h"):
            names += [f"{pre}b0_{i}", f"{pre}b1_{i}", f"{pre}a1_{i}", f"{pre}a2_{i}"]
            names += [f"{pre}{s}{c}{n}_{i}" for s in "xy" for c in "lr" for n in "12"]
    lines += [f"@state {n} = 0;" for n in names]
    lines += [f"@state s_cut{i} = 1000;" for i in range(4)] + [f"@state s_q{i} = 0.8;" for i in range(4)]
    lines += ["@state mb0 = 0;", "@state mb1 = 0;", "@state ma1 = 0;", "@state ma2 = 0;",
              "@state rg0 = 0;", "@state rg1 = 0;", "@state rg2 = 0;", "@state rg3 = 0;",
              "@state k_smp = 0;", "@state k_blk = 0;", "@state k_fol = 0;", "@state k_ivl = 0;",
              "@state k_damp = 0;", "@state k_rdamp = 0;", "@state k_gate = 0;",
              "@state k_vol = 0;", "@state svol = 0.64;", ""]
    for n, (name, *_rest) in enumerate(PARAMS):
        lines.append(f"let {name} = in{n + 1};")
    lines += ["let sr = samplerate();", "",
              "// ---- control block: trajectories -> layer targets, every %d samples" % CB,
              "cb = cb - 1;", "if (cb <= 0) {", f"    cb = {CB};", f"    tsec = tsec + {CB} / sr;",
              f"    k_smp = 1 - exp(-1 / (0.02 * sr));",
              f"    k_blk = 1 - exp(-{CB} / (0.03 * sr));",
              f"    k_fol = 1 - exp(-{CB} / (0.3 * sr));",
              f"    k_ivl = 1 - exp(-{CB} / (0.25 * sr));",
              "    k_damp = 1 - exp(-6.283185307 * 3500 / sr);",
              "    k_rdamp = 1 - exp(-6.283185307 * 5000 / sr);",
              "    k_gate = 1 - exp(-1 / (0.005 * sr));",
              "    k_vol = 1 - exp(-1 / (0.05 * sr));",
              "    rg0 = pow(10, -3 * 2473 / (sr * 5)); rg1 = pow(10, -3 * 3119 / (sr * 5));",
              "    rg2 = pow(10, -3 * 3767 / (sr * 5)); rg3 = pow(10, -3 * 3989 / (sr * 5));",
              "    {",
              "        let wm = 6.283185307 * 35 / sr;",
              "        let alm = sin(wm) / (2 * 0.7071);",
              "        let cwm = cos(wm);",
              "        mb0 = (1 + cwm) * 0.5 / (1 + alm); mb1 = -(1 + cwm) / (1 + alm);",
              "        ma1 = -2 * cwm / (1 + alm); ma2 = (1 - alm) / (1 + alm);",
              "    }",
              "    // silence gate: 1 while a hand or a tail is there, then a 6 s fade to exactly 0",
              "    if (max(max(g1_presence, g2_presence), max(g1_tail, g2_tail)) > 0.001) {",
              "        gate = 1;", "    } else {",
              f"        gate = max(0, gate - {CB} / (6 * sr));", "    }"]
    lines.append(CTL_BED)
    lines.append(group_ctl(0))
    lines.append(group_ctl(1))
    lines.append(CTL_ACCENT)
    for i in range(4):
        lines.append(biquad_coefs(i, 70 if i == 0 else 45))
    lines.append("}")
    lines += ["let dryl = 0; let dryr = 0; let revl = 0; let revr = 0; let echl = 0; let echr = 0;"]
    for i in range(4):
        lines.append(layer_audio(i))
    lines.append(FX)
    return "\n".join(lines)


def codebox(p: Patch, x, y):
    n_in = len(PARAMS)
    p.n += 1
    bid = f"obj-{p.n}"
    p.boxes.append({"box": {
        "id": bid, "maxclass": "codebox~", "code": code(),
        "fontface": 0, "fontname": "<Monospaced>", "fontsize": 11.0,
        "numinlets": n_in, "numoutlets": 4, "outlettype": ["signal"] * 4,
        "patching_rect": [x, y, 1400.0, 300.0],
        "rnbo_classname": "codebox~", "rnbo_extra_attributes": {"code": code(), "nocache": 0, "safemath": 1, "expr": ""},
    }})
    return bid


def param(p, name, default, lo, hi, x, y):
    return p.obj(f"param {name} {default:g} @min {lo:g} @max {hi:g}", x, y, 1, 2, w=150)


def build():
    p = Patch()
    p.comment("pasco v2 — generated by rnbo_v2/max/make_patch.py. Sounds: data refs slot_bed, slot_patte1, "
              "slot_patte2, slot_accent (set by the bridge). Params: sent by the bridge.", 20, 10, 1200)
    for i, s in enumerate(SLOTS):
        p.obj(f"buffer~ slot_{s} 48000 1", 20 + 200 * i, 40, 1, 2, ["", "bang"], w=180)
    # Work memory of the codebox (RNBO buffer~ sizes are in samples): voices, echo lines, reverb lines.
    p.obj(f"buffer~ pv_voices {4 * NV * NF} 1", 820, 40, 1, 2, ["", "bang"], w=220)  # sizes in samples
    p.obj("buffer~ pv_echo_l 60000 1", 1060, 40, 1, 2, ["", "bang"], w=170)
    p.obj("buffer~ pv_echo_r 60000 1", 1250, 40, 1, 2, ["", "bang"], w=170)
    p.obj("buffer~ pv_reverb 16100 1", 1440, 40, 1, 2, ["", "bang"], w=230)
    cb = codebox(p, 20, 260)
    for n, (name, d, lo, hi) in enumerate(PARAMS):
        pid = param(p, name, d, lo, hi, 20 + (n % 9) * 160, 80 + (n // 9) * 40)
        p.link(pid, 0, cb, n)
    o1 = p.obj("out~ 1", 20, 600, 1, 0)
    o2 = p.obj("out~ 2", 120, 600, 1, 0)
    p.link(cb, 0, o1)
    p.link(cb, 1, o2)
    for outlet, name, x in ((2, "gate", 260), (3, "level", 460)):
        sn = p.obj("snapshot~ 250", x, 600, 2, 1, [""])
        op = p.obj(f"outport {name}", x, 640, 1, 0)
        p.link(cb, outlet, sn)
        p.link(sn, 0, op)
    return {"patcher": {"fileversion": 1, "appversion": APP, "classnamespace": "rnbo",
                        "rect": [60.0, 60.0, 1500.0, 720.0], "gridsize": [15.0, 15.0],
                        "title": "pasco_v2", "boxes": p.boxes, "lines": p.lines}}


def host():
    h = Patch()
    h.comment("pasco v2: export this rnbo~ to the Pi (waynePi5). The bridge sets the sounds and params.", 20, 10, 700)
    r = h.obj("rnbo~ @title pasco_v2 @dumpoutlet 1", 20, 50, 1, 4, ["signal", "signal", "list", ""], w=280,
              varname="rnbo_pasco_v2",
              patcher=build()["patcher"], rnboversion="1.4.3", rnboattrcache={},
              saved_object_attributes={"optimization": "O3", "parameter_enable": 1})
    pr = h.obj("print pasco_v2", 320, 110, 1, 0)
    h.link(r, 3, pr)
    return {"patcher": {"fileversion": 1, "appversion": APP, "classnamespace": "box",
                        "rect": [80.0, 80.0, 700.0, 300.0], "gridsize": [15.0, 15.0],
                        "boxes": h.boxes, "lines": h.lines}}


if __name__ == "__main__":
    for name, d in (("pasco_v2.rnbopat", build()), ("pasco_v2_pi.maxpat", host())):
        with open(os.path.join(HERE, name), "w") as f:
            json.dump(d, f, indent=1)
        print("wrote", name)
    print(f"{len(PARAMS)} params, codebox {len(code().splitlines())} lines")
