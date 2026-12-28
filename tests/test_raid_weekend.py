import unittest
from unittest.mock import patch

import cv2
import numpy as np

from autoclash.vision.raid_weekend import is_raid_weekend_loading
from autoclash.workflows import interrupt as interrupt_wf


class _DummyDevice:
    def __init__(self):
        self.taps = []

    def tap(self, x, y, **kwargs):
        self.taps.append((x, y))
        return (x, y)


def _blank_frame(value=20):
    return np.full((900, 1600, 3), value, dtype=np.uint8)


def _loading_dialog_frame():
    frame = _blank_frame(30)
    # Uniform light-gray body of the raid weekend popup.
    frame[360:740, 200:1400] = (212, 222, 222)
    # Orange circular spinner at the center of the body.
    cv2.circle(frame, (800, 446), 36, (30, 130, 245), thickness=10)
    return frame


class RaidWeekendInterruptTests(unittest.TestCase):
    def test_is_raid_weekend_loading_distinguishes_spinner_and_loaded_body(self):
        loading = _loading_dialog_frame()
        self.assertTrue(is_raid_weekend_loading(loading))

        # Loaded dialog with dark content across the lower body is not loading.
        loaded = loading.copy()
        loaded[400:700, 260:720] = (60, 70, 80)
        loaded[400:700, 880:1340] = (60, 70, 80)
        self.assertFalse(is_raid_weekend_loading(loaded))

        # Plain gray body without orange spinner is not loading.
        no_spinner = _blank_frame(30)
        no_spinner[360:740, 200:1400] = (212, 222, 222)
        self.assertFalse(is_raid_weekend_loading(no_spinner))

    def test_waits_while_loading_then_taps_close_without_burning_tap_limit(self):
        device = _DummyDevice()
        counters = {}
        sleeps = []
        frame = _blank_frame()
        with patch.object(interrupt_wf, 'detect_disconnect', return_value=None), \
                patch.object(interrupt_wf, 'detect_update_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_league_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_raid_weekend_dialog', return_value=(1365, 52)), \
                patch.object(interrupt_wf, 'is_raid_weekend_loading', side_effect=[True, True, False]), \
                patch.object(interrupt_wf, 'sleep_jitter', side_effect=lambda *args: sleeps.append(args)):
            self.assertEqual(interrupt_wf.handle_interrupt(device, frame, counters=counters), 'RAID_WEEKEND_LOADING')
            self.assertEqual(interrupt_wf.handle_interrupt(device, frame, counters=counters), 'RAID_WEEKEND_LOADING')
            self.assertEqual(interrupt_wf.handle_interrupt(device, frame, counters=counters), 'RAID_WEEKEND_DIALOG')

        self.assertEqual(counters['raid_weekend_wait'], 2)
        self.assertEqual(counters['raid_weekend'], 1)
        self.assertEqual(device.taps, [(1365, 52)])
        self.assertEqual(
            sleeps,
            [
                interrupt_wf.RAID_WEEKEND_WAIT_DELAY,
                interrupt_wf.RAID_WEEKEND_WAIT_DELAY,
                interrupt_wf.RAID_WEEKEND_TAP_DELAY,
            ],
        )

    def test_falls_back_to_close_taps_after_wait_limit_and_raises_after_tap_limit(self):
        device = _DummyDevice()
        counters = {}
        frame = _blank_frame()
        with patch.object(interrupt_wf, 'detect_disconnect', return_value=None), \
                patch.object(interrupt_wf, 'detect_update_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_league_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_raid_weekend_dialog', return_value=(1365, 52)), \
                patch.object(interrupt_wf, 'is_raid_weekend_loading', return_value=True), \
                patch.object(interrupt_wf, 'sleep_jitter'):
            for _ in range(interrupt_wf.MAX_RAID_WEEKEND_WAITS):
                self.assertEqual(
                    interrupt_wf.handle_interrupt(device, frame, counters=counters),
                    'RAID_WEEKEND_LOADING',
                )
            self.assertEqual(device.taps, [])

            for _ in range(interrupt_wf.MAX_RAID_WEEKEND_TAPS):
                self.assertEqual(
                    interrupt_wf.handle_interrupt(device, frame, counters=counters),
                    'RAID_WEEKEND_DIALOG',
                )
            self.assertEqual(len(device.taps), interrupt_wf.MAX_RAID_WEEKEND_TAPS)

            with self.assertRaisesRegex(ValueError, '突袭周末战绩弹窗'):
                interrupt_wf.handle_interrupt(device, frame, counters=counters)


if __name__ == '__main__':
    unittest.main()
