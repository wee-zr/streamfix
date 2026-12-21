"""Regression tests for the short, step-dependent high-frequency correction."""

from unittest import TestCase
import numpy as np
from streamfix_player.cycles import _reduce_ringing, bridge
from streamfix_player.engine import CycleProcessor


class RefinementTests(TestCase):
    def test_no_step_is_bit_exact(self):
        x = np.random.default_rng(16).normal(0, 0.01, (960, 2))
        y = x.copy()
        _reduce_ringing(y, np.zeros(2))
        np.testing.assert_array_equal(x, y)

    def test_short_burst_over_tone(self):
        t = np.arange(960) - 480
        tone = 0.2 * np.sin(t * np.pi / 48)
        burst = (
            0.002
            * np.sin(2 * np.pi * t * 12500 / 48000)
            * np.exp(-0.5 * ((t - 55) / 55) ** 2)
        )
        x = (tone + burst)[:, None] * np.array([1.0, -0.7])
        _reduce_ringing(x, np.array([0.5, -0.35]))
        self.assertLess(np.linalg.norm(x[:, 0] - tone), 0.35 * np.linalg.norm(burst))
        np.testing.assert_allclose(x[:, 0] * (-0.7), x[:, 1], atol=1e-12)

    def test_isolated_click_not_replayed(self):
        pre = np.zeros((448, 2))
        post = pre.copy()
        post[90] = 0.35
        before = bridge(pre, post, refine=False)
        after = bridge(pre, post)
        self.assertGreater(abs(before).max(), 0.03)
        self.assertLess(abs(after).max(), 0.005)

    def test_sustained_hiss_preserved(self):
        x = np.random.default_rng(99).normal(0, 0.08, (960, 2))
        y = x.copy()
        _reduce_ringing(y, np.array([0.1, 0.1]))
        self.assertGreater(np.linalg.norm(y), 0.995 * np.linalg.norm(x))

    def test_v4_switch_survives_reset(self):
        p = CycleProcessor(refine=False)
        p.reset()
        self.assertFalse(p.sp.refine)
        self.assertTrue(CycleProcessor().sp.refine)
