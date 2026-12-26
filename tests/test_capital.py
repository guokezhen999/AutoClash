import random
import unittest
from unittest.mock import Mock, patch

import numpy as np

from autoclash.runner import adapters
from autoclash.vision import capital, ocr
from autoclash.vision.battle import Card, UnitType
from autoclash.workflows import capital as workflow


class CapitalArmyTest(unittest.TestCase):
    def miner_counts(self):
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        # Two separate glyphs in the miner card header.
        frame[776:791, 322:328] = 255
        frame[776:792, 330:344] = 255
        card = Card((307, 826), False, UnitType.TROOP, 0.975)
        with (
            patch.object(capital, 'capital_templates', return_value={}),
            patch.object(capital, 'battle_cards', return_value={'矿工': card}),
        ):
            return capital.army_counts(frame)

    def test_corrects_o_before_fallback(self):
        for text in ('1O', '1o', '10'):
            with (
                self.subTest(text=text),
                patch.object(ocr, '_read_single', return_value=text) as read,
                patch.object(ocr, '_tesseract_string') as fallback,
            ):
                self.assertEqual(self.miner_counts(), [10])
                read.assert_called_once()
                fallback.assert_not_called()

    def test_rejects_unexpected_glyph_count(self):
        with patch.object(ocr, '_read_single', return_value='1OO'):
            with self.assertRaisesRegex(ValueError, '矿工数量不明'):
                self.miner_counts()

    def test_other_numbers_remain_strict(self):
        with patch.object(ocr, '_read_single', return_value='1O'), patch.object(ocr, 'pytesseract', None):
            self.assertIsNone(ocr.read_int(np.zeros((16, 22), dtype=np.uint8), mode='raw'))


class CapitalDeploymentTest(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.opening = np.zeros((300, 500, 3), dtype=np.uint8)
        self.miner = Card((307, 826), False, UnitType.TROOP, 0.975)

    def deploy(self, counts, states):
        area = np.zeros(self.opening.shape[:2], dtype=np.uint8)
        area[50:250, 50:450] = 1
        score = np.zeros_like(area, dtype=np.float32)

        def masks(frame):
            self.assertIs(frame, self.opening)
            return area, score

        with (
            patch.object(workflow, '_wait', return_value=self.opening),
            patch.object(workflow, 'capital_state', side_effect=states),
            patch.object(workflow, 'capital_army', side_effect=[{'矿工': (self.miner, n)} for n in counts]),
            patch.object(workflow, 'sleep_jitter'),
            patch.object(capital, '_raid_masks', side_effect=masks),
        ):
            return workflow._deploy(self.device, random.Random(42))

    def test_changes_points_and_continues_past_four_rounds(self):
        counts = [10, 4, 2, 2, 2, 0]
        self.assertIsNone(self.deploy(counts, ['BATTLE'] * len(counts)))
        taps = iter(self.device.tap.call_args_list)
        previous = set()
        for count in counts[:-1]:
            self.assertEqual(next(taps).args, self.miner.center)
            points = {next(taps).args for _ in range(count)}
            self.assertTrue(points.isdisjoint(previous))
            previous = points
        self.assertIsNone(next(taps, None))

    def test_stops_tapping_at_result(self):
        result = self.deploy([2, 2], ['BATTLE', 'BATTLE', 'RAID_RESULT'])
        self.assertIs(result, self.device.screenshot.return_value)
        self.assertEqual(self.device.tap.call_count, 6)

    def test_frozen_battle_times_out_without_restart(self):
        with patch.object(workflow, 'DEPLOY_TIMEOUT', 0):
            with self.assertRaisesRegex(ValueError, '都城投放超时'):
                self.deploy([2, 2], ['BATTLE', 'BATTLE'])
        self.device.restart_game.assert_not_called()

    def test_spell_retry_avoids_previous_target(self):
        score = np.zeros(self.opening.shape[:2], dtype=np.float32)
        score[100, 100] = 1.0
        score[100, 350] = 0.8
        points = capital._dense_spell_points(score, self.opening.shape, 1, avoid=[(100, 100)])
        self.assertEqual(points, [(350, 100)])


class CapitalCompletionTest(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.device.screenshot.return_value = 'HOME'
        self.account = {'name': 'test', 'capital_donate_threshold': None}
        self.stats = {'capital_attacks': 0}

    def perform(self):
        return adapters._perform(self.device, 'capital', self.account, Mock(), stats=self.stats)

    def test_six_raids_finish_without_another_entry_or_next_loop_search(self):
        with (
            patch.object(workflow, 'capital_state', side_effect=lambda frame: frame),
            patch.object(workflow, '_enter_capital', side_effect=['RAID_MAP'] * 6) as enter,
            patch.object(workflow, 'raid_chances', side_effect=[5, 4, 3, 3, 2, 1]),
            patch.object(workflow, '_choose_district', return_value=0),
            patch.object(workflow, '_wait', side_effect=['CONFIRM', 'HOME'] * 6),
            patch.object(workflow, '_deploy', return_value=None),
        ):
            state, _, details = self.perform()
            self.assertEqual(state, 'done')
            self.assertEqual(details['capital_attacks'], 6)
            self.assertEqual(self.perform()[0], 'done')
            self.assertEqual(enter.call_count, 6)
            self.device.screenshot.assert_called_once()

    def test_sixth_raid_settlement_returns_home_without_reopening_map(self):
        with (
            patch.object(workflow, 'capital_state', side_effect=lambda frame: frame),
            patch.object(workflow, '_enter_capital', return_value='RAID_MAP'),
            patch.object(workflow, 'raid_chances', side_effect=[5, 5, 4, 3, 2, 1]),
            patch.object(workflow, '_choose_district', return_value=0),
            patch.object(workflow, '_wait', side_effect=['CONFIRM', 'HOME'] * 5 + ['CONFIRM', 'NEXT_RAID']),
            patch.object(workflow, '_deploy', side_effect=[None] * 5 + ['RAID_RESULT']),
            patch.object(workflow, '_close_next_raid', return_value='CAPITAL'),
            patch.object(workflow, '_return_home') as go_home,
        ):
            self.assertEqual(self.perform()[0], 'done')
            go_home.assert_called_once_with(self.device, from_map=False)

    def test_missing_badge_only_finishes_after_last_known_attempt(self):
        self.device.screenshot.return_value = 'RAID_MAP'
        with (
            patch.object(workflow, 'capital_state', side_effect=lambda frame: frame),
            patch.object(workflow, '_choose_district', return_value=0),
            patch.object(workflow, '_wait', return_value='HOME'),
            patch.object(workflow, '_deploy', return_value=None),
            patch.object(workflow, '_prepare_home', return_value='HOME'),
            patch.object(workflow, 'balloon', return_value=(None, None)),
            patch.object(workflow, 'raid_chances', side_effect=[2, 1]),
        ):
            with self.assertRaisesRegex(ValueError, '未识别到热气球剑标'):
                workflow.raid_once(self.device, donate_threshold=None)
            result = workflow.raid_once(self.device, donate_threshold=None)
            self.assertEqual(result['status'], 'HOME')
            self.assertEqual(result['target_percents'], [0])

    def test_bonus_attempt_is_still_taken_when_badge_is_visible(self):
        self.device.screenshot.side_effect = ['RAID_MAP', 'RAID_MAP']
        with (
            patch.object(workflow, 'capital_state', side_effect=lambda frame: frame),
            patch.object(workflow, '_choose_district', return_value=0),
            patch.object(workflow, '_wait', return_value='HOME'),
            patch.object(workflow, '_deploy', return_value=None),
            patch.object(workflow, 'sleep_jitter'),
            patch.object(workflow, 'balloon', side_effect=[(1, (500, 500)), (0, (500, 500))]),
            patch.object(workflow, 'raid_chances', side_effect=[1, 1]),
        ):
            result = workflow.raid_once(self.device, donate_threshold=None)
            self.assertEqual(result['target_percents'], [0, 0])
