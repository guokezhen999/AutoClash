"""Tests verifying that reconnecting to HOME skips the interrupted step instead of blind-waiting."""

import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from autoclash.runner import adapters
from autoclash.vision import disconnect
from autoclash.vision.ocr import TextBox
from autoclash.workflows import (
    account as account_wf,
    buy_magic_item as buy_wf,
    capital as capital_wf,
    chest as chest_wf,
    clan_games as cg_wf,
    cwl_medal as cwl_wf,
    interrupt as interrupt_wf,
    reconnect as reconnect_wf,
    reinforcement as reinf_wf,
    search_opponent as search_wf,
    sell_magic_item as sell_wf,
    upgrade_wall as wall_wf,
)
from autoclash.workflows.interrupt import ReconnectedToHome


def _frame(val=0):
    return np.full((900, 1600, 3), val, dtype=np.uint8)


class _DummyDevice:
    def __init__(self):
        self.taps = []
        self.swipes = []
        self.restarts = 0
        self.screenshots = 0

    def screenshot(self):
        self.screenshots += 1
        return _frame()

    def tap(self, x, y, **kwargs):
        self.taps.append((x, y))
        return (x, y)

    def swipe(self, x1, y1, x2, y2, duration, **kwargs):
        self.swipes.append((x1, y1, x2, y2, duration))

    def restart_game(self):
        self.restarts += 1


class ReconnectSkipTests(unittest.TestCase):
    def test_sync_error_requires_reload_below_the_message(self):
        message = TextBox('客户端和服务器不同步！请前往您的应用商店查看并下载最新版本，以', (26, 68, 772, 100))
        line = TextBox('便获得最佳游戏体验。', (26, 104, 258, 135))
        reload_button = TextBox('重新载入游戏', (26, 167, 154, 193))
        with patch.object(disconnect, 'has_dark_dialog', return_value=True), \
                patch.object(disconnect, 'read_dialog_lines') as read:
            read.return_value = [message, line, reload_button]
            self.assertEqual(disconnect.detect_disconnect(_frame()), (484, 527))
            for lines in ([line, reload_button], [message, TextBox('重试', reload_button.bbox)],
                          [message, TextBox('重新载入游戏', (26, 10, 154, 35))]):
                read.return_value = lines
                self.assertIsNone(disconnect.detect_disconnect(_frame()))

    def test_chest_transition_reuses_reconnect_and_skips_interrupted_step(self):
        for state in ('CHEST_SINGLE_TAP', 'CHEST_REWARD', 'CHEST_CLAIM'):
            with self.subTest(state=state):
                device = _DummyDevice()
                dialog = _frame(30)
                device.screenshot = MagicMock(return_value=dialog)
                chest = {'state': state, 'target': (800, 450)}
                counters = {}
                with patch.object(interrupt_wf, 'detect_chest', return_value=chest), \
                        patch.object(chest_wf, 'detect_chest', return_value=chest), \
                        patch.object(chest_wf, 'detect_disconnect', side_effect=[None, (484, 527)]), \
                        patch.object(chest_wf, 'sleep_jitter'), \
                        patch.object(reconnect_wf, 'reconnect', return_value='HOME') as reconnect:
                    with self.assertRaises(ReconnectedToHome):
                        interrupt_wf.handle_interrupt(device, _frame(), counters=counters, raise_on_reconnect=True)
                reconnect.assert_called_once_with(device, frame=dialog, record=None)
                self.assertEqual(counters['reconnect'], 1)
                self.assertEqual(device.taps, [(800, 450)])

    def test_handle_interrupt_raises_only_when_reconnected_to_home(self):
        device = _DummyDevice()
        with patch.object(interrupt_wf, 'detect_disconnect', return_value=(800, 500)), \
                patch('autoclash.workflows.reconnect.reconnect', return_value='HOME'):
            self.assertEqual(interrupt_wf.handle_interrupt(device, _frame()), 'DISCONNECT')
            with self.assertRaises(ReconnectedToHome):
                interrupt_wf.handle_interrupt(device, _frame(), raise_on_reconnect=True)

        with patch.object(interrupt_wf, 'detect_disconnect', return_value=(800, 500)), \
                patch('autoclash.workflows.reconnect.reconnect', return_value='TIMEOUT'):
            with self.assertRaises(ValueError):
                interrupt_wf.handle_interrupt(device, _frame(), raise_on_reconnect=True)

    def test_reconnect_taps_immediately_without_second_screenshot(self):
        device = _DummyDevice()
        events = []

        def fake_tap(x, y, **kwargs):
            events.append(('tap', device.screenshots, (x, y)))
            device.taps.append((x, y))
            return (x, y)

        device.tap = fake_tap
        detect_results = iter([(800, 500), None, None])
        home_results = iter([True, True])
        with patch.object(reconnect_wf, 'detect_disconnect', side_effect=lambda _: next(detect_results, None)), \
                patch.object(reconnect_wf, 'handle_interrupt', return_value=None), \
                patch.object(reconnect_wf, 'is_home', side_effect=lambda _: next(home_results, False)), \
                patch.object(reconnect_wf, 'sleep_jitter'):
            res = reconnect_wf.reconnect(device, frame=_frame())
        self.assertEqual(res, 'HOME')
        self.assertEqual(events, [('tap', 0, (800, 500))])
        self.assertEqual(device.restarts, 0)

    def test_reconnect_retries_tap_after_interval_before_returning_home(self):
        device = _DummyDevice()
        now = [0.0]

        def fake_sleep(*_args, **_kwargs):
            now[0] += 1.0

        # Initial frame + 3 frames still disconnected (t=1,2,3 -> tap #2 at t=3) + 2 home frames
        detect_results = iter([(800, 500), (800, 500), (800, 500), (801, 501), None, None])
        home_results = iter([True, True])
        with patch.object(reconnect_wf, 'detect_disconnect', side_effect=lambda _: next(detect_results, None)), \
                patch.object(reconnect_wf, 'handle_interrupt', return_value=None), \
                patch.object(reconnect_wf, 'is_home', side_effect=lambda _: next(home_results, False)), \
                patch.object(reconnect_wf, 'sleep_jitter', side_effect=fake_sleep), \
                patch.object(reconnect_wf.time, 'monotonic', side_effect=lambda: now[0]):
            res = reconnect_wf.reconnect(device, frame=_frame(), max_taps=3, retry_interval=3.0)
        self.assertEqual(res, 'HOME')
        self.assertEqual(device.taps, [(800, 500), (801, 501)])
        self.assertEqual(device.restarts, 0)

    def test_reconnect_restarts_game_after_three_failed_taps(self):
        device = _DummyDevice()
        now = [0.0]

        def fake_sleep(*_args, **_kwargs):
            now[0] += 1.5

        # Phase 1: stays disconnected across 3 taps (t=0, t=3.0, t=6.0), then at t=9.0 triggers restart.
        # Phase 2 (after restart): returns HOME after 2 frames.
        def fake_detect(_frame_img):
            return (800, 500) if device.restarts == 0 else None

        def fake_home(_frame_img):
            return device.restarts == 1

        with patch.object(reconnect_wf, 'detect_disconnect', side_effect=fake_detect), \
                patch.object(reconnect_wf, 'handle_interrupt', return_value=None), \
                patch.object(reconnect_wf, 'is_home', side_effect=fake_home), \
                patch.object(reconnect_wf, 'sleep_jitter', side_effect=fake_sleep), \
                patch.object(reconnect_wf.time, 'monotonic', side_effect=lambda: now[0]):
            res = reconnect_wf.reconnect(device, timeout=45, frame=_frame(), max_taps=3, retry_interval=3.0)
        self.assertEqual(res, 'HOME')
        self.assertEqual(len(device.taps), 3)
        self.assertEqual(device.restarts, 1)
        # Should break into restart around ~9s instead of waiting out 45s timeout
        self.assertLess(now[0], 20.0)

    def test_reconnect_returns_timeout_when_still_disconnected_after_restart(self):
        device = _DummyDevice()
        now = [0.0]

        def fake_sleep(*_args, **_kwargs):
            now[0] += 3.0

        with patch.object(reconnect_wf, 'detect_disconnect', return_value=(800, 500)), \
                patch.object(reconnect_wf, 'handle_interrupt', return_value=None), \
                patch.object(reconnect_wf, 'is_home', return_value=False), \
                patch.object(reconnect_wf, 'sleep_jitter', side_effect=fake_sleep), \
                patch.object(reconnect_wf.time, 'monotonic', side_effect=lambda: now[0]):
            res = reconnect_wf.reconnect(device, timeout=45, frame=_frame(), max_taps=3, retry_interval=3.0)
        self.assertEqual(res, 'TIMEOUT')
        self.assertEqual(device.restarts, 1)
        self.assertEqual(len(device.taps), 6)

    def test_reconnect_restarts_on_loading_timeout_and_handles_restart_error(self):
        device = _DummyDevice()
        now = [0.0]

        def fake_sleep(*_args, **_kwargs):
            now[0] += 5.0

        def broken_restart():
            device.restarts += 1
            raise ValueError('游戏不在前台，不结束进程')

        device.restart_game = broken_restart
        detect_results = iter([(800, 500)])
        with patch.object(reconnect_wf, 'detect_disconnect', side_effect=lambda _: next(detect_results, None)), \
                patch.object(reconnect_wf, 'handle_interrupt', return_value=None), \
                patch.object(reconnect_wf, 'is_home', return_value=False), \
                patch.object(reconnect_wf, 'sleep_jitter', side_effect=fake_sleep), \
                patch.object(reconnect_wf.time, 'monotonic', side_effect=lambda: now[0]):
            res = reconnect_wf.reconnect(device, timeout=10, frame=_frame())
        self.assertEqual(res, 'TIMEOUT')
        self.assertEqual(device.restarts, 1)

    def test_sell_magic_item_retries_on_reconnect(self):
        device = _DummyDevice()
        screens = [
            {'state': 'INVENTORY', 'close': (1513, 111), 'items': {
                'wall_ring': {'target': (500, 400), 'gray': False, 'count_visible': True},
            }},
            {'state': 'UNKNOWN'},
            {'state': 'INVENTORY', 'close': (1513, 111), 'items': {
                'wall_ring': {'target': (500, 400), 'gray': True, 'count_visible': True},
            }},
            {'state': 'HOME'},
        ]
        it = iter(screens)
        with patch.object(sell_wf, 'detect_sell_magic_item', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(sell_wf, 'handle_interrupt', side_effect=[ReconnectedToHome('home')]), \
                patch.object(sell_wf, 'sleep_jitter'):
            res = sell_wf.sell_magic_item(device, items=['wall_ring'])
        self.assertEqual(res['state'], 'DONE')
        self.assertEqual(res['submitted'], {'wall_ring': 0})

    def test_buy_magic_item_and_verified_retry_on_reconnect(self):
        device = _DummyDevice()
        screens = [
            {'state': 'SHOP', 'close': (1384, 96), 'items': {
                'wall_ring': {'target': (600, 400), 'gray': False, 'count_visible': True},
            }},
            {'state': 'UNKNOWN'},
            {'state': 'SHOP', 'close': (1384, 96), 'items': {
                'wall_ring': {'target': (600, 400), 'gray': True, 'count_visible': True},
            }},
            {'state': 'HOME'},
        ]
        it = iter(screens)
        with patch.object(buy_wf, 'detect_buy_magic_item', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(buy_wf, 'remaining', return_value=1), \
                patch.object(buy_wf, 'medal_balance', return_value=500), \
                patch.object(buy_wf, 'handle_interrupt', side_effect=[ReconnectedToHome('home')]), \
                patch.object(buy_wf, 'sleep_jitter'):
            res = buy_wf.buy_verified(device, items=['wall_ring'])
        self.assertEqual(res['state'], 'DONE')
        self.assertEqual(res['submitted'], {'wall_ring': 0})

    def test_clan_games_skips_immediately_on_reconnect(self):
        device = _DummyDevice()
        screens = [
            {'state': 'BOARD', 'score': 0, 'max_score': 4000, 'has_active_task': False,
             'close': (1418, 56), 'active_card': (685, 255),
             'cards': [{'target': (1071, 257), 'task_id': 'destroy_mortar', 'label': '摧毁迫击炮',
                        'match_score': 0.99, 'matched': True, 'points': 600}]},
            {'state': 'UNKNOWN'},
        ]
        it = iter(screens)
        with patch.object(cg_wf, 'detect_clan_games', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(cg_wf, 'handle_interrupt', side_effect=ReconnectedToHome('home')), \
                patch.object(cg_wf, 'sleep_jitter'):
            res = cg_wf.run_clan_games(device, {'enabled': True, 'mode': 'accept', 'tasks': ['destroy_mortar']})
        self.assertEqual(res['status'], 'RECONNECTED')

    def test_capital_retries_on_reconnect(self):
        device = _DummyDevice()
        states = ['RAID_MAP', 'RAID_MAP', 'RAID_MAP', 'UNKNOWN', 'HOME', 'HOME', 'HOME']
        it = iter(states)
        with patch.object(capital_wf, 'capital_state', side_effect=lambda *a, **kw: next(it, 'HOME')), \
                patch.object(capital_wf, 'raid_chances', return_value=3), \
                patch.object(capital_wf, 'districts', return_value=[(50, (700, 400))]), \
                patch.object(capital_wf, 'balloon', return_value=(0, (300, 300))), \
                patch.object(capital_wf, 'zoom_out_home'), \
                patch.object(capital_wf, 'handle_interrupt', side_effect=[ReconnectedToHome('home')]), \
                patch.object(capital_wf, 'sleep_jitter'):
            res = capital_wf.raid_once(device, donate_threshold=None)
        self.assertEqual(res['status'], 'NO_CHANCES')

    def test_upgrade_walls_skips_immediately_on_reconnect(self):
        device = _DummyDevice()
        screens = [
            {'state': 'HOME', 'target': (1480, 820)},
            {'state': 'UNKNOWN'},
        ]
        it = iter(screens)
        resources = {
            'gold': {'amount': 10_000_000, 'ratio': 95},
            'elixir': {'amount': 10_000_000, 'ratio': 90},
        }
        with patch.object(wall_wf, 'detect_upgrade_wall', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(wall_wf, 'handle_interrupt', side_effect=ReconnectedToHome('home')), \
                patch.object(wall_wf, 'sleep_jitter'):
            res = wall_wf.upgrade_walls(device, resources, 80, 20)
        self.assertIsNone(res)

    def test_reinforcement_skips_immediately_on_reconnect(self):
        device = _DummyDevice()
        with patch.object(reinf_wf, 'detect_reinforcement', return_value={'state': 'UNKNOWN'}), \
                patch.object(reinf_wf, 'handle_interrupt', side_effect=ReconnectedToHome('home')):
            res = reinf_wf.handle_reinforcements(device, _frame(), donate=True, request=True)
        self.assertEqual(res, 'RECONNECTED')

    def test_cwl_medals_propagates_reconnect_without_recover_home(self):
        device = _DummyDevice()
        with patch.object(cwl_wf, 'detect_cwl_medal', return_value={'state': 'UNKNOWN'}), \
                patch.object(cwl_wf, 'handle_interrupt', side_effect=ReconnectedToHome('home')), \
                patch.object(cwl_wf, 'recover_home') as mock_recover, \
                patch.object(cwl_wf, 'sleep_jitter'):
            with self.assertRaises(ReconnectedToHome):
                cwl_wf.check_cwl_medals(device)
        mock_recover.assert_not_called()

    def test_search_opponent_restarts_search_on_reconnect(self):
        device = _DummyDevice()
        obs = [
            {'state': 'HOME'},
            {'state': 'UNKNOWN'},
            {'state': 'HOME'},
            {'state': 'SEARCH_MENU'},
            {'state': 'ARMY_CONFIRM'},
            {'state': 'OPPONENT_PREVIEW', 'multiplier': 1, 'loot': {'gold': 200000}},
        ]
        it = iter(obs)
        with patch.object(search_wf, 'inspect_opponent', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(search_wf, 'handle_interrupt', side_effect=[ReconnectedToHome('home')]), \
                patch.object(search_wf, 'deploy_once') as mock_deploy, \
                patch.object(search_wf, 'sleep_jitter'):
            res = search_wf.search_opponent(device, {'gold': 100000}, {})
        self.assertEqual(res['status'], 'DEPLOYED')
        mock_deploy.assert_called_once()

    def test_switch_account_retries_on_reconnect(self):
        device = _DummyDevice()
        screens = [
            {'state': 'ACCOUNTS'},
            {'state': 'UNKNOWN'},
            {'state': 'ACCOUNTS'},
        ]
        it = iter(screens)
        pages = iter([
            {'accounts': [], 'end': False, 'unreadable': False},
            {'accounts': [{'name': 'Acc1', 'target': (1300, 300)}], 'end': True, 'unreadable': False},
        ])
        with patch.object(account_wf, 'detect_account_screen', side_effect=lambda *a, **kw: next(it, {'state': 'UNKNOWN'})), \
                patch.object(account_wf, 'account_list', side_effect=lambda *a, **kw: next(pages)), \
                patch.object(account_wf, 'handle_interrupt', side_effect=[ReconnectedToHome('home')]), \
                patch.object(account_wf, 'sleep_jitter'):
            res = account_wf.switch_account(device, 'Acc1')
        self.assertEqual(res['state'], 'SUBMITTED')
        self.assertEqual(res['name'], 'Acc1')

    def test_adapters_skips_reconnected_task_and_runs_next_home_task(self):
        device = _DummyDevice()
        events = []
        queue = [{
            'ordinal': 1,
            'name': 'Acc1',
            'village': 'V1',
            'tasks': ['sell', 'home'],
            'sell_items': ['wall_ring'],
            'home': {
                'enabled': True, 'battles': 1, 'max_skips': 0,
                'gold': 100000, 'elixir': None, 'dark_elixir': None,
                'event_rewards': False, 'wall_threshold': None, 'wall_spend_percent': 20,
                'donate_reinforcements': False, 'request_reinforcements': False,
                'restart_after_deploy': False, 'advanced_search': {'enabled': False},
                'clan_games': {'enabled': False},
            },
        }]
        with patch.object(adapters, '_prepare_queue', return_value=(queue, 'Acc1')), \
                patch.object(adapters, '_enter_account', return_value=_frame()), \
                patch.object(adapters, '_read_home_snapshot', return_value=None), \
                patch.object(adapters, 'sell_magic_item', return_value={'state': 'RECONNECTED', 'submitted': {}, 'skipped': []}), \
                patch.object(adapters, 'search_opponent', return_value={'status': 'DEPLOYED'}) as mock_search, \
                patch.object(adapters, '_templates', return_value={}), \
                patch.object(adapters, 'recover_home') as mock_recover:
            status = adapters.execute(device, queue, lambda *a, **kw: events.append((a, kw)))
        self.assertEqual(status, 'partial')
        mock_search.assert_called_once()
        mock_recover.assert_not_called()

    def test_home_battle_reconnect_skips_to_next_battle(self):
        device = _DummyDevice()
        settings = {
            'battles': 2, 'max_skips': 0,
            'gold': 100000, 'elixir': None, 'dark_elixir': None,
            'event_rewards': False, 'wall_threshold': None, 'wall_spend_percent': 20,
            'donate_reinforcements': False, 'request_reinforcements': False,
            'restart_after_deploy': False, 'advanced_search': {'enabled': False},
            'clan_games': {'enabled': False},
        }
        outcomes = [{'status': 'RECONNECTED', 'phase': 'PREVIEW'}, {'status': 'DEPLOYED'}]
        with patch.object(adapters, 'search_opponent', side_effect=outcomes) as mock_search, \
                patch.object(adapters, '_templates', return_value={}):
            state, _, progress = adapters._home(device, settings, lambda *a, **kw: None)
        self.assertEqual(state, 'done')
        self.assertEqual(mock_search.call_count, 2)
        self.assertEqual(progress['completed_battles'], 1)


if __name__ == '__main__':
    unittest.main()
