import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from pydantic import ValidationError

from autoclash.runner import adapters
from autoclash.vision.home import resources_below_ratio
from autoclash.web.schemas import DonateStart
from autoclash.web.store import Conflict, Store
from autoclash.workflows import reinforcement


def _frame(fill=0):
    return np.full((900, 1600, 3), fill, dtype=np.uint8)


class FakeClock:
    def __init__(self, start=0.0):
        self.now = start

    def monotonic(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class ResourcesBelowRatioTest(unittest.TestCase):
    def test_filters_only_below_threshold_keys(self):
        res = {
            'gold': {'amount': 100, 'ratio': 5.0},
            'elixir': {'amount': 100, 'ratio': 19.9},
            'dark_elixir': {'amount': 100, 'ratio': 20.0},
        }
        self.assertEqual(resources_below_ratio(res, 20), ['elixir'])
        self.assertEqual(resources_below_ratio(res, None), [])
        self.assertEqual(resources_below_ratio(None, 20), [])
        self.assertEqual(resources_below_ratio(res, 25, keys=('gold', 'elixir', 'dark_elixir')),
                         ['gold', 'elixir', 'dark_elixir'])


class DonateLoopTest(unittest.TestCase):
    def test_donates_and_closes_chat_at_deadline(self):
        clock = FakeClock()
        f_chat = _frame(10)
        f_dialog = _frame(20)
        f_home = _frame(30)

        device = MagicMock()
        device.screenshot.side_effect = [f_chat, f_dialog, f_chat, f_home]

        def detect(frame):
            if frame is f_dialog:
                return {'state': 'DONATION_DIALOG', 'close': (350, 450), 'cards': [(900, 500)]}
            if frame is f_home:
                return {'state': 'HOME', 'target': (80, 450)}
            return {'state': 'CASTLE_READY', 'close': (650, 400), 'target': (540, 840)}

        on_donated = MagicMock()
        buttons_calls = {'n': 0}

        def fake_buttons(_frame):
            buttons_calls['n'] += 1
            return [(450, 600)] if buttons_calls['n'] <= 2 else []

        def fake_sleep(seconds, _jitter=0):
            clock.advance(seconds)

        def fake_tap(*_args, **_kwargs):
            clock.advance(0.1)

        device.tap.side_effect = fake_tap

        with (
            patch.object(reinforcement.time, 'monotonic', side_effect=clock.monotonic),
            patch.object(reinforcement, 'sleep_jitter', side_effect=fake_sleep),
            patch.object(reinforcement, 'detect_reinforcement', side_effect=detect),
            patch.object(reinforcement, 'donation_buttons', side_effect=fake_buttons),
            patch.object(reinforcement, 'read_home_resources', return_value={
                'gold': {'ratio': 50.0}, 'elixir': {'ratio': 50.0}, 'dark_elixir': {'ratio': 50.0},
            }),
        ):
            def detect_with_end(frame):
                if buttons_calls['n'] >= 2 and frame is f_chat:
                    clock.advance(10.0)
                return detect(frame)

            with patch.object(reinforcement, 'detect_reinforcement', side_effect=detect_with_end):
                reinforcement.donate_loop(
                    device,
                    deadline=5.0,
                    resource_threshold=20,
                    on_donated=on_donated,
                    poll_interval=2.0,
                )

        on_donated.assert_called_once_with({'taps': 1, 'requests': 1, 'unfillable_ys': []})

    def test_unfillable_request_is_skipped_until_chat_changes(self):
        clock = FakeClock()
        f_chat_a = _frame(10)
        f_chat_b = _frame(80)
        f_dialog = _frame(20)
        f_home = _frame(30)
        device = MagicMock()
        frames = [f_chat_a, f_dialog, f_chat_a, f_chat_a, f_chat_b, f_dialog, f_chat_b, f_home]
        device.screenshot.side_effect = frames

        seen_dialogs = {'n': 0}

        def detect(frame):
            if frame is f_dialog:
                seen_dialogs['n'] += 1
                return {'state': 'DONATION_DIALOG', 'close': (350, 450), 'cards': []}
            if frame is f_home:
                return {'state': 'HOME', 'target': (80, 450)}
            return {'state': 'CASTLE_READY', 'close': (650, 400), 'target': (540, 840)}

        def fake_sleep(seconds, _jitter=0):
            clock.advance(seconds)

        with (
            patch.object(reinforcement.time, 'monotonic', side_effect=clock.monotonic),
            patch.object(reinforcement, 'sleep_jitter', side_effect=fake_sleep),
            patch.object(reinforcement, 'detect_reinforcement', side_effect=detect),
            patch.object(reinforcement, 'donation_buttons', return_value=[(450, 600)]),
            patch.object(reinforcement, 'read_home_resources', return_value=None),
        ):
            reinforcement.donate_loop(
                device,
                deadline=3.5,
                poll_interval=2.0,
                unfillable_cooldown=25.0,
            )

        # Opened once on f_chat_a, skipped on unchanged f_chat_a, retried once chat changed to f_chat_b.
        self.assertEqual(seen_dialogs['n'], 2)

    def test_low_resource_farming_pauses_after_limit_or_skip(self):
        for outcome in ('limit', 'skipped'):
            with self.subTest(outcome=outcome):
                self._check_farm_cooldown(outcome)

    def _check_farm_cooldown(self, outcome):
        clock = FakeClock()
        f_chat = _frame(10)
        f_home = _frame(30)
        device = MagicMock()
        device.screenshot.side_effect = [f_chat, f_home, f_home, f_chat, f_chat, f_home]

        def detect(frame):
            if frame is f_home:
                return {'state': 'HOME', 'target': (80, 450)}
            return {'state': 'CASTLE_READY', 'close': (650, 400), 'target': (540, 840)}

        farm_calls = []

        def on_need_farm(low, _res):
            farm_calls.append(low)
            clock.advance(1.0)
            return outcome

        def fake_sleep(seconds, _jitter=0):
            clock.advance(seconds)

        with (
            patch.object(reinforcement.time, 'monotonic', side_effect=clock.monotonic),
            patch.object(reinforcement, 'sleep_jitter', side_effect=fake_sleep),
            patch.object(reinforcement, 'detect_reinforcement', side_effect=detect),
            patch.object(reinforcement, 'donation_buttons', return_value=[]),
            patch.object(reinforcement, 'read_home_resources', return_value={
                'gold': {'ratio': 50.0}, 'elixir': {'ratio': 10.0}, 'dark_elixir': {'ratio': 50.0},
            }),
        ):
            reinforcement.donate_loop(
                device,
                deadline=2.5,
                resource_threshold=20,
                on_need_farm=on_need_farm,
                poll_interval=2.0,
                farm_cooldown=60.0,
            )

        self.assertEqual(farm_calls, [['elixir']])

    def test_interrupt_counter_resets_after_healthy_chat(self):
        clock = FakeClock()
        f_chat = _frame(10)
        f_unknown = _frame(50)
        f_home = _frame(30)
        device = MagicMock()
        seq = []
        for _ in range(4):
            seq.extend([f_unknown, f_chat])
        seq.append(f_home)
        device.screenshot.side_effect = seq

        def detect(frame):
            if frame is f_unknown:
                return {'state': 'UNKNOWN'}
            if frame is f_home:
                return {'state': 'HOME', 'target': (80, 450)}
            return {'state': 'CASTLE_READY', 'close': (650, 400), 'target': (540, 840)}

        def fake_interrupt(_device, _frame, record=None, counters=None):
            counters['reconnect'] = counters.get('reconnect', 0) + 1
            if counters['reconnect'] > 3:
                raise ValueError('should not exceed limit after reset')
            clock.advance(1.0)
            return 'DISCONNECT'

        with (
            patch.object(reinforcement.time, 'monotonic', side_effect=clock.monotonic),
            patch.object(reinforcement, 'sleep_jitter', side_effect=lambda s, _j=0: clock.advance(s)),
            patch.object(reinforcement, 'detect_reinforcement', side_effect=detect),
            patch.object(reinforcement, 'handle_interrupt', side_effect=fake_interrupt),
            patch.object(reinforcement, 'donation_buttons', return_value=[]),
            patch.object(reinforcement, 'read_home_resources', return_value=None),
        ):
            reinforcement.donate_loop(device, deadline=4.0, poll_interval=0.5)


class ExecuteDonateTest(unittest.TestCase):
    def test_switches_accounts_and_reuses_home_with_safe_overrides(self):
        queue = [
            {
                'id': 1, 'name': 'acc1', 'village': 'v1', 'ordinal': 1, 'tasks': ['donate'],
                'duration_minutes': 2, 'resource_threshold': 20, 'skip_storage_ratio': 15,
                'home': {
                    'enabled': True, 'battles': 2, 'max_skips': 5,
                    'gold': None, 'elixir': None, 'dark_elixir': None,
                    'wall_threshold': 50, 'wall_spend_percent': 20,
                    'event_rewards': False, 'donate_reinforcements': True,
                    'request_reinforcements': True, 'restart_after_deploy': False,
                },
            },
            {
                'id': 2, 'name': 'acc2', 'village': 'v2', 'ordinal': 2, 'tasks': ['donate'],
                'duration_minutes': 1, 'resource_threshold': 20, 'skip_storage_ratio': 90,
                'home': {
                    'enabled': True, 'battles': 1, 'max_skips': 3,
                    'gold': 500000, 'elixir': None, 'dark_elixir': None,
                    'wall_threshold': None, 'wall_spend_percent': 20,
                    'event_rewards': False, 'donate_reinforcements': False,
                    'request_reinforcements': True, 'restart_after_deploy': False,
                },
            },
        ]
        events = []
        entered = []
        home_calls = []

        def emit(state, message, ordinal=None, task=None, details=None):
            events.append((state, message, ordinal, task, details))

        def fake_enter(_device, name, already_here, *_args):
            entered.append((name, already_here))
            return _frame(0)

        def fake_loop(_device, *, deadline, resource_threshold, on_resources, on_need_farm, on_donated, **_kwargs):
            self.assertEqual(resource_threshold, 20)
            on_donated({'taps': 4, 'requests': 2, 'unfillable_ys': []})
            on_need_farm(['elixir'], {'elixir': {'ratio': 10.0}})

        def fake_home(_device, settings, report, *, skip_storage_ratio, stats, deadline, **_kwargs):
            home_calls.append((settings, skip_storage_ratio, deadline))
            stats['home_attacks'] += 1
            report('running', '已回营', {'home_attacks': stats['home_attacks']})
            return 'done', '完成 1 场家乡进攻', {'home_attacks': stats['home_attacks']}

        with (
            patch.object(adapters, '_prepare_queue', return_value=(queue, 'acc1')),
            patch.object(adapters, '_enter_account', side_effect=fake_enter),
            patch.object(adapters, '_read_home_snapshot', return_value=None),
            patch.object(adapters, 'donate_loop', side_effect=fake_loop),
            patch.object(adapters, '_home', side_effect=fake_home),
        ):
            status = adapters.execute_donate(MagicMock(), queue, emit, loop_count=1)

        self.assertEqual(status, 'done')
        self.assertEqual(entered, [('acc1', True), ('acc2', False)])
        # acc1: wall_threshold disabled, donate/request disabled, fallback elixir=0, skip_storage_ratio >= threshold
        acc1_settings, acc1_skip, _ = home_calls[0]
        self.assertIsNone(acc1_settings['wall_threshold'])
        self.assertFalse(acc1_settings['donate_reinforcements'])
        self.assertFalse(acc1_settings['request_reinforcements'])
        self.assertEqual(acc1_settings['elixir'], 0)
        self.assertEqual(acc1_skip, 20)
        # acc2 keeps configured gold minimum and higher skip ratio
        acc2_settings, acc2_skip, _ = home_calls[1]
        self.assertEqual(acc2_settings['gold'], 500000)
        self.assertEqual(acc2_skip, 90)
        # Final done events retain both donation and home attack counts
        done_tasks = [e for e in events if e[0] == 'done' and e[3] == 'donate']
        self.assertEqual(len(done_tasks), 2)
        self.assertEqual(done_tasks[0][4]['donations'], 2)
        self.assertEqual(done_tasks[0][4]['donation_taps'], 4)
        self.assertEqual(done_tasks[0][4]['home_attacks'], 1)


class DonateStoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:')
        self.addCleanup(self.store.db.close)
        self.store.devices({'dev1': {'model': 'MuMu', 'state': 'device'}})
        self.store._save_scan('dev1', 'scan1', {
            'state': 'DONE',
            'accounts': [
                {'name': 'id1', 'village': 'V1'},
                {'name': 'id2', 'village': 'V2'},
            ],
        })
        self.data = self.store.accounts('dev1')
        self.ids = [a['id'] for a in self.data['accounts']]

    def test_schema_rejects_duplicate_and_invalid_values(self):
        with self.assertRaises(ValidationError):
            DonateStart(
                scan_id='scan1',
                config_version=self.data['config_version'],
                accounts=[
                    {'account_id': self.ids[0], 'duration_minutes': 10},
                    {'account_id': self.ids[0], 'duration_minutes': 20},
                ],
            )
        with self.assertRaises(ValidationError):
            DonateStart(
                scan_id='scan1',
                config_version=self.data['config_version'],
                resource_threshold=101,
                accounts=[{'account_id': self.ids[0], 'duration_minutes': 10}],
            )

    def test_create_progress_and_log(self):
        start = DonateStart(
            scan_id='scan1',
            config_version=self.data['config_version'],
            resource_threshold=25,
            loop_count=2,
            accounts=[
                {'account_id': self.ids[1], 'duration_minutes': 45},
                {'account_id': self.ids[0], 'duration_minutes': 15},
            ],
        )
        job = self.store.create('dev1', start)
        self.assertEqual(job['kind'], 'donate')
        self.assertEqual(job['loop_count'], 2)
        self.assertEqual(len(job['account_directory']), 2)
        # Queue preserves device order with per-account duration.
        self.assertEqual([a['name'] for a in job['queue']], ['id1', 'id2'])
        self.assertEqual([a['duration_minutes'] for a in job['queue']], [15, 45])

        progress = self.store.progress(job['run_id'])
        self.assertEqual(progress['resource_threshold'], 25)
        self.assertEqual([a['duration_minutes'] for a in progress['accounts']], [15, 45])

        log_text = self.store.format_run_log(job['run_id'])
        self.assertIn('捐兵专用', log_text)
        self.assertIn('资源低于 25% 时进攻', log_text)

    def test_reject_unknown_account(self):
        start = DonateStart(
            scan_id='scan1',
            config_version=self.data['config_version'],
            accounts=[{'account_id': 99999, 'duration_minutes': 10}],
        )
        with self.assertRaises(Conflict):
            self.store.create('dev1', start)
