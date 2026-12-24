import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from autoclash.web.app import app, import_account_config
from autoclash.web.schemas import ImportAccountConfig, Patch
from autoclash.web.store import Conflict, Store


class ImportAccountConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.db_path = Path(self.tmpdir.name) / 'test.db'
        self.store = Store(self.db_path)
        self.addCleanup(self.store.db.close)

    def _seed_devices(self):
        self.store.devices({
            '127.0.0.1:16384': {'model': 'MuMu1', 'state': 'device'},
            '127.0.0.1:16416': {'model': 'MuMu2', 'state': 'device'},
            '127.0.0.1:16448': {'model': 'MuMuEmpty', 'state': 'device'},
        })
        self.store._save_scan('127.0.0.1:16384', 'scan-src', {
            'state': 'DONE',
            'accounts': [
                {'name': 'MainID', 'village': '大号', 'town_hall': 17},
                {'name': 'SharedID', 'village': '共用号', 'town_hall': 16},
            ],
        })
        self.store._save_scan('127.0.0.1:16416', 'scan-dst', {
            'state': 'DONE',
            'accounts': [
                {'name': 'AltID', 'village': '小号A', 'town_hall': 15},
                {'name': 'SharedID', 'village': '共用号', 'town_hall': 16},
                {'name': 'UntouchedID', 'village': '小号B', 'town_hall': 14},
            ],
        })
        self.store.db.commit()

        src_data = self.store.accounts('127.0.0.1:16384')
        main_acc, shared_acc = src_data['accounts']

        v = self.store.patch('127.0.0.1:16384', Patch(
            config_version=src_data['config_version'],
            account_ids=[main_acc['id']],
            changes={
                'selected': True,
                'sell': True,
                'buy': True,
                'sell_items': ['resource_potion'],
                'buy_items': ['wall_ring'],
                'capital': True,
                'skip_storage_ratio': 88,
                'capital_donate_threshold': 30000,
                'home': {
                    'enabled': True,
                    'battles': 4,
                    'max_skips': 25,
                    'gold': 900000,
                    'elixir': 850000,
                    'dark_elixir': 9500,
                    'advanced_search': {
                        'enabled': True,
                        'weighted': {'enabled': True, 'dark_weight': 50, 'threshold': 1800000},
                        'combo': {'enabled': False},
                    },
                    'clan_games': {
                        'enabled': True,
                        'mode': 'accept',
                        'max_score': 4000,
                        'after_max_score': 'abandon_only',
                        'tasks': ['destroy_mortar'],
                    },
                    'wall_threshold': 82,
                    'wall_spend_percent': 35,
                    'event_rewards': True,
                    'donate_reinforcements': True,
                    'request_reinforcements': False,
                    'restart_after_deploy': True,
                },
            },
        ))['config_version']

        self.store.patch('127.0.0.1:16384', Patch(
            config_version=v,
            account_ids=[shared_acc['id']],
            changes={
                'selected': True,
                'sell': False,
                'buy': True,
                'buy_items': ['clock_tower_potion'],
                'capital': False,
                'skip_storage_ratio': 95,
                'capital_donate_threshold': 20000,
                'home': {
                    'enabled': True,
                    'battles': 2,
                    'max_skips': 10,
                    'gold': 600000,
                    'elixir': None,
                    'dark_elixir': None,
                },
            },
        ))

    def test_schema_validation(self):
        with self.assertRaises(ValidationError):
            ImportAccountConfig(
                config_version=0,
                source_serial='dev1',
                mode='template',
                source_account_id=None,
                target_account_ids=[1],
            )
        with self.assertRaises(ValidationError):
            ImportAccountConfig(
                config_version=0,
                source_serial='dev1',
                mode='match_name',
                source_account_id=1,
                target_account_ids=[1],
            )
        with self.assertRaises(ValidationError):
            ImportAccountConfig(
                config_version=0,
                source_serial='dev1',
                mode='template',
                source_account_id=1,
                target_account_ids=[1, 1],
            )
        with self.assertRaises(ValidationError):
            ImportAccountConfig(
                config_version=0,
                source_serial='dev1',
                mode='template',
                source_account_id=1,
                target_account_ids=[],
            )

    def test_template_import_copies_full_config_and_respects_include_selected(self):
        self._seed_devices()
        src = self.store.accounts('127.0.0.1:16384')
        dst = self.store.accounts('127.0.0.1:16416')
        src_main = src['accounts'][0]
        alt_acc, shared_acc, untouched_acc = dst['accounts']

        result = self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
            config_version=dst['config_version'],
            source_serial='127.0.0.1:16384',
            mode='template',
            source_account_id=src_main['id'],
            target_account_ids=[alt_acc['id'], shared_acc['id']],
            include_selected=False,
        ))

        self.assertEqual(result['updated'], 2)
        self.assertEqual(result['skipped'], 0)
        self.assertEqual(result['source_account_name'], 'MainID')
        self.assertEqual(result['config_version'], dst['config_version'] + 1)

        by_name = {a['name']: a for a in result['accounts']}
        for name, expected_village, expected_th in (('AltID', '小号A', 15), ('SharedID', '共用号', 16)):
            acc = by_name[name]
            self.assertEqual(acc['village'], expected_village)
            self.assertEqual(acc['town_hall'], expected_th)
            self.assertFalse(acc['selected'])
            self.assertTrue(acc['sell'])
            self.assertTrue(acc['buy'])
            self.assertEqual(acc['sell_items'], ['resource_potion'])
            self.assertEqual(acc['buy_items'], ['wall_ring'])
            self.assertTrue(acc['capital'])
            self.assertEqual(acc['skip_storage_ratio'], 88)
            self.assertEqual(acc['capital_donate_threshold'], 30000)
            self.assertEqual(acc['home'], src_main['home'])

        # Untouched account remains at defaults
        self.assertFalse(by_name['UntouchedID']['sell'])
        self.assertFalse(by_name['UntouchedID']['home']['enabled'])

        # Now import with include_selected=True onto UntouchedID
        result2 = self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
            config_version=result['config_version'],
            source_serial='127.0.0.1:16384',
            mode='template',
            source_account_id=src_main['id'],
            target_account_ids=[untouched_acc['id']],
            include_selected=True,
        ))
        by_name2 = {a['name']: a for a in result2['accounts']}
        self.assertTrue(by_name2['UntouchedID']['selected'])
        self.assertEqual(by_name2['UntouchedID']['home'], src_main['home'])

    def test_match_name_import_updates_only_matching_accounts(self):
        self._seed_devices()
        dst = self.store.accounts('127.0.0.1:16416')
        alt_acc, shared_acc, untouched_acc = dst['accounts']

        result = self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
            config_version=dst['config_version'],
            source_serial='127.0.0.1:16384',
            mode='match_name',
            target_account_ids=[alt_acc['id'], shared_acc['id'], untouched_acc['id']],
            include_selected=True,
        ))
        self.assertEqual(result['updated'], 1)
        self.assertEqual(result['skipped'], 2)
        self.assertIsNone(result['source_account_name'])

        by_name = {a['name']: a for a in result['accounts']}
        self.assertTrue(by_name['SharedID']['selected'])
        self.assertTrue(by_name['SharedID']['buy'])
        self.assertEqual(by_name['SharedID']['buy_items'], ['clock_tower_potion'])
        self.assertEqual(by_name['SharedID']['home']['gold'], 600000)
        self.assertFalse(by_name['AltID']['buy'])
        self.assertFalse(by_name['UntouchedID']['buy'])

        # No matches among selected targets -> ValueError
        with self.assertRaises(ValueError):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=result['config_version'],
                source_serial='127.0.0.1:16384',
                mode='match_name',
                target_account_ids=[alt_acc['id']],
            ))

    def test_error_cases(self):
        self._seed_devices()
        src = self.store.accounts('127.0.0.1:16384')
        dst = self.store.accounts('127.0.0.1:16416')
        src_id = src['accounts'][0]['id']
        dst_id = dst['accounts'][0]['id']

        with self.assertRaises(ValueError):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:16416',
                mode='template',
                source_account_id=dst_id,
                target_account_ids=[dst_id],
            ))

        with self.assertRaises(Conflict):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'] + 99,
                source_serial='127.0.0.1:16384',
                mode='template',
                source_account_id=src_id,
                target_account_ids=[dst_id],
            ))

        with self.assertRaises(KeyError):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:19999',
                mode='template',
                source_account_id=src_id,
                target_account_ids=[dst_id],
            ))

        with self.assertRaises(ValueError):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:16448',
                mode='template',
                source_account_id=src_id,
                target_account_ids=[dst_id],
            ))

        with self.assertRaises(KeyError):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:16384',
                mode='template',
                source_account_id=999999,
                target_account_ids=[dst_id],
            ))

        with self.assertRaises(Conflict):
            self.store.import_account_config('127.0.0.1:16416', ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:16384',
                mode='template',
                source_account_id=src_id,
                target_account_ids=[999999],
            ))

    def test_route_handler(self):
        self._seed_devices()
        src = self.store.accounts('127.0.0.1:16384')
        dst = self.store.accounts('127.0.0.1:16416')
        src_id = src['accounts'][0]['id']
        dst_id = dst['accounts'][0]['id']

        prev_store = getattr(app.state, 'store', None)
        app.state.store = self.store
        self.addCleanup(lambda: setattr(app.state, 'store', prev_store))

        body = asyncio.run(import_account_config(
            '127.0.0.1:16416',
            ImportAccountConfig(
                config_version=dst['config_version'],
                source_serial='127.0.0.1:16384',
                mode='template',
                source_account_id=src_id,
                target_account_ids=[dst_id],
                include_selected=False,
            ),
        ))
        self.assertEqual(body['updated'], 1)
        self.assertEqual(body['accounts'][0]['home']['gold'], 900000)

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(import_account_config(
                '127.0.0.1:16416',
                ImportAccountConfig(
                    config_version=body['config_version'],
                    source_serial='127.0.0.1:16416',
                    mode='template',
                    source_account_id=dst_id,
                    target_account_ids=[dst_id],
                ),
            ))
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == '__main__':
    unittest.main()
