import unittest
from unittest.mock import Mock, patch

import numpy as np

from autoclash.vision import account as vision
from autoclash.workflows import account as workflow


class VillageRecognitionTests(unittest.TestCase):
    def test_home_and_dimmed_banner_keep_white_text_between_colored_icons(self):
        for level in (255, 153):
            with self.subTest(level=level):
                crop = np.zeros((34, 180, 3), np.uint8)
                crop[5:25, 5:160] = (level, level * 3 // 4, level // 2)
                crop[5:25, 50:120] = level
                with patch.object(vision, 'read_text', return_value='KIRO') as read:
                    self.assertEqual(vision._white_village(crop), 'KIRO')
                np.testing.assert_array_equal(read.call_args.args[0], crop[:, 46:124])

    def test_card_ignores_colored_icons_without_erasing_gray_letters(self):
        crop = np.full((25, 150, 3), 255, np.uint8)
        crop[3:20, 5:30] = (255, 184, 128)
        crop[3:20, 45:95] = 153
        crop[3:20, 110:135] = (75, 124, 210)
        with patch.object(vision, 'read_text', return_value='KIRO') as read:
            self.assertEqual(vision._card_village(crop), 'KIRO')
        expected = np.full(crop.shape[:2], 255, np.uint8)
        expected[3:20, 45:95] = 153
        np.testing.assert_array_equal(read.call_args.args[0], expected)

    def test_plain_name_keeps_real_x_and_original_strokes(self):
        crop = np.zeros((34, 180, 3), np.uint8)
        crop[3:25, 8:95] = 255
        with patch.object(vision, 'read_text', return_value='X中文X') as read:
            self.assertEqual(vision._white_village(crop), 'X中文X')
        self.assertIs(read.call_args.args[0], crop)
        accounts = [{'name': 'a', 'village': 'X中文X'}, {'name': 'b', 'village': '中文'}]
        self.assertEqual(vision.match_account_by_village(accounts, 'X中文X'), 'a')

    def test_decorations_are_ignored_but_identical_text_is_ambiguous(self):
        accounts = [{'name': 'a', 'village': '⚔️❄️KIRO❄️⚔️'}]
        self.assertEqual(vision.match_account_by_village(accounts, 'kiro'), 'a')
        accounts.append({'name': 'b', 'village': 'KIRO'})
        self.assertIsNone(vision.match_account_by_village(accounts, 'KIRO'))


class CurrentAccountTests(unittest.TestCase):
    def test_missing_name_requires_unique_visible_id_and_exact_text(self):
        accounts = [{'name': 'id1', 'village': ''}, {'name': 'id2', 'village': 'KIRO2'}]
        card = {'name': 'id1', 'village': 'KIRO'}
        for visible, expected in [
            ([card], 'id1'),
            ([card, dict(card, name='other')], None),
            ([dict(card, name='other')], None),
            ([dict(card, village='KIRO1')], None),
            ([], None),
        ]:
            with self.subTest(visible=visible), \
                    patch.object(workflow, '_wait', return_value=(None, {'state': 'ACCOUNTS'})), \
                    patch.object(workflow, 'current_banner_info', return_value=(None, 'KIRO')), \
                    patch.object(workflow, '_read_page', return_value=(None, {'accounts': visible})), \
                    patch.object(workflow, '_close') as close:
                device = Mock()
                self.assertEqual(workflow.detect_current_account(device, accounts), expected)
                device.tap.assert_not_called()
                device.swipe.assert_not_called()
                close.assert_called_once()
                self.assertEqual(accounts[0]['village'], '')

    def test_rescanned_name_matches_directly_at_home(self):
        accounts = [{'name': 'id1', 'village': 'KIRO'}]
        with patch.object(workflow, '_wait', return_value=(None, {'state': 'HOME'})), \
                patch.object(workflow, 'home_village', return_value='KIRO'), \
                patch.object(workflow, '_open_settings') as settings:
            self.assertEqual(workflow.detect_current_account(Mock(), accounts), 'id1')
            settings.assert_not_called()
