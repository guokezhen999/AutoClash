from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import cv2

from autoclash.runner import adapters
from autoclash.runner.queue import build_queue
from autoclash.vision.opponent import inspect_ranked
from autoclash.web.schemas import Changes, Patch, Start
from autoclash.web.store import Store
from autoclash.workflows import search_opponent as search
from autoclash.workflows.battle import BattleDisconnected, MissingDeploymentArea


RANK_WAR_DIR = Path('cache/pipeline/rank_war')


class RankedVisionTest(unittest.TestCase):
    @unittest.skipUnless(RANK_WAR_DIR.is_dir(), 'rank_war sample screenshots not present')
    def test_sample_screenshots_states(self):
        expected = [
            ('20261231_170511_310877.png', 'RANKED_SIGNUP'),
            ('20261231_170514_614175.png', 'RANKED_SIGNUP_CONFIRM'),
            ('20261231_170518_856026.png', 'RANKED_REGISTERED'),
            ('20261231_170916_374034.png', 'HOME'),
            ('20261231_171635_055653.png', 'RANKED_READY'),
            ('20261231_171638_712167.png', 'ARMY_CONFIRM'),
            ('20261231_171642_892698.png', 'RANKED_ATTACK_CONFIRM'),
            ('20261231_171649_340639.png', 'SEARCHING'),
        ]
        for filename, expected_state in expected:
            path = RANK_WAR_DIR / filename
            if not path.is_file():
                self.skipTest(f'missing sample {path}')
            frame = cv2.imread(str(path))
            result = inspect_ranked(frame)
            self.assertEqual(result['state'], expected_state, msg=filename)


class AttackRankedWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.device.screenshot.return_value.shape = (900, 1600, 3)
        self.now = 0.0
        self.deploy = Mock()
        self.abort = Mock()
        self.finish = Mock()
        self.inspect = Mock()
        self.wait_home = Mock()
        patches = patch.multiple(
            search,
            inspect_ranked=self.inspect,
            deploy_once=self.deploy,
            _abort_battle=self.abort,
            finish_battle=self.finish,
            wait_home=self.wait_home,
            handle_interrupt=Mock(return_value=None),
            time=Mock(monotonic=lambda: self.now),
            sleep_jitter=self.sleep,
        )
        patches.start()
        self.addCleanup(patches.stop)

    def sleep(self, seconds, jitter):
        self.now += seconds

    def test_signup_confirms_dismisses_and_skips(self):
        self.inspect.side_effect = [
            {'state': 'HOME'},
            {'state': 'RANKED_SIGNUP', 'button': (697, 670)},
            {'state': 'RANKED_SIGNUP_CONFIRM', 'confirm_button': (1095, 712)},
            {'state': 'RANKED_REGISTERED'},
        ]
        result = search.attack_ranked(self.device, {})
        self.assertEqual(result, {'status': 'RANKED_REGISTERED', 'phase': 'MENU'})
        self.assertEqual(self.device.tap.call_args_list, [
            call(103, 781, jitter=search.ATTACK_JITTER),
            call(697, 670, jitter=search.BUTTON_JITTER),
            call(1095, 712, jitter=search.BUTTON_JITTER),
            call(1500, 565, jitter=search.BUTTON_JITTER),
        ])
        self.wait_home.assert_called_once_with(self.device, timeout=10, record=None)
        self.deploy.assert_not_called()

    def test_already_registered_dismisses_and_skips(self):
        self.inspect.side_effect = [
            {'state': 'HOME'},
            {'state': 'RANKED_REGISTERED'},
        ]
        result = search.attack_ranked(self.device, {})
        self.assertEqual(result, {'status': 'RANKED_REGISTERED', 'phase': 'MENU'})
        self.assertEqual(self.device.tap.call_args_list, [
            call(103, 781, jitter=search.ATTACK_JITTER),
            call(1500, 565, jitter=search.BUTTON_JITTER),
        ])
        self.deploy.assert_not_called()

    def test_unavailable_requires_two_samples_before_skipping(self):
        self.inspect.side_effect = [
            {'state': 'HOME'},
            {'state': 'RANKED_UNAVAILABLE'},
            {'state': 'RANKED_UNAVAILABLE'},
        ]
        result = search.attack_ranked(self.device, {})
        self.assertEqual(result, {'status': 'RANKED_UNAVAILABLE', 'phase': 'MENU'})
        self.assertEqual(self.device.tap.call_args_list, [
            call(103, 781, jitter=search.ATTACK_JITTER),
            call(1500, 565, jitter=search.BUTTON_JITTER),
        ])
        self.deploy.assert_not_called()

    def test_ranked_entry_reuses_deploy_once_without_searching(self):
        self.inspect.side_effect = [
            {'state': 'HOME'},
            {'state': 'RANKED_READY', 'button': (697, 670)},
            {'state': 'ARMY_CONFIRM', 'attack_button': (1413, 803)},
            {'state': 'RANKED_ATTACK_CONFIRM', 'confirm_button': (960, 600)},
            {'state': 'SEARCHING'},
            {'state': 'IN_BATTLE'},
            {'state': 'IN_BATTLE'},
        ]
        result = search.attack_ranked(
            self.device, {'barb': 'tpl'},
            event_rewards=True,
            request_reinforcements=False,
            donate_reinforcements=False,
            restart_after_deploy=True,
            deploy_units=['barb'],
            siege_priority=['飞艇'],
        )
        self.assertEqual(result, {'status': 'DEPLOYED', 'phase': 'BATTLE'})
        self.assertEqual(self.device.tap.call_args_list, [
            call(103, 781, jitter=search.ATTACK_JITTER),
            call(697, 670, jitter=search.BUTTON_JITTER),
            call(1413, 803, jitter=search.BUTTON_JITTER),
            call(960, 600, jitter=search.BUTTON_JITTER),
        ])
        self.deploy.assert_called_once()
        kwargs = self.deploy.call_args.kwargs
        self.assertTrue(kwargs['event_rewards'])
        self.assertFalse(kwargs['request_reinforcements'])
        self.assertFalse(kwargs['donate_reinforcements'])
        self.assertTrue(kwargs['restart_after_deploy'])
        self.assertEqual(kwargs['deploy_units'], ['barb'])
        self.assertEqual(kwargs['siege_priority'], ['飞艇'])

    def test_missing_deployment_area_aborts_and_fails(self):
        self.inspect.side_effect = [{'state': 'IN_BATTLE'}, {'state': 'IN_BATTLE'}]
        self.deploy.side_effect = MissingDeploymentArea('no area')
        result = search.attack_ranked(self.device, {})
        self.assertEqual(result['status'], 'DEPLOY_FAILED')
        self.abort.assert_called_once()

    def test_disconnect_after_deploy_finishes_battle(self):
        self.inspect.side_effect = [{'state': 'IN_BATTLE'}, {'state': 'IN_BATTLE'}]
        self.deploy.side_effect = BattleDisconnected('frame', deployed=True)
        with patch.object(search, 'reconnect', return_value='HOME'), patch.object(search, 'consume_reconnect'):
            result = search.attack_ranked(self.device, {}, request_reinforcements=False)
        self.assertEqual(result, {'status': 'DEPLOYED', 'phase': 'BATTLE'})
        self.finish.assert_called_once_with(
            self.device, None, request_reinforcements=False, donate_reinforcements=False,
        )


class HomeRankedIntegrationTest(unittest.TestCase):
    def _base_settings(self, **overrides):
        base = dict(
            enabled=True,
            regular_enabled=True,
            ranked_enabled=True,
            ranked_battles=1,
            battles=1,
            max_skips=5,
            gold=100,
            elixir=None,
            dark_elixir=None,
            event_rewards=False,
            donate_reinforcements=True,
            request_reinforcements=True,
            restart_after_deploy=False,
        )
        base.update(overrides)
        return base

    def test_runs_ranked_first_then_regular_and_requests_reinforcements_after_regular(self):
        order = []
        device = Mock()
        stats = dict(home_attacks=0, resources={'gold': {'amount': 100, 'ratio': 20}})

        def fake_ranked(dev, templates, **kwargs):
            order.append(('ranked', kwargs['request_reinforcements'], kwargs['donate_reinforcements']))
            return {'status': 'DEPLOYED', 'phase': 'BATTLE'}

        def fake_regular(dev, minimums, templates, **kwargs):
            order.append(('regular', kwargs['request_reinforcements'], kwargs['donate_reinforcements']))
            return {'status': 'DEPLOYED', 'phase': 'BATTLE'}

        with (
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, '_read_home_snapshot', return_value=stats['resources']),
            patch.object(adapters, 'attack_ranked', side_effect=fake_ranked),
            patch.object(adapters, 'search_opponent', side_effect=fake_regular),
            patch.object(adapters.reinforcement, 'handle_reinforcements') as reinforce,
        ):
            state, msg, details = adapters._home(device, self._base_settings(), Mock(), stats=stats)

        self.assertEqual(state, 'done')
        self.assertIn('排位战', msg)
        self.assertEqual(details['home_attacks'], 2)
        self.assertEqual(order, [
            ('ranked', False, False),
            ('regular', True, True),
        ])
        reinforce.assert_not_called()

    def test_ranked_signup_skips_ranked_and_continues_to_regular(self):
        device = Mock()
        stats = dict(home_attacks=0, resources={'gold': {'amount': 100, 'ratio': 20}})
        with (
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, '_read_home_snapshot', return_value=stats['resources']),
            patch.object(adapters, 'attack_ranked', return_value={'status': 'RANKED_REGISTERED', 'phase': 'MENU'}) as ranked,
            patch.object(adapters, 'search_opponent', return_value={'status': 'DEPLOYED', 'phase': 'BATTLE'}) as regular,
        ):
            state, _, details = adapters._home(device, self._base_settings(ranked_battles=3), Mock(), stats=stats)

        self.assertEqual(state, 'done')
        self.assertEqual(ranked.call_count, 1)
        self.assertEqual(regular.call_count, 1)
        self.assertEqual(details['home_attacks'], 1)

    def test_flushes_deferred_reinforcement_when_regular_skipped_by_storage_full(self):
        device = Mock()
        full_res = {'gold': {'amount': 100, 'ratio': 95}, 'elixir': {'amount': 100, 'ratio': 95}}
        stats = dict(home_attacks=0, resources=full_res)
        with (
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, '_read_home_snapshot', return_value=full_res),
            patch.object(adapters, 'attack_ranked', return_value={'status': 'DEPLOYED', 'phase': 'BATTLE'}),
            patch.object(adapters, 'search_opponent') as regular,
            patch.object(adapters, 'wait_home', return_value='home_frame') as wait_home,
            patch.object(adapters.reinforcement, 'handle_reinforcements') as reinforce,
        ):
            state, _, details = adapters._home(
                device, self._base_settings(), Mock(), skip_storage_ratio=90, stats=stats,
            )

        self.assertEqual(state, 'full')
        self.assertEqual(details['home_attacks'], 1)
        regular.assert_not_called()
        wait_home.assert_called_once()
        reinforce.assert_called_once_with(device, 'home_frame', donate=True, request=True, record=None)

    def test_ranked_only_requests_reinforcements_directly_and_skips_regular(self):
        device = Mock()
        stats = dict(home_attacks=0, resources={'gold': {'amount': 100, 'ratio': 20}})
        with (
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, '_read_home_snapshot', return_value=stats['resources']),
            patch.object(adapters, 'attack_ranked', return_value={'status': 'DEPLOYED', 'phase': 'BATTLE'}) as ranked,
            patch.object(adapters, 'search_opponent') as regular,
        ):
            state, msg, details = adapters._home(
                device, self._base_settings(regular_enabled=False), Mock(), stats=stats,
            )

        self.assertEqual(state, 'done')
        self.assertIn('完成 1 场排位战', msg)
        self.assertEqual(details['home_attacks'], 1)
        self.assertTrue(ranked.call_args.kwargs['request_reinforcements'])
        self.assertTrue(ranked.call_args.kwargs['donate_reinforcements'])
        regular.assert_not_called()

    def test_ranked_only_registered_returns_skipped(self):
        device = Mock()
        with (
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, 'attack_ranked', return_value={'status': 'RANKED_REGISTERED', 'phase': 'MENU'}),
            patch.object(adapters, 'search_opponent') as regular,
        ):
            state, msg, _ = adapters._home(
                device, self._base_settings(regular_enabled=False), Mock(),
            )

        self.assertEqual(state, 'skipped')
        self.assertIn('已报名', msg)
        regular.assert_not_called()


class RankedQueueAndStoreTest(unittest.TestCase):
    def _account(self, **home_overrides):
        home = dict(
            enabled=True,
            regular_enabled=True,
            ranked_enabled=False,
            ranked_battles=1,
            battles=1,
            max_skips=0,
            gold=None,
            elixir=None,
            dark_elixir=None,
        )
        home.update(home_overrides)
        return dict(
            name='Acc1', selected=True, sell=False, buy=False, capital=False, home=home,
        )

    def test_queue_allows_ranked_only_without_resource_thresholds(self):
        queue = build_queue([self._account(regular_enabled=False, ranked_enabled=True)])
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue[0]['tasks'], ['home'])

    def test_queue_rejects_home_enabled_with_both_modes_disabled(self):
        with self.assertRaisesRegex(ValueError, '至少开启排位战或普通家乡进攻'):
            build_queue([self._account(regular_enabled=False, ranked_enabled=False)])

    def test_store_persists_ranked_settings_and_caps_on_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'db.sqlite')
            self.addCleanup(store.db.close)
            store.devices({'dev1': {'model': 'M1', 'state': 'device'}})
            scan_run = store.create('dev1', None)
            store.finish(scan_run['run_id'], 'done', 'ok', scan={
                'state': 'DONE',
                'accounts': [{'name': 'Acc1', 'village': 'V1', 'town_hall': 16}],
            })
            data = store.accounts('dev1')
            acc = data['accounts'][0]
            self.assertTrue(acc['home']['regular_enabled'])
            self.assertFalse(acc['home']['ranked_enabled'])
            self.assertEqual(acc['home']['ranked_battles'], 1)

            store.patch('dev1', Patch(
                config_version=data['config_version'],
                account_ids=[acc['id']],
                changes=Changes(selected=True, home={
                    'enabled': True,
                    'regular_enabled': False,
                    'ranked_enabled': True,
                    'ranked_battles': 3,
                    'restart_after_deploy': True,
                }),
            ))
            updated = store.accounts('dev1')
            home = updated['accounts'][0]['home']
            self.assertFalse(home['regular_enabled'])
            self.assertTrue(home['ranked_enabled'])
            self.assertEqual(home['ranked_battles'], 3)

            run = store.create('dev1', Start(
                scan_id=updated['scan_id'], config_version=updated['config_version'],
            ))
            self.assertEqual(run['queue'][0]['home']['ranked_battles'], 1)


if __name__ == '__main__':
    unittest.main()
