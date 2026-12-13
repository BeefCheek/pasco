"""Safeguards against a sound that stays on: the sensor chip resetting itself,
and the bridge freezing (systemd watchdog)."""

import os
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))

import bridge  # noqa: E402
from mpr121 import mpr121_rows  # noqa: E402


class FakeChip:
    """Rest at 700 on every electrode; a hand on electrode 3 between 2 and 3 s;
    at 5 s the chip resets itself (stopped, all readings 0) until set up again."""

    def __init__(self, clock):
        self.clock, self.running, self.setups = clock, True, 0

    def _r(self, reg, n):
        return bytes([0x4C if self.running else 0x00])

    def _setup(self):
        self.setups += 1
        self.running = True

    def filtered(self):
        t = self.clock()
        if 5.0 <= t and self.setups == 0:
            self.running = False
        if not self.running:
            return [0] * 12
        v = [700] * 12
        if 2.0 <= t < 3.0:
            v[3] = 560
        return v

    def close(self):
        pass


class ChipReset(unittest.TestCase):
    def test_reset_never_plays_and_reading_comes_back(self):
        t = [0.0]
        clock = lambda: t[0]  # noqa: E731

        def sleep(s):
            t[0] += s

        chip = FakeChip(clock)
        rows = mpr121_rows(12, dev=chip, clock=clock, sleep=sleep, rate=50.0)
        seen = []
        for now, row in rows:
            seen.append((now, max(row), row[3]))
            if now > 9.0:
                break
        self.assertEqual(chip.setups, 1)
        self.assertGreater(max(m for now, m, _ in seen if 2.2 < now < 2.8), 100)  # the hand
        after = [m for now, m, _ in seen if now >= 5.0]
        self.assertLess(max(after), 5, "a reset chip must not read as hands")
        self.assertEqual(max(m for now, m, _ in seen if 8.0 < now), 0)


class Watchdog(unittest.TestCase):
    def test_tells_systemd_ready_then_alive(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notify")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            srv.bind(path)
            srv.settimeout(1)
            os.environ["NOTIFY_SOCKET"] = path
            try:
                dog = bridge.Watchdog(every=2.0)
                dog.notify("READY=1")
                for now in (0.0, 0.5, 1.0, 2.1, 3.0, 4.2):
                    dog.alive(now)
                got = []
                srv.setblocking(False)
                while True:
                    try:
                        got.append(srv.recv(64).decode())
                    except BlockingIOError:
                        break
            finally:
                del os.environ["NOTIFY_SOCKET"]
                srv.close()
        self.assertEqual(got, ["READY=1", "WATCHDOG=1", "WATCHDOG=1", "WATCHDOG=1"])

    def test_silent_outside_systemd(self):
        os.environ.pop("NOTIFY_SOCKET", None)
        dog = bridge.Watchdog()
        dog.notify("READY=1")
        dog.alive(0.0)  # nothing to send to, no error


if __name__ == "__main__":
    unittest.main()
