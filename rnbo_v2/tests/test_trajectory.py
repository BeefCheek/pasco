"""Tests for the trajectory reader, driven by the fake hands of sim.py.

Run: python3 -m unittest discover -s rnbo_v2/tests  (from the repo root)
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bridge"))

from sim import Hand, frame, scenario_hands  # noqa: E402
from trajectory import STATES, Settings, Trajectory  # noqa: E402

RATE = 60.0  # frames per second, about the board's row rate


def run(scenario, seconds, settings=None):
    s = settings or Settings()
    tr = Trajectory(s)
    out = []
    n = int(seconds * RATE)
    for k in range(n + 1):
        t = k / RATE
        raw = frame(scenario_hands(scenario, t), s.groups)
        out.append((t, tr.update(raw, t)))
    return out


def at(series, t):
    return min(series, key=lambda p: abs(p[0] - t))[1]


class Approach(unittest.TestCase):
    def setUp(self):
        self.s = run("approach", 10)

    def test_presence_rises_then_falls(self):
        self.assertLess(at(self.s, 0.0)["g1_presence"], 0.05)
        self.assertGreater(at(self.s, 3.0)["g1_presence"], 0.6)
        self.assertLess(at(self.s, 8.0)["g1_presence"], 0.05)

    def test_approach_is_positive_coming_negative_leaving(self):
        self.assertGreater(at(self.s, 1.0)["g1_approach"], 0.2)
        self.assertLess(at(self.s, 5.5)["g1_approach"], -0.2)
        self.assertLess(abs(at(self.s, 4.0)["g1_approach"]), 0.1)

    def test_states_follow_the_gesture(self):
        self.assertEqual(STATES[int(at(self.s, 1.0)["g1_state"])], "approach")
        self.assertIn(STATES[int(at(self.s, 2.6)["g1_state"])], ("hover", "hold"))
        self.assertEqual(STATES[int(at(self.s, 6.5)["g1_state"])], "leave")

    def test_tail_starts_at_one_and_decays(self):
        leave = [p for t, p in self.s if p["g1_tail"] > 0]
        self.assertTrue(leave, "no tail after the hand left")
        self.assertAlmostEqual(max(p["g1_tail"] for p in leave), 1.0, places=1)
        self.assertLess(at(self.s, 10.0)["g1_tail"], 0.4)

    def test_other_group_stays_silent(self):
        self.assertTrue(all(p["g2_presence"] < 0.05 for _, p in self.s))
        self.assertTrue(all(p["g2_state"] == 0 for _, p in self.s))


class Hold(unittest.TestCase):
    def test_still_grows_while_hovering_and_state_is_hold(self):
        s = run("hold", 7)
        self.assertGreater(at(s, 4.5)["g2_still"], 0.9)
        self.assertEqual(STATES[int(at(s, 4.5)["g2_state"])], "hold")
        self.assertLess(at(s, 0.5)["g2_still"], 0.3)

    def test_flat_hand_has_wide_spread(self):
        s = run("hold", 7)
        self.assertGreater(at(s, 4.0)["g2_spread"], 0.4)


class Sweep(unittest.TestCase):
    def setUp(self):
        self.s = run("sweep", 8)

    def test_position_travels_across_the_group(self):
        pos = [p["g1_position"] for t, p in self.s if 1.5 < t < 6.5]
        self.assertLess(min(pos), 0.2)
        self.assertGreater(max(pos), 0.8)

    def test_sweep_is_detected(self):
        self.assertGreater(max(p["g1_sweep"] for t, p in self.s if 1.5 < t < 6.5), 0.3)
        states = {STATES[int(p["g1_state"])] for t, p in self.s if 1.5 < t < 6.5}
        self.assertIn("sweep", states)

    def test_one_finger_has_narrow_spread(self):
        self.assertLess(at(self.s, 3.0)["g1_spread"], 0.35)


class TwoHands(unittest.TestCase):
    def setUp(self):
        self.s = run("two", 9)

    def test_first_group_keeps_the_lead(self):
        self.assertEqual(at(self.s, 1.0)["g1_lead"], 1.0)
        self.assertEqual(at(self.s, 4.0)["g1_lead"], 1.0)
        self.assertEqual(at(self.s, 4.0)["g2_lead"], 0.0)

    def test_together_rises_with_two_hands(self):
        self.assertLess(at(self.s, 1.0)["together"], 0.1)
        self.assertGreater(at(self.s, 5.0)["together"], 0.9)


class BetweenPattes(unittest.TestCase):
    def setUp(self):
        self.duo = run("duo", 14)
        self.pas = run("pass", 11)

    def test_same_zone_builds_mirror(self):
        p = at(self.duo, 4.5)
        self.assertLess(p["distance"], 0.1)
        self.assertGreater(p["mirror"], 0.9)

    def test_hands_apart_give_distance_and_drop_mirror(self):
        p = at(self.duo, 7.8)
        self.assertGreater(p["distance"], 0.6)
        self.assertEqual(p["mirror"], 0.0)

    def test_no_handover_when_both_hands_stay(self):
        self.assertTrue(all(p["handover"] == 0.0 for _, p in self.duo))

    def test_handover_from_one_patte_to_the_other_and_back(self):
        to2 = [t for t, p in self.pas if p["handover_to"] == 2.0 and p["handover"] > 0.95]
        to1 = [t for t, p in self.pas if p["handover_to"] == 1.0 and p["handover"] > 0.95]
        self.assertTrue(to2 and 2.9 < to2[0] < 3.6, to2[:1])
        self.assertTrue(to1 and 6.4 < to1[0] < 7.1, to1[:1])

    def test_no_handover_after_a_long_gap(self):
        s = Settings()
        tr = Trajectory(s)
        p = {}
        for k in range(int(8 * RATE)):
            t = k / RATE
            hands = [Hand(0, 0.5, 0.8)] if t < 2 else [Hand(1, 0.5, 0.8)] if t > 4 else []
            p = tr.update(frame(hands, s.groups), t)
        self.assertEqual(p["handover"], 0.0)


class Idle(unittest.TestCase):
    def test_idle_is_one_at_start_zero_with_a_hand_then_grows(self):
        s = Settings(idle_full_s=5.0)
        tr = Trajectory(s)
        self.assertEqual(tr.update([0] * 12, 0.0)["idle"], 1.0)
        near = frame([Hand(0, 0.5, 0.8)], s.groups)
        tr.update(near, 0.1)
        p = tr.update(near, 0.2)
        self.assertEqual(p["idle"], 0.0)
        t = 0.2
        while t < 3.0:  # leave for a while
            t += 1 / RATE
            p = tr.update([0] * 12, t)
        self.assertGreater(p["idle"], 0.4)
        self.assertLess(p["idle"], 0.7)


class Robustness(unittest.TestCase):
    def test_ignored_zones_read_zero(self):
        s = Settings(ignored_zones=[3])
        tr = Trajectory(s)
        self.assertEqual(tr.normalize([250] * 12)[3], 0.0)

    def test_negative_and_missing_values_are_zero(self):
        tr = Trajectory()
        n = tr.normalize([-300] * 5)
        self.assertEqual(n, [0.0] * 12)

    def test_bad_settings_are_refused(self):
        with self.assertRaises(ValueError):
            Settings.from_dict({"cap": [250.0] * 5})
        with self.assertRaises(ValueError):
            Settings.from_dict({"groups": [[0, 12]]})


if __name__ == "__main__":
    unittest.main()
