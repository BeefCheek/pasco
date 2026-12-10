"""
interactions.py — which interactions between the two pattes are on, and how much.

Chosen at installation in settings.json:

    "interactions": "complet"                      # a preset by name
    "interactions": {"interval": 1, "mirror": 0.5, ...}   # or the amounts

Each amount is 0 (off) .. 1 (as tested in the renders). Missing ones are 0.

    interval      distance between the hands -> the follower plays a fourth / a fifth
    cross_filter  the follower's height opens / closes the leader's resonant filter
    mirror        same zone on both pattes -> both freeze, grains shimmer an octave up
    handover      a hand going from one patte to the other carries the sound across

"base" (all 0) is the first version, without any of them.
"""

from __future__ import annotations

NAMES = ("interval", "cross_filter", "mirror", "handover")
PARAM = {"interval": "x_interval", "cross_filter": "x_filter",
         "mirror": "x_mirror", "handover": "x_handover"}
BUILTIN_PRESETS = {
    "base": {n: 0.0 for n in NAMES},
    "complet": {n: 1.0 for n in NAMES},
}


def resolve(choice, presets: dict | None = None) -> dict[str, float]:
    """A preset name or a dict of amounts -> the four amounts, checked."""
    presets = {**BUILTIN_PRESETS, **(presets or {})}
    if choice is None:
        choice = "base"
    if isinstance(choice, str):
        if choice not in presets:
            raise ValueError(f"unknown interaction preset {choice!r}, known: {sorted(presets)}")
        choice = presets[choice]
    if not isinstance(choice, dict):
        raise ValueError("interactions must be a preset name or a dict of amounts")
    unknown = set(choice) - set(NAMES)
    if unknown:
        raise ValueError(f"unknown interactions {sorted(unknown)}, known: {list(NAMES)}")
    out = {}
    for n in NAMES:
        v = float(choice.get(n, 0.0))
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"interaction {n} = {v}, expected 0..1")
        out[n] = v
    return out


def from_settings(raw: dict) -> dict[str, float]:
    return resolve(raw.get("interactions"), raw.get("interaction_presets"))


def as_params(amounts: dict[str, float]) -> dict[str, float]:
    return {PARAM[n]: amounts[n] for n in NAMES}
