"""
mpr121.py — the 12 electrodes of an MPR121 read as proximity rows for the bridge.

    python3 bridge.py --mpr121 --pi          # bus 1, address 0x5A
    python3 mpr121.py                        # print the rows, to check the wiring

Talks to /dev/i2c-<bus> directly (no library). The chip runs with its own
baseline tracking off, so a hand held still does not fade away; the bridge
takes its baseline from the first second (nobody near at start) and gives,
per electrode, how far the reading dropped below it: 0 = nobody, larger =
closer. Those rows go through the same trajectory reader as the multirémine
(settings.json "cap" and "deadband" set the scale).

Needs the i2c-dev module (sudo modprobe i2c-dev, or i2c-dev in /etc/modules).
"""

from __future__ import annotations

import fcntl
import os
import time

I2C_SLAVE = 0x0703


class MPR121:
    def __init__(self, bus: int = 1, address: int = 0x5A):
        self.fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, address)
        self._setup()

    def _w(self, reg: int, val: int):
        os.write(self.fd, bytes([reg, val & 0xFF]))

    def _r(self, reg: int, n: int) -> bytes:
        os.write(self.fd, bytes([reg]))
        return os.read(self.fd, n)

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
        self._w(0x5C, 0x10)          # 16 uA charge current
        self._w(0x5D, 0x20)          # 0.5 us charge time, 1 ms sample interval
        self._w(0x5E, 0x0C)          # run: 12 electrodes, baseline tracking off

    def filtered(self) -> list[int]:
        b = self._r(0x04, 24)
        return [b[2 * i] | ((b[2 * i + 1] & 0x03) << 8) for i in range(12)]

    def close(self):
        os.close(self.fd)


def mpr121_rows(num_zones: int, bus: int = 1, address: int = 0x5A, rate: float = 60.0,
                settle_s: float = 1.0):
    """Yields (time, row): per electrode, baseline minus filtered data (>= 0)."""
    dev = MPR121(bus, address)
    try:
        time.sleep(0.1)
        samples = []
        t_end = time.monotonic() + settle_s
        while time.monotonic() < t_end:
            samples.append(dev.filtered())
            time.sleep(1.0 / rate)
        base = [sum(s[i] for s in samples) / len(samples) for i in range(12)]
        while True:
            f = dev.filtered()
            row = [max(0, int(round(base[i] - f[i]))) for i in range(num_zones)]
            yield time.monotonic(), row
            time.sleep(1.0 / rate)
    finally:
        dev.close()


if __name__ == "__main__":
    for _, r in mpr121_rows(12):
        print(" ".join(f"{v:4d}" for v in r), flush=True)
