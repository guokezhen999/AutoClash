import struct
import subprocess
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from autoclash.device.adb_device import AdbDevice


SHELL = ('shell', '-n', '-T', 'screencap')
RAW = ('exec-out', 'screencap')
PNG = (*RAW, '-p')
PIXELS = bytes([1, 2, 3, 255, 4, 5, 6, 255])
FRAME = struct.pack('<4I', 2, 1, 1, 1) + PIXELS
BGR = np.array([[[3, 2, 1], [6, 5, 4]]], dtype=np.uint8)
PNG_FRAME = cv2.imencode('.png', BGR)[1].tobytes()


class AdbScreenshotTest(unittest.TestCase):
    def setUp(self):
        self.device = AdbDevice('127.0.0.1:16384')
        self.device._adb = Mock()

    def test_local_binary_shell_supports_both_header_sizes(self):
        self.device._adb.side_effect = [FRAME, struct.pack('<3I', 2, 1, 2) + PIXELS]
        for _ in range(2):
            np.testing.assert_array_equal(self.device.screenshot(), BGR)
            self.assertEqual(self.device.physical_size, (2, 1))
        self.assertEqual(self.device._adb.call_args_list, [call(*SHELL, timeout=3)] * 2)

    @patch('autoclash.device.adb_device.time.sleep')
    def test_timeout_switches_transport_immediately_and_next_frame_retries_shell(self, sleep):
        self.device._adb.side_effect = [subprocess.TimeoutExpired(SHELL, 3, output=b'123'), FRAME, FRAME]
        with self.assertLogs('autoclash.device.adb_device', 'WARNING') as logs:
            np.testing.assert_array_equal(self.device.screenshot(), BGR)
        self.assertIn(self.device.serial, logs.output[0])
        self.assertIn('已接收=3 字节', logs.output[0])
        self.device.screenshot()
        self.assertEqual(self.device._adb.call_args_list, [
            call(*SHELL, timeout=3), call(*RAW, timeout=3), call(*SHELL, timeout=3),
        ])
        sleep.assert_not_called()

    def test_unsupported_shell_is_bypassed_on_subsequent_frames(self):
        self.device._adb.side_effect = [RuntimeError('unknown option'), FRAME, FRAME]
        self.device.screenshot()
        self.device.screenshot()
        self.assertEqual([c.args for c in self.device._adb.call_args_list], [SHELL, RAW, RAW])

    def test_invalid_raw_frames_fall_back_to_png(self):
        self.device._adb.side_effect = [b'short', FRAME[:-1], PNG_FRAME, PNG_FRAME]
        for _ in range(2):
            np.testing.assert_array_equal(self.device.screenshot(), BGR)
        self.assertEqual([c.args for c in self.device._adb.call_args_list], [SHELL, RAW, PNG, PNG])

    def test_three_timeouts_propagate_the_last_error(self):
        errors = [subprocess.TimeoutExpired(cmd, t) for cmd, t in [(SHELL, 3), (RAW, 3), (PNG, 6)]]
        self.device._adb.side_effect = errors
        with self.assertLogs('autoclash.device.adb_device'), self.assertRaises(subprocess.TimeoutExpired) as ctx:
            self.device.screenshot()
        self.assertIs(ctx.exception, errors[-1])
        self.assertEqual(self.device._adb.call_args_list, [
            call(*SHELL, timeout=3), call(*RAW, timeout=3), call(*PNG, timeout=6),
        ])

    def test_remote_and_explicit_png_avoid_raw(self):
        for serial, timeout in [('192.168.1.2:5555', 15), (self.device.serial, 6)]:
            device = AdbDevice(serial, raw_screenshots=False if timeout == 6 else None)
            device._adb = Mock(return_value=PNG_FRAME)
            np.testing.assert_array_equal(device.screenshot(), BGR)
            device._adb.assert_called_once_with(*PNG, timeout=timeout)
