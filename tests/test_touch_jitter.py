import io
from pathlib import Path
import random
import statistics
import unittest
from unittest.mock import Mock, patch

import numpy as np

from autoclash.device.adb_device import BASE_SIZE, AdbDevice
from autoclash.device.touch_client import TouchClient, build_touch_jar
from autoclash.device.jitter import (
    VALID_DISTRIBUTIONS,
    jitter_int,
    jitter_point,
    jitter_value,
    sleep_jitter,
)
from autoclash.workflows import upgrade_wall


class FakeTouchProc:
    """In-memory mock for the persistent `Touch --daemon` subprocess."""

    def __init__(self, responses):
        self._responses = iter(responses)
        self.commands = []
        self._closed = False
        self.stdin = self
        self.stdout = self
        self.stderr = io.StringIO('')

    def poll(self):
        return 0 if self._closed else None

    def write(self, text):
        if self._closed:
            raise BrokenPipeError('daemon closed')
        self.commands.append(text.strip())
        if text.strip() == 'quit':
            self._closed = True
        return len(text)

    def flush(self):
        if self._closed and (not self.commands or self.commands[-1] != 'quit'):
            raise BrokenPipeError('daemon closed')

    def readline(self):
        try:
            line = next(self._responses)
        except StopIteration:
            self._closed = True
            return ''
        if line == '':
            self._closed = True
        return line

    def wait(self, timeout=None):
        self._closed = True
        return 0

    def terminate(self):
        self._closed = True

    def kill(self):
        self._closed = True

    def close(self):
        self._closed = True


class JitterDistributionTest(unittest.TestCase):
    def test_valid_distributions_include_skewed(self):
        self.assertEqual(VALID_DISTRIBUTIONS, ('uniform', 'gauss', 'skewed'))

    def test_jitter_point_defaults_to_elliptical_gauss(self):
        rng = random.Random(42)
        cx, cy = 800, 450
        dx, dy = 40, 20
        points = [jitter_point((cx, cy), (dx, dy), rng=rng) for _ in range(1500)]
        # Every sampled point should remain within the ellipse (allowing <= 1px rounding margin).
        for x, y in points:
            norm = ((x - cx) / (dx + 1.0)) ** 2 + ((y - cy) / (dy + 1.0)) ** 2
            self.assertLessEqual(norm, 1.02)
        # Center-weighted: more points in inner half-ellipse than outer ring.
        inner = sum(1 for x, y in points if ((x - cx) / dx) ** 2 + ((y - cy) / dy) ** 2 <= 0.25)
        self.assertGreater(inner / len(points), 0.45)

    def test_jitter_point_clamps_to_bounds_and_supports_single_axis(self):
        rng = random.Random(7)
        for _ in range(200):
            x, y = jitter_point((2, 2), (20, 20), bounds=(1600, 900), rng=rng)
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            x2, y2 = jitter_point((100, 200), (0, 10), rng=rng)
            self.assertEqual(x2, 100)
            self.assertTrue(190 <= y2 <= 210)

    def test_skewed_jitter_preserves_lower_bound_and_mean(self):
        rng = random.Random(123)
        samples = [jitter_value(0.50, 0.12, distribution='skewed', rng=rng) for _ in range(4000)]
        self.assertGreaterEqual(min(samples), 0.38 - 1e-9)
        self.assertLessEqual(max(samples), 0.50 + 0.12 * 1.5 + 1e-9)
        # Right tail exceeds symmetric center + spread while mean stays close to center.
        self.assertGreater(max(samples), 0.62)
        self.assertAlmostEqual(statistics.mean(samples), 0.50, delta=0.015)

    def test_jitter_int_respects_bounds(self):
        rng = random.Random(99)
        values = [jitter_int(450, 50, min_value=50, max_value=10000, rng=rng) for _ in range(500)]
        self.assertTrue(all(400 <= v <= 500 for v in values))
        self.assertGreater(len(set(values)), 20)

    def test_sleep_jitter_occasional_micro_pause_and_overrides(self):
        rng = random.Random(2026)
        with patch('autoclash.device.jitter.time.sleep') as mock_sleep:
            # Forced micro-pause when pause_prob=1.0
            delayed = sleep_jitter(0.5, 0.1, pause_prob=1.0, rng=rng)
            self.assertGreater(delayed, 0.55)
            mock_sleep.assert_called_once_with(delayed)

        with patch('autoclash.device.jitter.time.sleep'):
            # Tight poll interval (< 0.2s) does not trigger default micro-pause
            short_samples = [sleep_jitter(0.06, 0.02, rng=rng) for _ in range(200)]
            self.assertTrue(all(v <= 0.06 + 0.02 * 1.5 + 1e-9 for v in short_samples))
            # Explicit uniform has no pause and stays strictly in [center-spread, center+spread]
            uniform_samples = [
                sleep_jitter(0.5, 0.1, distribution='uniform', rng=rng) for _ in range(200)
            ]
            self.assertTrue(all(0.4 <= v <= 0.6 for v in uniform_samples))
            # Explicit max_value caps even when pause triggers
            capped = sleep_jitter(0.5, 0.1, max_value=0.65, pause_prob=1.0, rng=rng)
            self.assertLessEqual(capped, 0.65)


class UpgradeWallSwipeJitterTest(unittest.TestCase):
    def test_find_wall_passes_duration_jitter_on_swipe(self):
        device = Mock()
        frame_a = np.zeros((900, 1600, 3), dtype=np.uint8)
        frame_b = np.full((900, 1600, 3), 80, dtype=np.uint8)
        device.screenshot.side_effect = [frame_a, frame_b]
        screens = [
            {'state': 'BUILD', 'scroll': True, 'walls': False},
            {'state': 'BUILD', 'scroll': False, 'target': (1300, 500), 'price': 1000, 'count': 5},
        ]
        with patch.object(upgrade_wall, 'detect_upgrade_wall', side_effect=screens), \
             patch.object(upgrade_wall, 'sleep_jitter'):
            result = upgrade_wall._find_wall(device, record=None)
        self.assertIsNotNone(result)
        device.swipe.assert_called_once_with(
            1385, 715, 1385, 255, 480,
            start_jitter=(12, 8), end_jitter=(12, 8), duration_jitter=60,
        )


class AdbDeviceTouchDaemonTest(unittest.TestCase):
    def _make_device(self, *, resolution=(2560, 1440), touch_engine='auto'):
        return AdbDevice(
            '127.0.0.1:16384',
            resolution=resolution,
            logical_size=BASE_SIZE,
            touch_engine=touch_engine,
        )

    def test_persistent_daemon_handles_tap_swipe_pinch_and_scales_coords(self):
        device = self._make_device(resolution=(2560, 1440), touch_engine='inject')
        fake_proc = FakeTouchProc(['READY\n', 'OK\n', 'OK\n', 'OK\n'])
        with patch('autoclash.device.touch_client.build_touch_jar', return_value=Path('/tmp/touch-test.jar')), \
             patch.object(device, '_adb') as mock_adb, \
             patch.object(device._touch, '_spawn', return_value=fake_proc) as mock_spawn:
            tapped = device.tap(800, 450)
            device.swipe(100, 200, 900, 600, 400)
            device.pinch(800, 450, 400, 80, 450)
            device.close()

        self.assertEqual(tapped, (800, 450))
        mock_spawn.assert_called_once()
        # Only push + chmod on first start; no `input tap` / `input swipe` calls.
        self.assertEqual(mock_adb.call_count, 2)
        self.assertEqual(fake_proc.commands, [
            'tap 1280 720 2560 1440 0',
            'swipe 160 320 1440 960 400 2560 1440',
            'pinch 1280 720 640 128 450 2560 1440',
            'quit',
        ])

    def test_daemon_auto_respawns_once_on_broken_pipe(self):
        adb_mock = Mock()
        client = TouchClient('127.0.0.1:16384', adb_mock, engine='inject')
        first_proc = FakeTouchProc(['READY\n', ''])  # EOF on first command
        second_proc = FakeTouchProc(['READY\n', 'OK\n'])
        with patch('autoclash.device.touch_client.build_touch_jar', return_value=Path('/tmp/touch-test.jar')), \
             patch.object(client, '_spawn', side_effect=[first_proc, second_proc]) as mock_spawn:
            client.send('tap 400 300 1600 900 0')
            client.close()

        self.assertEqual(mock_spawn.call_count, 2)
        self.assertEqual(second_proc.commands, ['tap 400 300 1600 900 0', 'quit'])

    def test_auto_engine_falls_back_to_adb_input_when_sdk_missing(self):
        device = self._make_device(resolution=(1600, 900), touch_engine='auto')
        with patch('autoclash.device.touch_client.build_touch_jar', side_effect=FileNotFoundError('no sdk')), \
             patch.object(device, '_adb') as mock_adb:
            device.tap(300, 200)
            device.swipe(100, 200, 500, 200, 350)

        self.assertTrue(device._touch.fallback_active)
        self.assertEqual(mock_adb.call_args_list[0].args, ('shell', 'input', 'tap', 300, 200))
        self.assertEqual(mock_adb.call_args_list[1].args, ('shell', 'input', 'swipe', 100, 200, 500, 200, 350))

    def test_inject_engine_does_not_fall_back_on_error(self):
        device = self._make_device(resolution=(1600, 900), touch_engine='inject')
        with patch('autoclash.device.touch_client.build_touch_jar', side_effect=FileNotFoundError('no sdk')):
            with self.assertRaises(FileNotFoundError):
                device.tap(300, 200)

    def test_input_engine_uses_adb_input_directly(self):
        device = self._make_device(resolution=(1600, 900), touch_engine='input')
        with patch('autoclash.device.touch_client.build_touch_jar') as mock_build, \
             patch.object(device, '_adb') as mock_adb:
            device.tap(123, 456)
        mock_build.assert_not_called()
        mock_adb.assert_called_once_with('shell', 'input', 'tap', 123, 456)

    def test_touch_java_builds_dex_jar_when_sdk_present(self):
        try:
            jar = build_touch_jar()
        except FileNotFoundError:
            self.skipTest('Android SDK 未配置，跳过触控模块编译验证')
        self.assertTrue(jar.is_file())
        self.assertGreater(jar.stat().st_size, 1000)


if __name__ == '__main__':
    unittest.main()
