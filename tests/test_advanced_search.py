import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

from autoclash.runner import adapters
from autoclash.runner.queue import build_queue
from autoclash.web.schemas import DonateStart, Patch
from autoclash.web.store import Store


class AdvancedSearchSchemaAndQueueTest(unittest.TestCase):
    def test_patch_validation_accepts_valid_and_rejects_invalid(self):
        valid = Patch(
            config_version=0,
            account_ids=[1],
            changes={
                'home': {
                    'advanced_search': {
                        'enabled': True,
                        'weighted': {'enabled': True, 'dark_weight': 10.5, 'threshold': 1500000},
                        'combo': {'enabled': True, 'gold_elixir_threshold': 1000000, 'dark_elixir_threshold': 10000},
                    }
                }
            },
        )
        self.assertEqual(valid.changes.home.advanced_search.weighted.dark_weight, 10.5)

        toggle_only = Patch(
            config_version=0,
            account_ids=[1],
            changes={'home': {'advanced_search': {'enabled': False}}},
        )
        self.assertFalse(toggle_only.changes.home.advanced_search.enabled)

        with self.assertRaises(ValidationError):
            Patch(config_version=0, account_ids=[1], changes={'home': {'advanced_search': {}}})

        with self.assertRaises(ValidationError):
            Patch(
                config_version=0,
                account_ids=[1],
                changes={'home': {'advanced_search': {'weighted': {'enabled': True, 'dark_weight': True, 'threshold': 100}}}},
            )

        with self.assertRaises(ValidationError):
            Patch(
                config_version=0,
                account_ids=[1],
                changes={'home': {'advanced_search': {'weighted': {'enabled': True, 'dark_weight': -1, 'threshold': 100}}}},
            )

        with self.assertRaises(ValidationError):
            Patch(
                config_version=0,
                account_ids=[1],
                changes={'home': {'advanced_search': {'weighted': {'enabled': True, 'dark_weight': 10}}}},
            )

        with self.assertRaises(ValidationError):
            Patch(
                config_version=0,
                account_ids=[1],
                changes={'home': {'advanced_search': {'combo': {'enabled': True, 'gold_elixir_threshold': 1000}}}},
            )

    def _account(self, home):
        return {
            'id': 1, 'name': 'Acc1', 'selected': True,
            'sell': False, 'buy': False, 'capital': False,
            'home': {'enabled': True, 'gold': None, 'elixir': None, 'dark_elixir': None, **home},
        }

    def test_build_queue_allows_advanced_only_and_rejects_invalid(self):
        adv_ok = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 100, 'threshold': 1500000},
            'combo': {'enabled': False},
        }
        queue = build_queue([self._account({'advanced_search': adv_ok})])
        self.assertEqual(len(queue), 1)

        with self.assertRaises(ValueError):
            build_queue([self._account({'advanced_search': {'enabled': False}})])

        with self.assertRaises(ValueError):
            build_queue([self._account({'advanced_search': {'enabled': True}})])


class AdvancedSearchStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.db_path = Path(self.tmpdir.name) / 'test.db'

    def _seed_store(self):
        store = Store(self.db_path)
        store.devices({'dev1': {'model': 'M1', 'state': 'device'}, 'dev2': {'model': 'M2', 'state': 'device'}})
        store._save_scan('dev1', 'scan1', {'state': 'DONE', 'accounts': [{'name': 'Alpha'}]})
        store.db.commit()
        return store

    def test_partial_patch_preserves_rules_and_migrate_copies(self):
        store = self._seed_store()
        data = store.accounts('dev1')
        acc_id = data['accounts'][0]['id']
        version = data['config_version']

        store.patch('dev1', Patch(
            config_version=version,
            account_ids=[acc_id],
            changes={
                'home': {
                    'advanced_search': {
                        'enabled': True,
                        'weighted': {'enabled': True, 'dark_weight': 12.5, 'threshold': 1200000},
                        'combo': {'enabled': True, 'gold_elixir_threshold': 900000, 'dark_elixir_threshold': 8000},
                    }
                }
            },
        ))
        version += 1

        # Toggle enabled off without sending weighted/combo -> saved rules must remain intact
        store.patch('dev1', Patch(
            config_version=version,
            account_ids=[acc_id],
            changes={'home': {'advanced_search': {'enabled': False}}},
        ))
        adv = store.accounts('dev1')['accounts'][0]['home']['advanced_search']
        self.assertFalse(adv['enabled'])
        self.assertEqual(adv['weighted'], {'enabled': True, 'dark_weight': 12.5, 'threshold': 1200000})
        self.assertEqual(adv['combo'], {'enabled': True, 'gold_elixir_threshold': 900000, 'dark_elixir_threshold': 8000})

        # Migrate to dev2 preserves advanced_search
        store.migrate('dev1', 'dev2')
        migrated_adv = store.accounts('dev2')['accounts'][0]['home']['advanced_search']
        self.assertEqual(migrated_adv, adv)

        # Config edits remain allowed when device is disconnected (detected={})
        devices = store.devices({})
        dev1 = next(item for item in devices if item['serial'] == 'dev1')
        self.assertEqual(dev1['state'], 'disconnected')
        store.patch('dev1', Patch(
            config_version=store.accounts('dev1')['config_version'],
            account_ids=[acc_id],
            changes={'home': {'advanced_search': {'enabled': True}}},
        ))
        self.assertTrue(store.accounts('dev1')['accounts'][0]['home']['advanced_search']['enabled'])
        store.db.close()

    def test_migration_adds_advanced_search_column_to_legacy_db(self):
        conn = sqlite3.connect(self.db_path)
        conn.executescript('''
            CREATE TABLE devices (
                serial TEXT PRIMARY KEY, model TEXT, last_seen_at TEXT, scan_id TEXT,
                scan_state TEXT DEFAULT 'required', config_version INTEGER DEFAULT 0
            );
            CREATE TABLE accounts (
                id INTEGER PRIMARY KEY, serial TEXT, display_name TEXT, village TEXT, town_hall INTEGER,
                scan_id TEXT, position INTEGER, selected INTEGER DEFAULT 0, sell INTEGER DEFAULT 0,
                buy INTEGER DEFAULT 0, capital INTEGER DEFAULT 0, home_enabled INTEGER DEFAULT 0,
                battles INTEGER DEFAULT 1, max_skips INTEGER DEFAULT 0, gold INTEGER, elixir INTEGER,
                dark_elixir INTEGER, event_rewards INTEGER DEFAULT 0, UNIQUE(serial, display_name)
            );
            INSERT INTO devices VALUES ('dev1', 'M1', '2026-01-01T00:00:00+00:00', 'scan1', 'done', 0);
            INSERT INTO accounts(serial, display_name, scan_id, position) VALUES ('dev1', 'Legacy', 'scan1', 0);
        ''')
        conn.commit()
        conn.close()

        store = Store(self.db_path)
        acc = store.accounts('dev1')['accounts'][0]
        self.assertFalse(acc['home']['advanced_search']['enabled'])
        self.assertFalse(acc['home']['advanced_search']['weighted']['enabled'])
        self.assertFalse(acc['home']['advanced_search']['combo']['enabled'])
        store.db.close()


class AdvancedSearchAdapterTest(unittest.TestCase):
    def test_home_passes_advanced_search_to_search_opponent(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 100, 'threshold': 1500000},
            'combo': {'enabled': False, 'gold_elixir_threshold': None, 'dark_elixir_threshold': None},
        }
        settings = {
            'gold': None, 'elixir': None, 'dark_elixir': None,
            'battles': 1, 'max_skips': 5, 'event_rewards': False,
            'advanced_search': adv,
        }
        mock_search = Mock(return_value={'status': 'DEPLOYED'})
        with patch.object(adapters, 'search_opponent', mock_search), patch.object(adapters, '_templates', return_value={}):
            state, _, _ = adapters._home(Mock(), settings, lambda *a, **k: None)
        self.assertEqual(state, 'done')
        self.assertEqual(mock_search.call_args.kwargs['advanced_search'], adv)

    def test_execute_donate_does_not_inject_elixir_zero_when_advanced_active(self):
        adv = {
            'enabled': True,
            'weighted': {'enabled': True, 'dark_weight': 100, 'threshold': 1500000},
            'combo': {'enabled': False, 'gold_elixir_threshold': None, 'dark_elixir_threshold': None},
        }
        queue = [{
            'ordinal': 1,
            'name': 'Acc1',
            'duration_minutes': 1,
            'resource_threshold': 50,
            'skip_storage_ratio': None,
            'home': {
                'enabled': True, 'battles': 1, 'max_skips': 5,
                'gold': None, 'elixir': None, 'dark_elixir': None,
                'event_rewards': False, 'advanced_search': adv,
            },
        }]
        captured_settings = {}

        def fake_donate_loop(device, *, on_need_farm, **kwargs):
            on_need_farm(['elixir'], {})

        def fake_home(device, home_settings, *args, **kwargs):
            captured_settings.update(home_settings)
            return 'done', 'ok', {}

        with (
            patch.object(adapters, '_prepare_queue', return_value=(queue, 'Acc1')),
            patch.object(adapters, '_enter_account', return_value=Mock()),
            patch.object(adapters, '_read_home_snapshot', return_value=None),
            patch.object(adapters, 'donate_loop', side_effect=fake_donate_loop),
            patch.object(adapters, '_home', side_effect=fake_home),
        ):
            status = adapters.execute_donate(Mock(), queue, lambda *a, **k: None, loop_count=1)
        self.assertEqual(status, 'done')
        self.assertIsNone(captured_settings['elixir'])
        self.assertEqual(captured_settings['advanced_search'], adv)
