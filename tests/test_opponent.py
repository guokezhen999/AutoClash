import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from autoclash.vision import opponent


class OpponentMenuTest(unittest.TestCase):
    def test_cooldown_requires_gray_button_and_wait_label(self):
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        frame[610:725, 65:428] = 158
        with patch.object(opponent, 'has_text', return_value=False) as read:
            self.assertEqual(opponent.inspect_opponent(frame)['state'], 'UNKNOWN')
            read.side_effect = lambda crop, text, **kw: text == '进攻需等待'
            self.assertEqual(opponent.inspect_opponent(frame)['state'], 'ATTACK_COOLDOWN')
            frame[610:725, 65:428] = (40, 180, 240)
            self.assertEqual(opponent.inspect_opponent(frame)['state'], 'UNKNOWN')
            read.side_effect = lambda crop, text, **kw: text == '搜索对手'
            self.assertEqual(opponent.inspect_opponent(frame)['state'], 'SEARCH_MENU')


class OpponentLootTest(unittest.TestCase):
    def read_preview(self, values):
        # Empty masks keep the test independent of platform OCR and font rendering.
        self.crop = Mock(return_value=np.zeros((42, 192, 3), dtype=np.uint8))
        with patch.object(opponent, 'has_text', return_value=True), \
                patch.object(opponent, 'read_lines', return_value=[]), \
                patch.object(opponent, 'read_int', side_effect=values):
            return opponent._preview(self.crop, 1600, include_loot=True)['loot']

    def test_only_missing_elixir_uses_bonus_row(self):
        loot = self.read_preview([236996, None, 21886, 559882])
        self.assertEqual(loot, dict(gold=236996, elixir=559882, dark_elixir=21886))
        self.assertEqual(self.crop.call_args_list[5:], [call(78, 159, 270, 201)])

    def test_complete_loot_including_zero_is_preserved(self):
        loot = self.read_preview([0, 100, 200])
        self.assertEqual(loot, dict(gold=0, elixir=100, dark_elixir=200))

    def test_all_missing_uses_all_bonus_rows(self):
        loot = self.read_preview([None, None, None, 100, 200, 300])
        self.assertEqual(loot, dict(gold=100, elixir=200, dark_elixir=300))

    def test_failed_retry_keeps_missing_value(self):
        loot = self.read_preview([None, 200, None, 100, None])
        self.assertEqual(loot, dict(gold=100, elixir=200, dark_elixir=None))
