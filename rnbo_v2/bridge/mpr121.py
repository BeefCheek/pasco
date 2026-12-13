"""
mpr121.py — the 12 electrodes of an MPR121 read as proximity rows for the bridge.

    python3 bridge.py --mpr121 --pi          # bus 1, address 0x5A
    python3 mpr121.py                        # print the rows, to check the wiring

Talks to /dev/i2c-<bus> directly (no library). The chip's own
baseline tracking is off and unused. The bridge keeps its own (class Baseline):
taken in the first second, then following slow drift (heat, humidity) so the
sculpture neither goes deaf nor plays alone after days. A row gives, per
electrode, how far the reading dropped below the baseline: 0 = nobody, larger
= closer. Those rows go through the same trajectory reader as the multirémine
(settings.json "cap" and "deadband" set the scale).

Needs the i2c-dev module (sudo modprobe i2c-dev, or i2c-dev in /etc/modules).
"""

from __future__ import annotations

import ctypes
import fcntl
import os
import sys
import time

I2C_SLAVE = 0x0703


I2C_RDWR = 0x0707
I2C_M_RD = 0x0001


class _Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16),
                ("len", ctypes.c_uint16), ("buf", ctypes.c_void_p)]


class _Rdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.c_void_p), ("nmsgs", ctypes.c_uint32)]


class MPR121:
    def __init__(self, bus: int = 1, address: int = 0x5A):
        self.address = address
        self.fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, address)
        self._setup()

    def _w(self, reg: int, val: int):
        os.write(self.fd, bytes([reg, val & 0xFF]))

    def _r(self, reg, n):
        # One combined transfer (write, repeated start, read). With a stop between
        # the two, the MPR121 forgets the register and answers from 0x00.
        out, buf = ctypes.create_string_buffer(bytes([reg]), 1), ctypes.create_string_buffer(n)
        msgs = (_Msg * 2)(_Msg(self.address, 0, 1, ctypes.addressof(out)),
                          _Msg(self.address, I2C_M_RD, n, ctypes.addressof(buf)))
        fcntl.ioctl(self.fd, I2C_RDWR, _Rdwr(ctypes.addressof(msgs), 2))
        return buf.raw

    def _setup(self):
        self._w(0x80, 0x63)          # soft reset
        time.sleep(0.01)
        self._w(0x5E, 0x00)          # stop mode, to configure
        # Touch / release thresholds (unused here, the bridge reads the raw data).
        for e in range(12):
            self._w(0x41 + 2 * e, 12)
            self._w(0x42 + 2 * e, 6)
        # Baseline filter: slowest rising, no falling adjustment, so a near
        # hand is not absorbed into the chip's own baseline.
        for reg, val in ((0x2B, 0x01), (0x2C, 0x01), (0x2D, 0x00), (0x2E, 0x00),
                         (0x2F, 0x00), (0x30, 0x00), (0x31, 0x00), (0x32, 0x00)):
            self._w(reg, val)
        self._w(0x5B, 0x00)          # debounce
        # Average over 20 ms, one mains cycle: the 50 Hz hum picked up by the zones
        # cancels (jitter at rest: 3 counts instead of 38).
        self._w(0x5C, 0x90)          # 18 fast samples, 16 uA until auto-configured
        self._w(0x5D, 0x31)          # then 10 samples, 2 ms apart
        # Auto-configuration, once, when it starts: each electrode gets the charge
        # current and time that bring its reading to about 70 % of the range,
        # whatever its size and wire length. Limits for a 3.3 V supply.
        self._w(0x7D, 0xC9)          # upper limit
        self._w(0x7E, 0x83)          # lower limit
        self._w(0x7F, 0xB5)          # target
        self._w(0x7B, 0x89)          # on, never redone while running (it would jump)
        self._w(0x5E, 0x4C)          # run: 12 electrodes, baseline tracking off

    def filtered(self) -> list[int]:
        b = self._r(0x04, 24)
        return [b[2 * i] | ((b[2 * i + 1] & 0x03) << 8) for i in range(12)]

    def close(self):
        os.close(self.fd)


class Baseline:
    """The reading of each electrode with nobody near.

    - reading above it (nobody can do that): follow within about 2 s, e.g. a
      hand was already there at start;
    - reading just below it (under `quiet`): drift, follow over a minute;
    - further below: a hand, hold. But if it has not moved by more than
      `stuck_range` for `stuck_s`, it is not a hand (an object left there, a
      wire that moved): take it as the new normal, so the sound stops.
    """

    def __init__(self, first: list[float], quiet: float = 4.0, up_s: float = 2.0,
                 drift_s: float = 60.0, stuck_s: float = 45.0, stuck_range: float = 6.0):
        self.base = [float(v) for v in first]
        self.quiet, self.up_s, self.drift_s = quiet, up_s, drift_s
        self.stuck_s, self.stuck_range = stuck_s, stuck_range
        n = len(first)
        self._lo, self._hi, self._since = [0.0] * n, [0.0] * n, [None] * n

    def update(self, reading: list[float], t: float, dt: float) -> list[float]:
        out = []
        for i, v in enumerate(reading):
            d = self.base[i] - v
            if d < self.quiet:
                self._since[i] = None
                tau = self.up_s if d < 0 else self.drift_s
                self.base[i] -= d * min(dt / tau, 1.0)
            else:
                lo, hi = min(self._lo[i], v), max(self._hi[i], v)
                if self._since[i] is None or hi - lo > self.stuck_range:
                    self._since[i], lo, hi = t, v, v
                elif t - self._since[i] > self.stuck_s:
                    self.base[i], self._since[i] = float(v), None
                self._lo[i], self._hi[i] = lo, hi
            out.append(max(0.0, self.base[i] - v))
        return out


def chip_ok(dev) -> bool:
    """The chip still runs as set up. After a power glitch or a static shock it
    can reset itself: stopped, every reading 0, which would read as hands on
    every zone at once."""
    return (dev._r(0x5E, 1)[0] & 0x0F) == 0x0C


def mpr121_rows(num_zones: int, bus: int = 1, address: int = 0x5A, rate: float = 60.0,
                settle_s: float = 1.0, dev=None, check_s: float = 0.5,
                clock=time.monotonic, sleep=time.sleep):
    """Yields (time, row): per electrode, baseline minus filtered data (>= 0).

    Checks the chip every check_s; if it has reset, sets it up again and takes a
    new baseline, giving rows of 0 (nobody) meanwhile, so it never plays alone."""
    dev = dev or MPR121(bus, address)
    zeros = [0] * num_zones

    def settle():
        sleep(0.1)
        samples, t_end = [], clock() + settle_s
        while clock() < t_end:
            samples.append(dev.filtered())
            sleep(1.0 / rate)
        return Baseline([sum(s[i] for s in samples) / len(samples) for i in range(12)])

    try:
        base = settle()
        last = next_check = clock()
        while True:
            now = clock()
            f = dev.filtered()
            # A running chip never reads 0 (rest is about 700): check at once then,
            # before such a row can play; otherwise every check_s.
            if now >= next_check or min(f) == 0:
                next_check = now + check_s
                if not chip_ok(dev):
                    print("mpr121: the chip reset itself: setting it up again", file=sys.stderr, flush=True)
                    yield now, zeros
                    dev._setup()
                    base = settle()
                    last = clock()
                    yield last, zeros
                    continue
            row = base.update(f, now, now - last)
            last = now
            yield now, [int(round(v)) for v in row[:num_zones]]
            sleep(1.0 / rate)
    finally:
        dev.close()

if __name__ == "__main__":
    for _, r in mpr121_rows(12):
        print(" ".join(f"{v:4d}" for v in r), flush=True)
