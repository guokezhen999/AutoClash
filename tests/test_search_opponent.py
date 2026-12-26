import unittest
from unittest.mock import Mock, call, patch

from autoclash.runner import adapters
from autoclash.workflows import search_opponent as search


def preview(gold, elixir=200):
    return dict(state='OPPONENT_PREVIEW', next_button=(1490, 656), multiplier=1,
                loot=dict(gold=gold, elixir=elixir, dark_elixir=None))


class SearchOpponentTest(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.device.screenshot.return_value.shape = (900, 1600, 3)
        self.skips = []
        self.now = 0.0
        self.deploy = Mock()
        self.exit = Mock()
        self.inspect = Mock()
        patches = patch.multiple(
            search, inspect_opponent=self.inspect, deploy_once=self.deploy,
            exit_preview=self.exit, detect_disconnect=Mock(return_value=None),
            time=Mock(monotonic=lambda: self.now), sleep_jitter=self.sleep,
        )
        patches.start()
        self.addCleanup(patches.stop)

    def sleep(self, seconds, jitter):
        self.now += seconds

    def search(self, *frames, limit=30):
        self.inspect.side_effect = [
            {'state': 'HOME'}, {'state': 'SEARCH_MENU'}, {'state': 'ARMY_CONFIRM'}, *frames,
        ]
        return search.search_opponent(self.device, {'gold': 100, 'elixir': 100}, {},
                                      max_skips=limit, on_skip=self.skips.append)

    def test_siege_priority_reaches_deployment(self):
        self.inspect.side_effect = [preview(200)]
        priority = ['飞艇', '空中战车']
        search.search_opponent(self.device, {'gold': 100}, {}, siege_priority=priority)
        self.assertEqual(self.deploy.call_args.kwargs['siege_priority'], priority)

    def test_cooldown_closes_menu_and_skips_remaining_battles(self):
        self.inspect.side_effect = [{'state': 'HOME'}, {'state': 'ATTACK_COOLDOWN'}]
        settings = dict(gold=100, elixir=None, dark_elixir=None, battles=3, max_skips=5, event_rewards=False)
        stats = dict(home_attacks=2, resources={})
        with patch.object(search, 'wait_home') as wait_home, patch.object(adapters, '_templates', return_value={}):
            state, _, details = adapters._home(self.device, settings, Mock(), stats=stats)
        self.assertEqual(state, 'skipped')
        self.assertEqual(details['completed_battles'], 0)
        self.assertEqual(details['home_attacks'], 2)
        self.assertEqual(self.device.tap.call_args_list, [
            call(103, 781, jitter=search.ATTACK_JITTER),
            call(1500, 565, jitter=search.BUTTON_JITTER),
        ])
        wait_home.assert_called_once_with(self.device, timeout=10, record=None)
        self.deploy.assert_not_called()

    def test_cooldown_does_not_report_skip_if_menu_stays_open(self):
        self.inspect.side_effect = [{'state': 'HOME'}, {'state': 'ATTACK_COOLDOWN'}]
        with patch.object(search, 'wait_home', side_effect=ValueError('等待家乡页面超时')):
            with self.assertRaisesRegex(ValueError, '等待家乡页面超时'):
                search.search_opponent(self.device, {'gold': 100}, {})
        self.deploy.assert_not_called()

    def test_missing_required_resource_skips_on_first_read(self):
        result = self.search(preview(200, None), {'state': 'SEARCHING'}, preview(200))
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1])
        self.assertEqual(self.device.tap.call_args_list[3:], [call(1490, 656, jitter=search.BUTTON_JITTER)])
        self.deploy.assert_called_once()

    def test_missing_resource_respects_limit(self):
        result = self.search(preview(None, None), limit=0)
        self.assertEqual(result['status'], 'LIMIT')
        self.exit.assert_called_once_with(self.device)
        self.assertEqual(self.device.tap.call_count, 3)
        self.deploy.assert_not_called()

    def test_first_preview_is_actionable_after_transient_battle_detection(self):
        result = self.search(preview(10), {'state': 'IN_BATTLE'}, preview(20), preview(200))
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1, 2])
        self.assertEqual(self.device.screenshot.call_count, 7)
        self.deploy.assert_called_once()

    def test_already_in_preview_uses_current_frame(self):
        self.inspect.side_effect = [preview(200)]
        result = search.search_opponent(self.device, {'gold': 100}, {})
        self.assertEqual(result['status'], 'DEPLOYED')
        self.device.screenshot.assert_called_once()
        self.device.tap.assert_not_called()

    def test_retry_unchanged_preview_after_delay(self):
        self.search(*[preview(10) for _ in range(9)], {'state': 'HOME'})
        self.assertEqual(self.skips, [1, 2])
        self.deploy.assert_not_called()

    def test_no_blind_tap_or_deadline_reset_while_preview_is_missing(self):
        result = self.search(*[{'state': 'IN_BATTLE'}] * 140)
        self.assertEqual(result, {'status': 'TIMEOUT', 'phase': 'PREVIEW'})
        self.assertEqual(self.device.tap.call_count, 3)
        self.deploy.assert_not_called()

    def _preview_full(self, gold, elixir, dark, multiplier=1):
        return dict(state='OPPONENT_PREVIEW', next_button=(1490, 656), multiplier=multiplier,
                    loot=dict(gold=gold, elixir=elixir, dark_elixir=dark))

    def test_weighted_rule_deploys_above_threshold_and_skips_equal(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 10.5, 'threshold': 1000},
            'combo': {'enabled': False},
        }
        # 500 + 395 + 10 * 10.5 = 1000 (equal -> skip), next 501 + 395 + 10 * 10.5 = 1001 (deploy)
        self.inspect.side_effect = [
            self._preview_full(500, 395, 10),
            {'state': 'SEARCHING'},
            self._preview_full(501, 395, 10),
        ]
        result = search.search_opponent(self.device, {}, {}, max_skips=5, on_skip=self.skips.append,
                                        advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1])
        self.deploy.assert_called_once()

    def test_weighted_rule_zero_k_ignores_missing_dark_elixir(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 0, 'threshold': 500},
            'combo': {'enabled': False},
        }
        self.inspect.side_effect = [self._preview_full(300, 201, None)]
        result = search.search_opponent(self.device, {}, {}, advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.deploy.assert_called_once()

    def test_weighted_rule_positive_k_deploys_when_gold_plus_elixir_exceeds_even_without_dark(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 10, 'threshold': 500},
            'combo': {'enabled': False},
        }
        self.inspect.side_effect = [self._preview_full(300, 201, None)]
        result = search.search_opponent(self.device, {}, {}, advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.deploy.assert_called_once()

    def test_weighted_rule_scales_threshold_only_not_k(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 10, 'threshold': 1000},
            'combo': {'enabled': False},
        }
        # multiplier=2 => threshold becomes 2000, k stays 10.
        # 500 + 500 + 100 * 10 = 2000 -> skip; 501 + 500 + 100 * 10 = 2001 -> deploy
        self.inspect.side_effect = [
            self._preview_full(500, 500, 100, multiplier=2),
            {'state': 'SEARCHING'},
            self._preview_full(501, 500, 100, multiplier=2),
        ]
        result = search.search_opponent(self.device, {}, {}, max_skips=5, on_skip=self.skips.append,
                                        advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1])

    def test_combo_rule_strict_bounds_and_missing_dark_skips(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': False},
            'combo': {'enabled': True, 'gold_elixir_threshold': 1000, 'dark_elixir_threshold': 50},
        }
        self.inspect.side_effect = [
            self._preview_full(1000, 100, None),   # missing dark -> skip
            {'state': 'SEARCHING'},
            self._preview_full(500, 500, 60),      # gold+elixir == 1000 -> skip
            {'state': 'SEARCHING'},
            self._preview_full(600, 500, 50),      # dark == 50 -> skip
            {'state': 'SEARCHING'},
            self._preview_full(600, 401, 51),      # passes -> deploy
        ]
        result = search.search_opponent(self.device, {}, {}, max_skips=5, on_skip=self.skips.append,
                                        advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1, 2, 3])

    def test_combo_rule_scales_thresholds_with_multiplier(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': False},
            'combo': {'enabled': True, 'gold_elixir_threshold': 1000, 'dark_elixir_threshold': 50},
        }
        # multiplier=2 => ge > 2000, dark > 100
        self.inspect.side_effect = [
            self._preview_full(1000, 1000, 120, multiplier=2),
            {'state': 'SEARCHING'},
            self._preview_full(1000, 1001, 100, multiplier=2),
            {'state': 'SEARCHING'},
            self._preview_full(1000, 1001, 101, multiplier=2),
        ]
        result = search.search_opponent(self.device, {}, {}, max_skips=5, on_skip=self.skips.append,
                                        advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(self.skips, [1, 2])

    def test_or_semantics_normal_passes_even_when_dark_missing_for_combo(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': False},
            'combo': {'enabled': True, 'gold_elixir_threshold': 999999, 'dark_elixir_threshold': 9999},
        }
        self.inspect.side_effect = [self._preview_full(200, 200, None)]
        result = search.search_opponent(self.device, {'gold': 100, 'elixir': 100}, {},
                                        advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.deploy.assert_called_once()

    def test_or_semantics_advanced_passes_when_normal_fails(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 100, 'threshold': 5000},
            'combo': {'enabled': False},
        }
        self.inspect.side_effect = [self._preview_full(10, 10, 100)]
        result = search.search_opponent(self.device, {'gold': 500000}, {}, advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.deploy.assert_called_once()

    def test_both_advanced_rules_enabled_either_passes(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 1, 'threshold': 999999},
            'combo': {'enabled': True, 'gold_elixir_threshold': 500, 'dark_elixir_threshold': 10},
        }
        self.inspect.side_effect = [self._preview_full(300, 300, 11)]
        result = search.search_opponent(self.device, {}, {}, advanced_search=adv)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.deploy.assert_called_once()

    def test_disabled_advanced_rules_are_ignored(self):
        adv = {
            'enabled': False,
            'weighted': {'enabled': True, 'dark_weight': 100, 'threshold': 1},
            'combo': {'enabled': True, 'gold_elixir_threshold': 1, 'dark_elixir_threshold': 1},
        }
        self.inspect.side_effect = [self._preview_full(10, 10, 10)]
        result = search.search_opponent(self.device, {'gold': 500}, {}, max_skips=0, advanced_search=adv)
        self.assertEqual(result['status'], 'LIMIT')
        self.deploy.assert_not_called()

    def test_invalid_advanced_search_raises(self):
        with self.assertRaises(ValueError):
            search.search_opponent(self.device, {}, {})
        with self.assertRaises(ValueError):
            search.search_opponent(self.device, {'gold': 100}, {}, advanced_search={'enabled': True})
        with self.assertRaises(ValueError):
            search.search_opponent(
                self.device, {}, {},
                advanced_search={
                    'enabled': True,
                    'weighted': {'enabled': True, 'dark_weight': True, 'threshold': 100},
                },
            )
        with self.assertRaises(ValueError):
            search.search_opponent(
                self.device, {}, {},
                advanced_search={
                    'enabled': True,
                    'combo': {'enabled': True, 'gold_elixir_threshold': 100, 'dark_elixir_threshold': None},
                },
            )
