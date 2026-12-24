import unittest
from pathlib import Path

import cv2
import numpy as np

from autoclash.vision.home import detect_home


def home_frame(icon):
    # Only the two HUD icons are retained from each 1600×900 screenshot.
    strip = cv2.imread(str(Path(__file__).parent / 'fixtures' / 'home' / f'{icon}.jpg'))
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    frame[638:681, 1431:1562] = strip
    return frame


class HomeDetectionTest(unittest.TestCase):
    def test_both_right_icons_are_supported(self):
        for icon in ('barbarian_potion', 'goblin'):
            with self.subTest(icon=icon):
                state, scores = detect_home(home_frame(icon))
                self.assertEqual(state, 'HOME')
                self.assertGreaterEqual(scores[icon], 0.65)

    def test_goblin_without_builder_is_not_enough(self):
        frame = home_frame('goblin')
        frame[:, :1496] = 0
        self.assertEqual(detect_home(frame)[0], 'UNKNOWN')

    def test_builder_with_plain_green_patch_is_not_enough(self):
        frame = home_frame('goblin')
        frame[638:681, 1496:1562] = (90, 245, 225)
        self.assertEqual(detect_home(frame)[0], 'UNKNOWN')
