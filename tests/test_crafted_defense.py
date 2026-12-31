import unittest
from unittest.mock import patch

import numpy as np

from autoclash.vision import crafted_defense as vision
from autoclash.workflows import interrupt as interrupt_wf
from autoclash.workflows import launcher


class _DummyDevice:
    def __init__(self, frames=None):
        self.frames = list(frames or [])
        self.taps = []

    def screenshot(self):
        return self.frames.pop(0)

    def tap(self, x, y, **kwargs):
        self.taps.append((x, y, kwargs))
        return (x, y)


def _dialog_frame(width=1600, height=900, *, panel=True, button=True):
    frame = np.full((height, width, 3), 25, dtype=np.uint8)
    scale = width / 1600
    if panel:
        x1, y1, x2, y2 = (round(v * scale) for v in (363, 260, 1238, 774))
        frame[y1:y2, x1:x2] = (242, 250, 255)
    if button:
        x1, y1, x2, y2 = (round(v * scale) for v in (676, 660, 927, 759))
        # BGR corresponding to HSV (44, 185, 212) inside green range.
        frame[y1:y2, x1:x2] = (60, 212, 130)
    return frame


class CraftedDefenseVisionTests(unittest.TestCase):
    def test_detects_button_center_across_16_9_resolutions(self):
        for width, height, expected in (
            (1600, 900, (801, 709)),
            (1280, 720, (641, 567)),
            (2560, 1440, (1282, 1135)),
        ):
            with self.subTest(size=(width, height)):
                frame = _dialog_frame(width, height)

                def fake_has_text(_crop, *targets, exact=True):
                    return '精工防御' in targets or '继续' in targets

                with patch.object(vision, 'has_text', side_effect=fake_has_text):
                    target = vision.detect_crafted_defense_dialog(frame)
                self.assertEqual(target, expected)

    def test_falls_back_to_body_text_when_title_ocr_misses(self):
        frame = _dialog_frame()

        def fake_has_text(_crop, *targets, exact=True):
            return '精制阶段' in targets or '继续' in targets

        with patch.object(vision, 'has_text', side_effect=fake_has_text):
            self.assertEqual(vision.detect_crafted_defense_dialog(frame), (801, 709))

    def test_rejects_missing_panel_or_button_without_running_ocr(self):
        for frame in (
            np.zeros((800, 800, 3), dtype=np.uint8),
            _dialog_frame(panel=False, button=True),
            _dialog_frame(panel=True, button=False),
        ):
            with patch.object(vision, 'has_text') as ocr:
                self.assertIsNone(vision.detect_crafted_defense_dialog(frame))
                ocr.assert_not_called()

    def test_rejects_unrelated_title_or_button_text(self):
        frame = _dialog_frame()
        with patch.object(vision, 'has_text', side_effect=lambda _c, *t, **kw: '继续' in t):
            self.assertIsNone(vision.detect_crafted_defense_dialog(frame))
        with patch.object(vision, 'has_text', side_effect=lambda _c, *t, **kw: '精工防御' in t):
            self.assertIsNone(vision.detect_crafted_defense_dialog(frame))


class CraftedDefenseInterruptTests(unittest.TestCase):
    def test_handle_interrupt_taps_continue_and_enforces_tap_limit(self):
        device = _DummyDevice()
        counters = {}
        recorded = []
        frame = _dialog_frame()

        with patch.object(interrupt_wf, 'detect_disconnect', return_value=None), \
                patch.object(interrupt_wf, 'detect_update_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_league_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_crafted_defense_dialog', return_value=(801, 709)), \
                patch.object(interrupt_wf, 'sleep_jitter'):
            for _ in range(interrupt_wf.MAX_CRAFTED_DEFENSE_TAPS):
                state = interrupt_wf.handle_interrupt(
                    device, frame, record=lambda s, f: recorded.append(s), counters=counters,
                )
                self.assertEqual(state, 'CRAFTED_DEFENSE_DIALOG')

            with self.assertRaisesRegex(ValueError, '精工防御'):
                interrupt_wf.handle_interrupt(device, frame, counters=counters)

        self.assertEqual(len(device.taps), interrupt_wf.MAX_CRAFTED_DEFENSE_TAPS)
        self.assertEqual(device.taps[0][:2], (801, 709))
        self.assertEqual(device.taps[0][2], {'jitter': interrupt_wf.WELCOME_JITTER})
        self.assertEqual(recorded[0], {'state': 'CRAFTED_DEFENSE_DIALOG', 'target': (801, 709)})

    def test_wait_home_dismisses_crafted_defense_popup_and_returns_home(self):
        popup_frame = _dialog_frame()
        home_frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        device = _DummyDevice([popup_frame, home_frame])

        with patch.object(launcher, 'is_home', side_effect=[False, True]), \
                patch.object(interrupt_wf, 'detect_disconnect', return_value=None), \
                patch.object(interrupt_wf, 'detect_update_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_league_dialog', return_value=None), \
                patch.object(interrupt_wf, 'detect_crafted_defense_dialog', return_value=(801, 709)), \
                patch.object(interrupt_wf, 'sleep_jitter'), \
                patch.object(launcher, 'sleep_jitter'):
            result = launcher.wait_home(device, timeout=10)

        self.assertIs(result, home_frame)
        self.assertEqual([(x, y) for x, y, _ in device.taps], [(801, 709)])


if __name__ == '__main__':
    unittest.main()
