import unittest
from pathlib import Path
from unittest.mock import ANY, Mock, call, patch

import cv2
import numpy as np

from autoclash.vision.chest import detect_chest
from autoclash.workflows.chest import open_chest


def chest_frame(name, x, y):
    crop = cv2.imread(str(Path(__file__).parent / 'fixtures' / 'chest' / f'{name}.jpg'))
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    height, width = crop.shape[:2]
    frame[y:y + height, x:x + width] = crop
    return frame


class HammerChestTest(unittest.TestCase):
    def test_counts_only_lit_hammers(self):
        frame = chest_frame('hammer_slots', 648, 712)
        self.assertEqual(detect_chest(frame), {
            'state': 'CHEST_TAP', 'remaining': 2, 'used': 2, 'target': (800, 450),
        })
        frame[:, :790] = 0
        self.assertEqual(detect_chest(frame), {'state': 'UNKNOWN'})

    @patch('autoclash.workflows.chest.sleep_jitter')
    @patch('autoclash.vision.chest.has_text', return_value=True)
    def test_taps_remaining_hammers_then_lower_continue_button(self, has_text, _sleep):
        slots = chest_frame('hammer_slots', 648, 712)
        reward = chest_frame('hammer_reward', 688, 752)
        device = Mock()
        device.screenshot.side_effect = [reward, np.zeros_like(reward)]

        result = open_chest(device, frame=slots)

        self.assertEqual(result['state'], 'DONE')
        self.assertEqual(result['taps'], 2)
        has_text.assert_called_once_with(ANY, '继续')
        self.assertEqual(device.tap.call_args_list, [
            call(800, 450, jitter=ANY),
            call(800, 450, jitter=ANY),
            call(813, 801, jitter=ANY),
        ])
