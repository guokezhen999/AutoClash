import unittest
from unittest.mock import Mock, call, patch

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
