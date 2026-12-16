"""
composition.py — which sound goes in which slot of the patch.

The RNBO patch has four fixed slots, each a buffer~ that the runner exposes
as a data ref: slot_bed, slot_patte1, slot_patte2, slot_accent. Changing the
composition only changes which file each buffer holds (plus each slot's gain
and pan), so it never needs a re-export.

    plan = slot_plan(settings)            # composition from settings.json
    plan = slot_plan(settings, "souffle") # or by name
    data_refs(plan, root)                 # {"slot_bed": "<root>/souffle/WAYNE....wav", ...}
    as_params(plan)                       # {"bed_gain": 0.5, "bed_pan": 0.5, ...}

Files are the seamless loops made by tools/loops.py, in
sounds/loops/<composition>/<file name>. On the Pi the runner reads them from
~/Documents/rnbo/datafiles/pasco_v2/<composition>/ (a link to that folder), so
root is "pasco_v2" there; on the Mac, root is the absolute loops folder.

A slot the composition leaves empty gets gain 0 and keeps whatever file it
had: it is silent either way.
"""

from __future__ import annotations

import os

SLOTS = ("bed", "patte1", "patte2", "accent")


def _slot_of(layer: dict) -> str:
    role = layer.get("role")
    if role == "group":
        return ("patte1", "patte2")[int(layer["group"])]
    if role in ("bed", "accent"):
        return role
    raise ValueError(f"unknown layer role {role!r}")


def slot_plan(settings: dict, name: str | None = None) -> dict:
    """{"composition": name, "slots": {slot: {"file", "gain_db", "pan"} or None}}."""
    name = name or settings.get("composition")
    comps = settings.get("compositions", {})
    if name not in comps:
        raise ValueError(f"unknown composition {name!r}, choose from {', '.join(comps)}")
    # Every layer lower, so loud bubbles stay clear of the patch's soft clip;
    # eq/eq.txt gives the level back after it.
    headroom = float(settings.get("headroom_db", 0.0))
    slots: dict[str, dict | None] = {s: None for s in SLOTS}
    for layer in comps[name]["layers"]:
        s = _slot_of(layer)
        if slots[s] is not None:
            raise ValueError(f"composition {name!r}: two layers in slot {s}")
        slots[s] = {
            "file": os.path.basename(layer["file"]),
            "gain_db": float(layer.get("gain_db", 0.0)) - headroom,
            "pan": float(layer.get("pan", 0.5)),
        }
    return {"composition": name, "slots": slots}


def data_refs(plan: dict, root: str) -> dict[str, str]:
    """Buffer name -> file to load, for the slots that have a sound."""
    return {f"slot_{s}": f"{root.rstrip('/')}/{plan['composition']}/{v['file']}"
            for s, v in plan["slots"].items() if v is not None}


def as_params(plan: dict) -> dict[str, float]:
    """<slot>_gain (linear, 0 = empty slot) and <slot>_pan (0 left .. 1 right)."""
    out = {}
    for s, v in plan["slots"].items():
        out[f"{s}_gain"] = 0.0 if v is None else round(10 ** (v["gain_db"] / 20), 4)
        out[f"{s}_pan"] = 0.5 if v is None else v["pan"]
    return out


def local_loops_dir(here: str) -> str:
    """The loops folder next to settings.json, as an absolute path (for Max)."""
    return os.path.abspath(os.path.join(here, "..", "sounds", "loops"))
