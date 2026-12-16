"""
ir_volume.py — the IR remote sets the sculpture's volume (pasco-v2-ir service).

The receiver board (ir/) is a USB keyboard that sends volume up / down / mute.
Here they move the patch's `master`, which every exported version has, so the
remote needs no new export from Max. 2 dB a press, from -40 dB to 0 dB (0 dB =
the mix as it is set; above it the output could clip).

The volume is kept over a restart (~/pasco_v2/volume.json); mute is not, so a
sculpture switched off while muted does not come back silent. Sent again every
2 s, in case RNBO restarted. The board can be plugged in at any time.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import select
import struct
import sys
import time

from bridge import OscOut

DEVICES = ("*Leonardo*event*", "*Pro_Micro*event*")
STATE = os.path.expanduser("~/pasco_v2/volume.json")
STEP_DB, MIN_DB, MAX_DB = 2.0, -40.0, 0.0
EVENT = struct.Struct("@llHHi")      # struct input_event
EV_KEY, MUTE, DOWN, UP = 1, 113, 114, 115
EVIOCGRAB = 0x40044590


class Volume:
    def __init__(self, path: str = STATE):
        self.path, self.db, self.muted, self.now = path, MAX_DB, False, None
        try:
            with open(path) as f:
                self.db = min(MAX_DB, max(MIN_DB, float(json.load(f)["db"])))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def key(self, code: int) -> bool:
        """Apply a key; True if it was one of ours. Volume keys also unmute."""
        if code == MUTE:
            self.muted = not self.muted
            return True
        if code not in (UP, DOWN):
            return False
        self.muted = False
        self.db = min(MAX_DB, max(MIN_DB, self.db + (STEP_DB if code == UP else -STEP_DB)))
        return True

    def save(self):
        tmp = self.path + ".tmp"  # replaced in one go: a power cut cannot leave half a file
        with open(tmp, "w") as f:
            json.dump({"db": self.db}, f)
        os.replace(tmp, self.path)

    def target(self) -> float:
        return 0.0 if self.muted else 10 ** (self.db / 20)

    def glide(self) -> float:
        """The next value to send: about 100 ms to get there, so no click."""
        t = self.target()
        self.now = t if self.now is None or abs(t - self.now) < 0.002 else self.now + 0.3 * (t - self.now)
        return self.now


def open_boards() -> list[int]:
    fds = []
    for path in {p for d in DEVICES for p in glob.glob("/dev/input/by-id/" + d)}:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            fcntl.ioctl(fd, EVIOCGRAB, 1)  # ours only: not the Pi's own volume
            fds.append(fd)
        except OSError as e:
            print(f"ir: {path}: {e}", file=sys.stderr, flush=True)
    return fds


def keys(fd: int) -> list[int]:
    data = os.read(fd, EVENT.size * 64)
    return [c for _, _, t, c, v in EVENT.iter_unpack(data) if t == EV_KEY and v == 1]


def main():
    vol, out = Volume(), OscOut("127.0.0.1", 1234, "/rnbo/inst/0/params")
    fds, next_look, next_send, unsaved = [], 0.0, 0.0, None
    print(f"ir: volume {vol.db:+.0f} dB", flush=True)
    while True:
        now = time.monotonic()
        if not fds and now >= next_look:
            next_look = now + 3
            fds = open_boards()
            if fds:
                print("ir: receiver connected", flush=True)
        moving = vol.now != vol.target()
        if moving or now >= next_send:
            next_send = now + 2
            out.last.clear()
            out.send({"master": vol.glide()}, now)
        if unsaved is not None and now > unsaved:  # 2 s after the last press
            unsaved = None
            vol.save()
        for fd in select.select(fds, [], [], 0.01 if moving else 0.2)[0]:
            try:
                for code in keys(fd):
                    if vol.key(code):
                        unsaved = time.monotonic() + 2
                        print("ir: mute" if vol.muted else f"ir: {vol.db:+.0f} dB", flush=True)
            except OSError:  # unplugged
                print("ir: receiver gone", flush=True)
                for f in fds:
                    os.close(f)
                fds = []
                break


if __name__ == "__main__":
    main()
