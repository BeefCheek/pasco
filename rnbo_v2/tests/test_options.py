"""Installation choices: interaction presets, seamless loops, the bridge sending them."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import interactions  # noqa: E402

SETTINGS = os.path.join(HERE, "..", "settings.json")


class Interactions(unittest.TestCase):
    def test_base_is_all_off_and_complet_all_on(self):
        self.assertEqual(set(interactions.resolve("base").values()), {0.0})
        self.assertEqual(set(interactions.resolve("complet").values()), {1.0})

    def test_amounts_missing_are_off(self):
        a = interactions.resolve({"mirror": 0.5})
        self.assertEqual(a, {"interval": 0.0, "cross_filter": 0.0, "mirror": 0.5, "handover": 0.0})

    def test_bad_choices_are_refused(self):
        for bad in ("tout", {"mirroir": 1}, {"mirror": 2}, 3):
            with self.assertRaises(ValueError):
                interactions.resolve(bad)

    def test_settings_file_choices_are_valid(self):
        with open(SETTINGS) as f:
            raw = json.load(f)
        interactions.from_settings(raw)
        for name in raw["interaction_presets"]:
            interactions.resolve(name, raw["interaction_presets"])
        self.assertIn(raw["composition"], raw["compositions"])
        for comp in raw["compositions"].values():
            groups = sorted(l["group"] for l in comp["layers"] if l["role"] == "group")
            self.assertEqual(groups, [0, 1], "one group layer per patte")

    def test_params_have_patch_names(self):
        p = interactions.as_params(interactions.resolve("complet"))
        self.assertEqual(sorted(p), ["x_filter", "x_handover", "x_interval", "x_mirror"])


class BridgeSendsChoicesAtStartOnly(unittest.TestCase):
    def test_static_params_only_in_first_seconds(self):
        import bridge

        sent, strs = [], []

        class FakeOut:
            def __init__(self, *a):
                pass

            def send(self, params, now):
                sent.append((now, set(params)))

            def send_str(self, address, value):
                strs.append((address, value))

        rows = ((t / 60.0, [0] * 12) for t in range(int(6 * 60)))
        orig_out, orig_sim = bridge.OscOut, bridge.sim_rows
        bridge.OscOut = FakeOut
        bridge.sim_rows = lambda *a, **k: rows
        try:
            bridge.main(["--sim", "tour", "--interactions", "complet"])
        finally:
            bridge.OscOut, bridge.sim_rows = orig_out, orig_sim
        early = [k for t, k in sent if t < 2.9]
        late = [k for t, k in sent if t > 3.1]
        self.assertTrue(all("x_mirror" in k and "patte1_gain" in k for k in early))
        self.assertTrue(late and all("x_mirror" not in k for k in late))
        # Max (no OSCQuery): each slot's file goes out once, at start.
        self.assertEqual(sorted(a.rsplit("/", 1)[1] for a, _ in strs),
                         ["slot_accent", "slot_bed", "slot_patte1", "slot_patte2"])


try:
    import numpy as np
    import loops
except ImportError:  # numpy / soundfile missing: run with uv (see tools/loops.py)
    np = None


@unittest.skipIf(np is None, "needs numpy + soundfile")
class SeamlessLoops(unittest.TestCase):
    def test_wrap_point_has_no_step(self):
        sr = 1000
        rng = np.random.default_rng(1)
        x = np.cumsum(rng.standard_normal(20 * sr)) * 0.01  # a drifting signal: end far from start
        x[-sr:] += 5.0  # and a level jump at the end
        loop = loops.seamless(x, 2.0, sr)
        self.assertEqual(len(loop), len(x) - 2 * sr)
        typical = np.median(np.abs(np.diff(loop)))
        self.assertLess(abs(loop[0] - loop[-1]), 5 * typical)
        self.assertGreater(abs(x[0] - x[-1]), 50 * np.median(np.abs(np.diff(x))))

    def test_middle_is_untouched(self):
        x = np.arange(10000, dtype=float)
        loop = loops.seamless(x, 1.0, 1000)
        np.testing.assert_array_equal(loop[1000:], x[1000:9000])


if __name__ == "__main__":
    unittest.main()


class Compositions(unittest.TestCase):
    """Each composition fills the patch's four slots; changing it needs no re-export."""

    def setUp(self):
        import composition
        self.c = composition
        with open(SETTINGS) as f:
            self.s = json.load(f)

    def test_every_composition_fits_the_four_slots(self):
        for name in self.s["compositions"]:
            plan = self.c.slot_plan(self.s, name)
            self.assertEqual(set(plan["slots"]), set(self.c.SLOTS))
            self.assertIsNotNone(plan["slots"]["patte1"], name)
            self.assertIsNotNone(plan["slots"]["patte2"], name)

    def test_empty_slot_is_silent_and_not_loaded(self):
        plan = self.c.slot_plan(self.s, "pasco1")
        self.assertEqual(self.c.as_params(plan)["bed_gain"], 0.0)
        self.assertNotIn("slot_bed", self.c.data_refs(plan, "pasco_v2"))

    def test_files_are_the_loops_by_name(self):
        plan = self.c.slot_plan(self.s, "souffle")
        refs = self.c.data_refs(plan, "pasco_v2")
        self.assertTrue(refs["slot_bed"].startswith("pasco_v2/souffle/WAYNE-"))
        self.assertNotIn("TO COMBINE", refs["slot_bed"])  # sub-folders dropped, like tools/loops.py

    def test_gain_db_becomes_linear(self):
        p = self.c.as_params(self.c.slot_plan(self.s, "cristal"))
        db = -4 - self.s["headroom_db"]  # given back after the patch by eq/eq.txt
        self.assertAlmostEqual(p["bed_gain"], 10 ** (db / 20), places=3)

    def test_the_eq_gives_back_the_headroom(self):
        eq = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eq", "eq.txt")
        with open(eq) as f:
            gain = [float(l.split()[1]) for l in f if l.startswith("gain ")]
        self.assertEqual(gain, [self.s["headroom_db"]])

    def test_unknown_composition_is_refused(self):
        with self.assertRaises(ValueError):
            self.c.slot_plan(self.s, "nope")


class DataRefsKeeper(unittest.TestCase):
    def test_runner_shows_datafiles_by_name(self):
        import bridge
        self.assertTrue(bridge.DataRefs.same("a.wav", "pasco_v2/cristal/a.wav"))
        self.assertTrue(bridge.DataRefs.same("/abs/a.wav", "/abs/a.wav"))
        self.assertFalse(bridge.DataRefs.same("", "pasco_v2/cristal/a.wav"))
        self.assertFalse(bridge.DataRefs.same("b.wav", "pasco_v2/cristal/a.wav"))

    def test_without_oscquery_sends_once(self):
        import bridge
        sent = []

        class Out:
            def send_str(self, a, v):
                sent.append((a, v))

        k = bridge.DataRefs(Out(), {"slot_bed": "/x/bed.wav"}, "/rnbo/inst/0/data_refs")
        self.assertTrue(k.keep(0.0))
        self.assertFalse(k.keep(100.0))
        self.assertEqual(sent, [("/rnbo/inst/0/data_refs/slot_bed", "/x/bed.wav")])
