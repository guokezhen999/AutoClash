import unittest
from unittest.mock import ANY, Mock, call, patch

from autoclash.runner import adapters
from autoclash.workflows import _common, account, battle, capital, launcher


class HomeEntryTest(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        for mock in (
            patch.object(_common, 'sleep_jitter'),
            patch.object(launcher, 'sleep_jitter'),
            patch.object(launcher, 'is_home', side_effect=lambda frame: frame.startswith('home')),
            patch.object(launcher, 'handle_interrupt', return_value=None),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_account_tasks_use_fresh_frame_after_one_pinch(self):
        for already_here in (True, False):
            with self.subTest(already_here=already_here), patch.object(
                account, '_run', return_value={'state': 'SUBMITTED'},
            ) as switch:
                self.device.reset_mock()
                self.device.screenshot.side_effect = ['loading', 'home_before', 'popup', 'home_after']
                frame = adapters._enter_account(self.device, 'test', already_here, Mock(), None, None)
                self.assertEqual(switch.call_count, int(not already_here))
                self.assertEqual(frame, 'home_after')
                self.assertEqual(self.device.method_calls, [
                    call.screenshot(), call.screenshot(),
                    call.zoom('out', center_jitter=ANY, radius_jitter=ANY, duration_jitter=ANY),
                    call.screenshot(), call.screenshot(),
                ])

    def test_battle_uses_zoomed_frame_for_reinforcements(self):
        self.device.screenshot.side_effect = ['home_before', 'home_after']
        with patch.object(battle.reinforcement, 'handle_reinforcements') as reinforce:
            battle.finish_battle(self.device, request_reinforcements=True)
        self.device.zoom.assert_called_once()
        self.assertEqual(reinforce.call_args.args, (self.device, 'home_after'))

    def test_passive_home_check_does_not_zoom(self):
        self.device.screenshot.return_value = 'home'
        self.assertEqual(launcher.wait_home(self.device), 'home')
        self.device.zoom.assert_not_called()

    def test_capital_restart_only_zooms_if_it_lands_at_home(self):
        with (
            patch.object(capital, 'sleep_jitter'),
            patch.object(capital, 'capital_state', side_effect=['RAID_MAP', 'HOME', 'HOME']),
        ):
            self.device.screenshot.side_effect = ['map', 'home_before', 'home_after']
            self.assertEqual(capital._wait(self.device, capital.START_STATES, zoom_on_home=True), 'map')
            self.device.zoom.assert_not_called()
            self.assertEqual(capital._wait(self.device, capital.START_STATES, zoom_on_home=True), 'home_after')
            self.device.zoom.assert_called_once()
