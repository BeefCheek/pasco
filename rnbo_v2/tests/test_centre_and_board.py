"""The 9-zone layout (4 per patte + centre), the MPR121 baseline and the calibration."""

import json
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))

import calibrate  # noqa: E402
from mpr121 import Baseline  # noqa: E402
from sim import Hand, frame, scenario_hands  # noqa: E402
from trajectory import Settings, Trajectory  # noqa: E402

with open(os.path.join(HERE, "..", "settings.json")) as f:
    TRAJ = json.load(f)["trajectory"]


def play(hands_at, seconds, rate=60.0):
    s = Settings(groups=[[0, 1, 2, 3], [5, 6, 7, 8]], centre=[4], ignored_zones=[9, 10, 11])
    tr, out = Trajectory(s), []
    for k in range(int(seconds * rate) + 1):
        t = k / rate
        out.append((t, tr.update(frame(hands_at(t), s.groups + [s.centre]), t)))
    return out


def at(series, t):
    return min(series, key=lambda p: abs(p[0] - t))[1]


class Centre(unittest.TestCase):
    def test_settings_have_nine_zones(self):
        s = Settings.from_dict(TRAJ)
        self.assertEqual([len(g) for g in s.groups], [4, 4])
        self.assertEqual(len(s.centre), 1)

    def test_wakes_both_pattes_and_the_accent(self):
        p = at(play(lambda t: scenario_hands("centre", t), 16), 4.0)
        self.assertGreater(p["g1_presence"], 0.5)
        self.assertEqual(p["g1_presence"], p["g2_presence"])
        self.assertGreater(p["together"], 0.9)
        self.assertEqual((p["mirror"], p["handover"], p["distance"]), (0, 0, 0))

    def test_centre_mix_is_set_by_the_settings(self):
        s = Settings(groups=[[0, 1, 2, 3], [5, 6, 7, 8]], centre=[4],
                     centre_level=0.5, centre_together=0.4)
        tr = Trajectory(s)
        for k in range(300):
            p = tr.update(frame(scenario_hands("centre", k / 60), s.groups + [s.centre]), k / 60)
        self.assertAlmostEqual(p["together"], 0.4, places=2)
        self.assertLess(p["g1_presence"], 0.5)

    def test_leaves_a_trace_then_silence(self):
        s = play(lambda t: scenario_hands("centre", t), 16)
        self.assertGreater(at(s, 6.5)["g1_tail"], 0.5)
        end = at(s, 16.0)
        for k in ("g1_presence", "g2_presence", "g1_tail", "g2_tail"):
            self.assertLess(end[k], 0.001, k)  # the patch's silence gate threshold

    def test_hand_on_a_patte_does_not_wake_the_other(self):
        p = at(play(lambda t: [Hand(0, 0.5, 0.8)], 4), 3.0)
        self.assertGreater(p["g1_presence"], 0.5)
        self.assertLess(p["g2_presence"], 0.05)
        self.assertLess(p["together"], 0.05)

    def test_weak_signal_stays_silent(self):
        # A loose wire seen on the sculpture: 31 counts, on and off, nobody there.
        s = Settings(groups=[[0, 1, 2, 3], [5, 6, 7, 8]], centre=[4])
        tr = Trajectory(s)
        for k in range(1200):
            raw = [0] * 12
            raw[5] = raw[4] = 31 if (k // 120) % 2 else 0
            p = tr.update(raw, k / 60)
            self.assertEqual((p["g1_presence"], p["g2_presence"], p["g2_tail"], p["together"]),
                             (0, 0, 0, 0))

    def test_curve_plays_light_touches_softly_and_rest_is_silent(self):
        s = Settings(groups=[[0, 1, 2, 3], [5, 6, 7, 8]], centre=[4], cap=[100.0] * 12,
                     deadband=[6.0] * 12, curve=2.0, centre_level=1.0)
        tr = Trajectory(s)
        light = firm = rest = None
        for k in range(600):
            raw = [3] * 12  # jitter at rest
            if 120 <= k < 240:
                raw[4] = 20  # a light touch: under any threshold
            if 360 <= k < 480:
                raw[4] = 90
            p = tr.update(raw, k / 60)
            light = p["g1_presence"] if k == 230 else light
            firm = p["g1_presence"] if k == 470 else firm
            rest = p["g1_presence"] if k == 100 else rest
        self.assertEqual(rest, 0)
        self.assertGreater(light, 0.01)
        self.assertLess(light, 0.1)
        self.assertGreater(firm, 0.5)

    def test_zone_in_two_places_is_refused(self):
        with self.assertRaises(ValueError):
            Settings.from_dict({"groups": [[0, 1], [2, 3]], "centre": [3]})


class BaselineDrift(unittest.TestCase):
    def feed(self, value_at, seconds, first=400.0, dt=0.05):
        b, t, out = Baseline([first]), 0.0, []
        while t < seconds:
            out.append(b.update([value_at(t)], t, dt)[0])
            t += dt
        return out

    def test_slow_drift_stays_silent(self):  # 20 counts over an hour
        self.assertLess(max(self.feed(lambda t: 400 - 20 * t / 3600, 3600)), 4)

    def test_hand_is_held_for_ten_minutes(self):  # a hand is never perfectly still
        out = self.feed(lambda t: 340.0 + 5 * math.sin(t / 3), 600)
        self.assertGreater(min(out[10:]), 50)

    def test_object_left_there_stops_sounding(self):
        out = self.feed(lambda t: 340.0 + 2 * (int(t * 20) % 3 - 1), 60)  # jitter of 4, as measured
        self.assertGreater(out[600], 50)
        self.assertLess(out[-1], 5)

    def test_hand_present_at_start_recovers(self):
        out = self.feed(lambda t: 340.0 if t < 5 else 400.0 if t < 25 else 340.0, 30, first=340.0)
        self.assertGreater(out[-1], 50)


class Calibration(unittest.TestCase):
    ORDER = [7, 2, 9, 4, 11, 3, 10, 5, 8]
    CLEAN = dict(TRAJ, ignored_zones=[0, 1, 2])

    def rows(self, order):
        out = []
        for k in range(int((3 + 3 * len(order)) * 50)):
            t = k / 50
            r = [k % 2] * 12
            j = int((t - 3) // 3)
            if t >= 3 and (t - 3) % 3 < 2:
                r[order[j]] = 60 + 10 * j
                if j:
                    r[order[j - 1]] = 12  # the neighbour feels it a little
            out.append((t, r))
        return out

    def test_finds_the_wiring_from_the_touch_order(self):
        res = calibrate.analyse(self.rows(self.ORDER))
        self.assertEqual(res["order"], self.ORDER)
        s = Settings.from_dict(calibrate.to_trajectory(res, self.CLEAN))
        self.assertEqual(s.groups, [[7, 2, 9, 4], [3, 10, 5, 8]])
        self.assertEqual((s.centre, s.ignored_zones), ([11], [0, 1, 6]))

    def test_a_muted_zone_is_skipped_and_keeps_its_place(self):
        t = dict(TRAJ, groups=[[8, 6, 3, 4], [11, 9, 5, 10]], centre=[7], ignored_zones=[0, 1, 2, 11])
        rows = self.rows([8, 6, 3, 4, 7, 9, 5, 10])
        for k, (_, r) in enumerate(rows):
            r[11] = 33 if (k // 60) % 2 else 0  # jumping by itself
        s = Settings.from_dict(calibrate.to_trajectory(calibrate.analyse(rows, [11]), t))
        self.assertEqual(s.groups, t["groups"])
        self.assertEqual((s.centre, s.ignored_zones), ([7], [0, 1, 2, 11]))

    def test_a_missing_zone_writes_nothing(self):
        with self.assertRaises(ValueError):
            calibrate.to_trajectory(calibrate.analyse(self.rows(self.ORDER[:8])), self.CLEAN)


if __name__ == "__main__":
    unittest.main()
