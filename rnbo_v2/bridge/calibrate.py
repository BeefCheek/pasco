"""
calibrate.py — find which electrode is which zone, and each zone's scale.

    sudo systemctl stop pasco-v2-bridge      # two programs cannot share the chip
    python3 calibrate.py --seconds 40        # look only
    python3 calibrate.py --seconds 40 --write     # and save it in settings.json

Hands off for the first 3 seconds (noise), then touch each zone about 2 s, once,
in this order (position 0..1 along a patte follows it):

    patte 1: under 1, under 2, over 1, over 2
    centre:  the zone between the pattes
    patte 2: under 1, under 2, over 1, over 2

A zone muted in settings.json (in a patte or the centre, and in ignored_zones) is
skipped: do not touch it, it keeps its place and stays muted.

--write refuses anything but the 9 zones (less the muted ones). --replay file re-reads a recording
(--save file) without the board.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, "..", "settings.json")
QUIET_S = 3.0
MIN_PEAK = 15.0      # an electrode that never rises this much was not touched
MIN_TOUCH_S = 0.25


def layout(traj: dict) -> list[int]:
    return traj["groups"][0] + traj["centre"] + traj["groups"][1]


def muted(traj: dict) -> list[int]:
    return [z for z in layout(traj) if z in traj["ignored_zones"]]


def analyse(rows: list[tuple[float, list[float]]], skip: list[int] = ()) -> dict:
    """rows: (time, 12 values). Returns noise and peak per electrode, and the touch order."""
    if not rows:
        raise ValueError("no readings")
    t0, n = rows[0][0], len(rows[0][1])
    quiet = [r for t, r in rows if t - t0 < QUIET_S]
    noise = [max(r[i] for r in quiet) for i in range(n)]
    peak = [max(r[i] for _, r in rows) for i in range(n)]
    used = [i for i in range(n) if i not in skip and peak[i] >= max(MIN_PEAK, 3 * noise[i])]
    # Who is touched at each moment: the electrode closest to its own maximum.
    order, cur, since = [], None, t0
    for t, r in rows:
        best = max(used, key=lambda i: r[i] / peak[i]) if used else None
        if best is not None and r[best] < 0.5 * peak[best]:
            best = None
        if best != cur:
            cur, since = best, t
        elif cur is not None and cur not in order and t - since >= MIN_TOUCH_S:
            order.append(cur)
    return {"noise": noise, "peak": peak, "order": order}


def to_trajectory(res: dict, traj: dict, cap_ratio: float = 0.6) -> dict:
    """The trajectory settings with the zones, caps and deadbands just measured."""
    o, mute = list(res["order"]), muted(traj)
    if len(o) != 9 - len(mute) or set(o) & set(mute):
        raise ValueError(f"{len(o)} zones found ({o}), expected {9 - len(mute)}: nothing written")
    for place, z in enumerate(layout(traj)):
        if z in mute:
            o.insert(place, z)
    n = len(res["peak"])
    out = dict(traj)
    out["num_zones"] = n
    out["groups"] = [o[0:4], o[5:9]]
    out["centre"] = [o[4]]
    out["ignored_zones"] = [i for i in range(n) if i not in o or i in mute]
    out["cap"] = [round(cap_ratio * res["peak"][i], 1) if i in res["order"] else 250 for i in range(n)]
    out["deadband"] = [max(4, round(3 * res["noise"][i])) if i in res["order"] else 6 for i in range(n)]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--seconds", type=float, default=40)
    p.add_argument("--write", action="store_true")
    p.add_argument("--save", help="keep the raw rows in this file")
    p.add_argument("--replay", help="analyse a saved file instead of the board")
    p.add_argument("--settings", default=SETTINGS)
    a = p.parse_args(argv)
    if a.replay:
        with open(a.replay) as f:
            rows = [(float(x[0]), [float(v) for v in x[1:]]) for x in map(str.split, f) if x]
    else:
        from mpr121 import mpr121_rows
        rows = []
        for t, r in mpr121_rows(12):
            if not rows:
                print("hands off 3 s, then touch the zones in order", flush=True)
            rows.append((t, r))
            if t - rows[0][0] > a.seconds:
                break
    if a.save:
        with open(a.save, "w") as f:
            f.writelines(f"{t:.3f} " + " ".join(map(str, r)) + "\n" for t, r in rows)
    with open(a.settings) as f:
        skip = muted(json.load(f)["trajectory"])
    if skip:
        print("muted, skipped:", skip)
    res = analyse(rows, skip)
    for i in range(len(res["peak"])):
        where = f"touched #{res['order'].index(i) + 1}" if i in res["order"] else "-"
        print(f"electrode {i:2d}  noise {res['noise'][i]:5.1f}  peak {res['peak'][i]:6.1f}  {where}")
    print("order:", res["order"])
    if a.write:
        with open(a.settings) as f:
            d = json.load(f)
        try:
            d["trajectory"] = to_trajectory(res, d["trajectory"])
        except ValueError as e:
            sys.exit(str(e))
        with open(a.settings, "w") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print("saved in", os.path.abspath(a.settings))


if __name__ == "__main__":
    main()
