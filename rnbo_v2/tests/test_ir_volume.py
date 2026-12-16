"""The IR remote's volume: steps, limits, mute, memory, and reading key events."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))

import ir_volume as ir  # noqa: E402


class Remote(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "volume.json")
        self.v = ir.Volume(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_starts_as_mixed_and_never_goes_above(self):
        self.assertEqual(self.v.target(), 1.0)
        self.v.key(ir.UP)
        self.assertEqual(self.v.target(), 1.0)

    def test_steps_and_lowest(self):
        self.v.key(ir.DOWN)
        self.assertAlmostEqual(self.v.target(), 10 ** (-2 / 20))
        for _ in range(50):
            self.v.key(ir.DOWN)
        self.assertEqual(self.v.db, ir.MIN_DB)

    def test_mute_comes_back_to_the_same_volume(self):
        self.v.key(ir.DOWN)
        self.v.key(ir.MUTE)
        self.assertEqual(self.v.target(), 0.0)
        self.v.key(ir.MUTE)
        self.assertEqual(self.v.db, -2.0)
        self.assertGreater(self.v.target(), 0.7)

    def test_volume_survives_a_restart_mute_does_not(self):
        self.v.key(ir.DOWN)
        self.v.key(ir.MUTE)
        self.v.save()
        again = ir.Volume(self.path)
        self.assertEqual((again.db, again.muted), (-2.0, False))

    def test_broken_file_gives_the_default(self):
        with open(self.path, "w") as f:
            f.write("{")
        self.assertEqual(ir.Volume(self.path).db, 0.0)

    def test_glide_reaches_exact_silence_without_a_jump(self):
        self.v.glide()
        self.v.key(ir.MUTE)
        values = [self.v.glide() for _ in range(30)]
        self.assertGreater(values[0], 0.5)
        self.assertEqual(values[-1], 0.0)

    def test_reads_presses_only(self):
        r, w = os.pipe()
        for code, value in ((ir.UP, 1), (ir.UP, 0), (ir.MUTE, 1)):
            os.write(w, ir.EVENT.pack(0, 0, ir.EV_KEY, code, value) + ir.EVENT.pack(0, 0, 0, 0, 0))
        self.assertEqual(ir.keys(r), [ir.UP, ir.MUTE])
        os.close(r)
        os.close(w)


if __name__ == "__main__":
    unittest.main()
