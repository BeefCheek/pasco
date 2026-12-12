"""
sim.py — a fake hand over the multirémine's zones, as raw board values.

Each hand is described over time by: which group (patte), where along it
(0..1), how close (0..1, 1 = touching) and how wide (one finger vs flat hand).
Zone i of the group gets cap * closeness * gaussian(distance to the hand).
Used by the tests and by `bridge.py --sim <scenario>` to listen without the
board.

Scenarios (seconds):
    approach   a hand comes to group 1, hovers, leaves
    sweep      a hand slides along group 1, back and forth
    hold       a hand comes and stays still over group 2
    two        a hand on each group, the second arrives later
    tour       all of the above, then nobody (idle), looping
    duo        two hands: same zone (mirror), then apart (distance), then
               the second hand rises and falls (cross filter)
    pass       a hand goes from patte 1 to patte 2 and back (handover)
    duo_pass   duo then pass, then nobody
    centre     a hand on the zone between the pattes (needs "centre" in settings)
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class Hand:
    group: int          # index in settings.groups; 2 = the centre zone(s)
    position: float     # 0..1 along the group's zones
    closeness: float    # 0..1
    width: float = 0.8  # in zones: 0.6 = one finger, 2.5 = flat hand


def frame(hands: list[Hand], groups: list[list[int]], num_zones: int = 12,
          cap: float = 250.0, noise: float = 2.0, rng: random.Random | None = None) -> list[int]:
    rng = rng or random.Random(0)
    vals = [0.0] * num_zones
    for h in hands:
        if h.group >= len(groups):
            continue  # no such place on this sculpture (centre not set)
        zones = groups[h.group]
        centre = h.position * (len(zones) - 1)
        for k, z in enumerate(zones):
            d = (k - centre) / max(h.width, 1e-3)
            vals[z] += cap * h.closeness * math.exp(-0.5 * d * d)
    return [int(round(v + rng.gauss(0.0, noise))) for v in vals]


def _smooth(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def scenario_hands(name: str, t: float) -> list[Hand]:
    """The hands present at time t in a named scenario."""
    if name == "approach":          # 0-2 s come, 2-5 s hover, 5-6 s leave
        if t < 2:
            c = 0.8 * _smooth(t / 2)
        elif t < 5:
            c = 0.8
        else:
            c = 0.8 * (1 - _smooth(t - 5))
        return [Hand(0, 0.5, c)] if c > 0 else []
    if name == "sweep":             # arrive 0-1 s, sweep 1-7 s, leave 7-8 s
        c = 0.7 * _smooth(t) * (1 - _smooth(t - 7))
        pos = 0.5 + 0.5 * math.sin(2 * math.pi * 0.25 * max(t - 1, 0))
        return [Hand(0, pos, c)] if c > 0 else []
    if name == "hold":              # arrive 0-1 s, stay still 1-6 s, leave
        c = 0.9 * _smooth(t) * (1 - _smooth(t - 6))
        return [Hand(1, 0.3, c, width=2.0)] if c > 0 else []
    if name == "two":               # hand 1 at 0 s, hand 2 at 2 s, both leave at 7 s
        h = []
        c1 = 0.8 * _smooth(t) * (1 - _smooth(t - 7))
        c2 = 0.7 * _smooth(t - 2) * (1 - _smooth(t - 7))
        if c1 > 0:
            h.append(Hand(0, 0.3, c1))
        if c2 > 0:
            h.append(Hand(1, 0.7 + 0.2 * math.sin(t), c2))
        return h
    if name == "duo":               # 13 s
        h = []
        c1 = 0.8 * _smooth(t) * (1 - _smooth(t - 12))
        if c1 > 0:
            h.append(Hand(0, 0.3, c1))
        # Hand 2: lands 1.5 s on the same zone, holds to 5 s, slides away 5-7.5 s,
        # then rises and falls 8-11.5 s, leaves 11.5-12.5 s.
        pos2 = 0.3 + 0.7 * _smooth((t - 5) / 2.5)
        c2 = 0.75 * _smooth(t - 1.5) * (1 - _smooth(t - 11.5))
        if t > 8:
            c2 *= 0.55 + 0.45 * math.cos(2 * math.pi * (t - 8) / 2.0)
        if c2 > 0.01:
            h.append(Hand(1, pos2, c2))
        return h
    if name == "pass":              # 10 s: 1 -> 2 at ~3 s, 2 -> 1 at ~6.5 s
        if t < 3.0:
            return [Hand(0, 0.8, 0.8 * _smooth(t / 0.8) * (1 - _smooth((t - 2.6) / 0.4)))]
        if t < 6.5:
            return [Hand(1, 0.2, 0.8 * _smooth((t - 3.1) / 0.4) * (1 - _smooth((t - 6.1) / 0.4)))]
        return [Hand(0, 0.5, 0.8 * _smooth((t - 6.6) / 0.4) * (1 - _smooth((t - 9) / 1.0)))]
    if name == "duo_pass":          # duo, pass, then 10 s nobody
        if t < 13:
            return scenario_hands("duo", t)
        if t < 23:
            return scenario_hands("pass", t - 13)
        return []
    if name == "tour":              # 6 + 8 + 7 + 8 s of gestures, then 15 s nobody
        for sub, dur in (("approach", 6), ("sweep", 8), ("hold", 7), ("two", 8)):
            if t < dur:
                return scenario_hands(sub, t)
            t -= dur
        return []
    if name == "centre":            # 0-1 s come, 1-5 s stay, 5-6 s leave, then nobody
        c = 0.8 * _smooth(t) * (1 - _smooth(t - 5))
        return [Hand(2, 0.0, c)] if c > 0 else []
    raise ValueError(f"unknown scenario {name!r}")


SCENARIO_LENGTH = {"centre": 16, "approach": 6, "sweep": 8, "hold": 7, "two": 8, "tour": 44,
                   "duo": 13, "pass": 10, "duo_pass": 33}
