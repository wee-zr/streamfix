"""Simulate macOS device changes without touching the actual system selection."""

from unittest import TestCase
from unittest.mock import patch, MagicMock

import numpy as np
from streamfix_player.engine import Player
from streamfix_player.routing import OutputRoute


class RoutingTests(TestCase):
    def setUp(self):
        self.sd = MagicMock()
        self.sd.PortAudioError = RuntimeError
        self.sd._initialized = 1
        self.sd.query_devices.return_value = {"name": "Test output"}
        self.enterContextCompat(patch.dict("sys.modules", sounddevice=self.sd))
        self.enterContextCompat(
            patch("streamfix_player.routing.sys.platform", "darwin")
        )
        self.device = self.enterContextCompat(
            patch("streamfix_player.routing.default_output", return_value=9)
        )
        self.messages = []

    def enterContextCompat(self, item):
        result = item.start()
        self.addCleanup(item.stop)
        return result

    def make_route(self, device=None):
        self.player = Player(device)
        self.addCleanup(self.player.close)
        return OutputRoute(self.player, device, self.messages.append)

    def test_follow_and_preserve_buffer(self):
        route = self.make_route()
        x = np.ones((96000, 2), np.float32)
        self.player.write(x)
        self.device.return_value = 10
        route.poll()
        self.assertEqual(self.sd.OutputStream.call_count, 2)
        self.sd._terminate.assert_called_once()
        self.sd._initialize.assert_called_once()
        self.assertTrue(self.player.playing)
        self.assertTrue(self.player.fading_in)
        np.testing.assert_array_equal(x, self.player.q)
        route.next_check = 0
        route.poll()
        self.assertEqual(self.sd.OutputStream.call_count, 2)
        self.player.close()
        self.player.close()

    def test_explicit_device_stays_pinned(self):
        for device in ("AirPods", 2):
            route = self.make_route(device)
            self.device.return_value = 11
            route.poll()
            self.assertEqual(self.sd.OutputStream.call_args.kwargs["device"], device)
        self.device.assert_not_called()
        self.sd._terminate.assert_not_called()

    def test_missing_device_and_retry(self):
        route = self.make_route()
        self.device.return_value = None
        route.poll()
        self.assertIsNotNone(self.player.stream)
        self.device.return_value = 0
        route.next_check = 0
        route.poll()
        self.assertIsNone(self.player.stream)
        self.device.return_value = 9
        self.sd.OutputStream.side_effect = [
            RuntimeError("Still connecting"),
            MagicMock(),
        ]
        route.next_check = 0
        route.poll()
        self.assertTrue(route.waiting)
        route.next_check = 0
        route.poll()
        self.assertFalse(route.waiting)
        self.assertIsNotNone(self.player.stream)
        self.assertEqual(len([s for s in self.messages if "Warte" in s]), 1)
