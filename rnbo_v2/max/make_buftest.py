"""
make_buftest.py — the smallest RNBO patch that answers one question: can the
runner on the Pi swap the sound in a buffer at runtime, with no re-export?

    python3 rnbo_v2/max/make_buftest.py   # writes buftest.rnbopat + buftest_pi.maxpat

buftest: buffer~ slot_patte1 -> groove~ (loop) -> gain -> out~ 1 2, and the
playing level goes out as outport "level" (5 times a second), so the runner's
OSC shows whether a file is loaded and playing.
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
APP = {"major": 9, "minor": 0, "revision": 7, "architecture": "x64", "modernui": 1}


class Patch:
    def __init__(self):
        self.boxes, self.lines, self.n = [], [], 0

    def obj(self, text, x, y, ins, outs, outtype=None, w=None, **extra):
        self.n += 1
        bid = f"obj-{self.n}"
        b = {"id": bid, "maxclass": "newobj", "text": text, "numinlets": ins, "numoutlets": outs,
             "patching_rect": [x, y, w or max(40, 7 * len(text) + 12), 22.0]}
        if outs:
            b["outlettype"] = outtype or [""] * outs
        b.update(extra)
        self.boxes.append({"box": b})
        return bid

    def comment(self, text, x, y, w=400):
        self.n += 1
        self.boxes.append({"box": {"id": f"obj-{self.n}", "maxclass": "comment", "text": text,
                                   "numinlets": 1, "numoutlets": 0, "patching_rect": [x, y, w, 20.0]}})

    def link(self, a, ao, b, bi=0):
        self.lines.append({"patchline": {"source": [a, ao], "destination": [b, bi]}})


def param(p, name, default, lo, hi, x, y):
    return p.obj(f"param {name} {default} @min {lo} @max {hi}", x, y, 1, 2,
                 saved_attribute_attributes={"valueof": {"parameter_longname": name, "parameter_shortname": name,
                                                         "parameter_mmin": lo, "parameter_mmax": hi,
                                                         "parameter_type": 0}},
                 saved_object_attributes={"parameter_enable": 1})


def build():
    p = Patch()
    p.comment("buftest: is the sound of buffer~ slot_patte1 swappable on the Pi without re-export?", 20, 10, 600)
    buf = p.obj("buffer~ slot_patte1 1000 1", 20, 50, 1, 2, ["", "bang"])  # 1 s of silence until a file comes
    # A reader that always runs: a slow phasor scans the whole buffer (20 s per turn).
    ph = p.obj("phasor~ 0.05", 220, 50, 2, 1, ["signal"])
    rd = p.obj("wave~ slot_patte1", 220, 100, 3, 2, ["signal", "signal"])
    gain = param(p, "gain", 0.5, 0, 1, 420, 100)
    mul = p.obj("*~", 220, 150, 2, 1, ["signal"])
    # A quiet 1 kHz pip (-46 dB) proves the recording sees the output even if the buffer is empty.
    tone = p.obj("cycle~ 1000", 520, 150, 2, 1, ["signal"])
    tq = p.obj("*~ 0.005", 520, 180, 2, 1, ["signal"])
    o1 = p.obj("out~ 1", 220, 230, 1, 0)
    o2 = p.obj("out~ 2", 300, 230, 1, 0)
    p.link(ph, 0, rd, 0)
    p.link(rd, 0, mul, 0)
    p.link(gain, 0, mul, 1)
    for o in (o1, o2):
        p.link(mul, 0, o)
        p.link(tq, 0, o)
    p.link(tone, 0, tq)
    return {"patcher": {"fileversion": 1, "appversion": APP, "classnamespace": "rnbo",
                        "rect": [100.0, 100.0, 760.0, 360.0], "gridsize": [15.0, 15.0],
                        "title": "buftest2", "boxes": p.boxes, "lines": p.lines}}


def host():
    h = Patch()
    h.comment("buftest: open the rnbo~, then Export > Raspberry Pi (waynePi5).", 20, 10, 600)
    r = h.obj("rnbo~ @title buftest2 @dumpoutlet 1", 20, 50, 1, 4, ["signal", "signal", "list", ""], w=260,
              varname="rnbo_buftest2",
              patcher=build()["patcher"], rnboversion="1.4.3", rnboattrcache={},
              saved_object_attributes={"optimization": "O1", "parameter_enable": 1})
    d = h.obj("ezdac~", 20, 110, 2, 0)
    pr = h.obj("print rnbodump", 200, 110, 1, 0)
    h.link(r, 3, pr)
    h.link(r, 0, d, 0)
    h.link(r, 1, d, 1)
    dac = [b["box"] for b in h.boxes if b["box"]["id"] == d][0]
    dac["maxclass"] = "ezdac~"
    dac.pop("text")
    dac["patching_rect"] = [20.0, 110.0, 45.0, 45.0]
    return {"patcher": {"fileversion": 1, "appversion": APP, "classnamespace": "box",
                        "rect": [80.0, 80.0, 640.0, 300.0], "gridsize": [15.0, 15.0],
                        "boxes": h.boxes, "lines": h.lines}}


if __name__ == "__main__":
    for name, d in (("buftest2.rnbopat", build()), ("buftest2_pi.maxpat", host())):
        with open(os.path.join(HERE, name), "w") as f:
            json.dump(d, f, indent=1)
        print("wrote", name)
