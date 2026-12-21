"""Reproducible stream tests. No network, external recordings or audio device."""

import unittest
from unittest.mock import patch

import numpy as np

from streamfix_player.cycles import Cycles, LOOK, SPAN, EDGE, bridge, evidence
from streamfix_player.engine import CycleProcessor
from streamfix_player.restore import bridge as previous_bridge


def damaged():
    rng = np.random.default_rng(42)
    # Pad the first half-frame to put the first seam at sample 480.
    audio = rng.normal(0, 0.04, (SPAN * 14, 2))
    t = np.arange(len(audio)) / 48000
    audio += 0.27 * np.stack(
        [np.sin(2 * np.pi * 191 * t), np.sin(2 * np.pi * 257 * t)], 1
    )
    out = []
    pos = 0
    for repeat in (3, 4, 2, 4, 3, 2, 3, 5, 4, 3, 2, 3):
        for i in range(8):
            out.append(audio[pos : pos + 960])
            pos += 512 if i == repeat else 1024
    return np.vstack(out)[480:].astype("f")


class CycleTests(unittest.TestCase):
    def test_artificial_overlap(self):
        x = damaged()[:SPAN].reshape(8, 960, 2)
        r = evidence(x)
        self.assertEqual(r.argmax(), 3)
        self.assertGreater(r[3], 0.99)

    def test_chunking_and_duration(self):
        x = damaged()

        def process(size):
            sp = Cycles()
            frames = []
            for j in range(0, len(x), size):
                frames.append(sp.push(x[j : j + size], 481, True))
                self.assertLessEqual(len(sp.buf), 4 * SPAN + LOOK)
            frames.append(sp.push(x[:0], 481, True, final=True))
            self.assertGreaterEqual(sp.n_repeat, 9)
            self.assertEqual(sp.n_gap, sp.n_repeat * 7)
            y = np.vstack(frames)
            self.assertEqual(x.shape, y.shape)
            self.assertTrue(np.isfinite(y).all())
            self.assertFalse(np.array_equal(x, y))
            return y

        np.testing.assert_allclose(process(701), process(len(x)), atol=1e-8)

    def test_phase_and_bypass_preserve_clean_samples(self):
        sp = Cycles()
        x = np.random.default_rng(14).normal(0, 0.01, (99999, 2))
        y = [
            sp.push(x[:24000], 1, True),
            sp.push(x[24000:55000], 940, True),
            sp.push(x[55000:80000], None, False),
            sp.push(x[80000:], 45, True),
            sp.push(x[:0], None, False),
        ]
        np.testing.assert_array_equal(np.vstack(y), x)
        self.assertEqual(sp.n_gap, 0)

    def test_stereo_and_numerical_fallback(self):
        x = damaged().astype(float)
        x[:, 1] = 0
        y = bridge(x[:448], x[512:960])
        self.assertEqual(y.shape, (64 + 2 * EDGE, 2))
        self.assertGreater(y[:, 0].std(), 0.001)
        np.testing.assert_array_equal(y[:, 1], 0)
        with patch(
            "streamfix_player.cycles.cho_factor", side_effect=np.linalg.LinAlgError
        ):
            z = bridge(x[:448], x[512:960])
            self.assertTrue(np.isfinite(z).all())
            self.assertEqual(z.shape, y.shape)

    def test_search_toggle_and_reset(self):
        p = CycleProcessor()
        x = np.zeros((34000, 2), dtype="f")
        y = p.push(x)
        p.enabled = False
        z = p.push(x[:80])
        self.assertEqual(len(y) + len(z), len(x) + 80)
        self.assertEqual(len(p.finish()), 0)
        p.reset()
        np.testing.assert_array_equal(p.push(damaged()), damaged())
        p.enabled = True
        p.push(x[:55])
        self.assertEqual(len(p.finish()), 55)
        self.assertEqual(len(p.finish()), 0)

    def test_unsure_group_needs_real_jumps_and_quiet_join(self):
        sp = Cycles()
        rng = np.random.default_rng(7)
        x = rng.normal(0, 0.01, (SPAN, 2))
        sp.buf = x.copy()
        np.testing.assert_array_equal(sp._group(0), x)
        frames = x.reshape(8, 960, 2)
        frames[:6, 480:, :] += 0.1
        frames[6:] = 0
        sp.buf = x.copy()
        y = sp._group(0)
        self.assertEqual(len(y), SPAN)
        self.assertEqual(sp.n_join, 1)
        self.assertTrue(np.isfinite(y).all())

    def test_known_gap_in_changing_pitch(self):
        t = np.arange(960) / 48000
        losses = []
        for fn, edge in ((previous_bridge, 16), (bridge, EDGE)):
            errors = []
            for freq in range(90, 330, 10):
                phase = 2 * np.pi * (freq * t + 350 * t**2)
                x = sum(np.sin(h * phase) / h for h in range(1, 8))[:, None] * 0.2
                y = fn(x[:448], x[512:])
                errors.extend((y[edge:-edge] - x[448:512]) ** 2)
            losses.append(np.mean(errors))
        self.assertLess(losses[1], losses[0])


if __name__ == "__main__":
    unittest.main()
