"""Tests for Home Village army deployment catalog, storage, API, and battle filtering."""

import asyncio
import json
from pathlib import Path
import random
import shutil
import sqlite3
import unittest
from unittest.mock import MagicMock, call, patch

import cv2
from fastapi import HTTPException
from fastapi.responses import FileResponse
import numpy as np
from pydantic import ValidationError

from autoclash.device.adb_device import AdbDevice
from autoclash.runner import adapters
from autoclash.runner.queue import build_queue
from autoclash.vision.army_catalog import (
    DEFAULT_DEPLOYABLE_SPELLS,
    army_catalog_payload,
    army_units_issue,
    default_army_units,
    load_army_catalog,
    match_army_style,
    normalize_army_units,
)
from autoclash.vision.battle import (
    ARMY_DIR, Card, Template, UnitType, battle_cards, load_templates, siege_choices, siege_menu_open, siege_switch,
)
from autoclash.web.app import home_army_catalog, home_army_unit_icon
from autoclash.web.schemas import ImportAccountConfig, Patch
from autoclash.web.store import Store
from autoclash.workflows import battle as battle_wf


DRAGON_STYLE = dict(name='龙球流', mode='all', match_troops=['气球兵', '飞龙'],
                    deploy_units=['飞龙', '狂暴法术', '飞艇'])


class ArmyStyleTests(unittest.TestCase):
    def test_order_any_all_and_fallback(self):
        second = dict(DRAGON_STYLE, mode='any', name='龙或球')
        rules = [DRAGON_STYLE, second]
        self.assertIs(match_army_style(rules, ['气球兵', '飞龙', '小守护者']), DRAGON_STYLE)
        self.assertIs(match_army_style(rules, ['飞龙']), second)
        self.assertIsNone(match_army_style(rules, ['陨石哥伦']))
        self.assertIsNone(match_army_style([], ['飞龙']))

    def test_invalid_styles(self):
        for invalid in (dict(name='  '), dict(mode='unknown'), dict(match_troops=[]),
                        dict(match_troops=['飞艇']), dict(match_troops=['不存在']),
                        dict(deploy_units=['狂暴法术']), dict(deploy_units=[]), dict(deploy_units=['未知'])):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                Patch(config_version=0, account_ids=[1], changes={
                    'home': {'army_styles': [dict(DRAGON_STYLE, **invalid)]},
                })
        with self.assertRaises(ValidationError):
            Patch(config_version=0, account_ids=[1], changes={
                'home': {'army_styles': [DRAGON_STYLE, dict(DRAGON_STYLE, name=' 龙球流 ')]},
            })


class SiegeTests(unittest.TestCase):
    def setUp(self):
        self.templates = {name: t for name, t in load_templates().items() if t.kind == UnitType.SIEGE}
        self.before = np.zeros((900, 1600, 3), dtype=np.uint8)
        self.before[778:848, 506:532] = self.templates['空中战车'].image
        self.before[851:882, 485:535] = cv2.imread(str(ARMY_DIR / 'siege_switch.png'))
        self.after = self.before.copy()
        self.after[778:848, 506:532] = self.templates['飞艇'].image
        self.menu = self.before.copy()
        self.menu[528:554, 441:525] = cv2.imread(str(ARMY_DIR / 'siege_menu.png'))
        # The left duplicate is a weaker match, but should still win.
        blimp = cv2.resize(self.templates['飞艇'].image, None, fx=1.25, fy=1.25)
        h, w = blimp.shape[:2]
        for x in (642, 884):
            self.menu[590:590+h, x:x+w] = blimp
        self.menu[590:594, 642:642+w] = 0

    def select(self, device, wanted, priority=None):
        cards = battle_cards(self.before, self.templates)
        with patch.object(battle_wf, 'sleep_jitter'), patch.object(battle_wf, '_check_home'), \
                patch.object(battle_wf, '_check_disconnect'):
            return battle_wf._select_siege(device, self.before, cards, self.templates, wanted,
                                           random.Random(1), None, siege_priority=priority)

    def test_duplicate_and_refresh(self):
        self.assertFalse(siege_menu_open(self.before))
        self.assertEqual(siege_switch(self.before), (510, 866))
        self.assertEqual(siege_choices(self.before, self.templates), [])
        options = siege_choices(self.menu, self.templates)
        self.assertEqual([name for name, _ in options], ['飞艇', '飞艇'])
        self.assertLess(options[0][1].score, options[1][1].score)
        device = MagicMock()
        device.screenshot.side_effect = [self.before, self.menu, self.menu, self.after]
        _, cards = self.select(device, {'飞艇'})
        self.assertEqual([tap.args for tap in device.tap.call_args_list], [(510, 866), (627, 634)])
        self.assertIn('飞艇', cards)
        self.assertNotIn('空中战车', cards)

    def test_preference_before_position_and_leftmost_duplicate(self):
        tank = cv2.resize(self.templates['空中战车'].image, None, fx=1.25, fy=1.25)
        h, w = tank.shape[:2]
        self.menu[590:590+h, 521:521+w] = tank
        all_machines = {'大气球', '空中战车', '飞艇'}
        cases = [
            ([], all_machines, 506, self.before),
            (['飞艇', '空中战车'], all_machines, 627, self.after),
            (['大气球', '飞艇', '空中战车'], all_machines, 627, self.after),
            (['空中战车', '飞艇'], all_machines, 506, self.before),
            (['空中战车', '飞艇'], {'飞艇'}, 627, self.after),
        ]
        for priority, wanted, left, final in cases:
            with self.subTest(priority=priority, wanted=wanted):
                device = MagicMock()
                device.screenshot.side_effect = [self.menu, final]
                _, cards = self.select(device, wanted, priority)
                self.assertEqual(device.tap.call_args_list[-1].args[0], left)
                self.assertIn('飞艇' if final is self.after else '空中战车', cards)

    def test_no_machine_no_click_and_missing_target_dismissal(self):
        device = MagicMock()
        self.select(device, {'飞龙'})
        device.tap.assert_not_called()
        device.screenshot.side_effect = [self.menu, self.before]
        self.select(device, {'大气球'})
        self.assertEqual(device.tap.call_args_list[-1].args, (60, 825))

    def test_menu_never_closes(self):
        device = MagicMock()
        device.screenshot.return_value = self.menu
        with self.assertRaisesRegex(ValueError, '面板未关闭'):
            self.select(device, {'飞艇'})
        self.assertEqual(device.tap.call_count, 2)

    def test_wrong_machine_after_click_skips_siege(self):
        device = MagicMock()
        device.screenshot.side_effect = [self.menu] + [self.before] * 5
        _, cards = self.select(device, {'飞艇', '空中战车'})
        self.assertFalse(cards)


class ArmyCatalogTests(unittest.TestCase):
    def test_default_catalog_loads_all_categories_with_expected_defaults(self):
        catalog = load_army_catalog()
        self.assertGreater(len(catalog), 0)
        categories = {spec.category: spec.category_label for spec in catalog.values()}
        self.assertEqual(categories, {
            'troop': '兵种',
            'limited_troop': '限时兵种',
            'spell': '法术',
            'hero': '英雄',
            'siege': '攻城机器',
        })
        for spec in catalog.values():
            self.assertTrue(spec.icon_path.is_file())
            if spec.category == 'spell':
                self.assertEqual(spec.default, spec.id in DEFAULT_DEPLOYABLE_SPELLS)
            else:
                self.assertTrue(spec.default)

        defaults = set(default_army_units())
        self.assertIn('飞龙', defaults)
        self.assertIn('英雄猎手', defaults)
        self.assertIn('饼干皮卡', defaults)
        self.assertIn('弓箭女皇', defaults)
        self.assertIn('飞艇', defaults)
        self.assertIn('空中战车', defaults)
        for spell in DEFAULT_DEPLOYABLE_SPELLS:
            self.assertIn(spell, defaults)
        self.assertNotIn('毒药法术', defaults)

    def test_auto_discovery_and_duplicate_detection(self):
        root = Path('/tmp/autoclash_test_army_catalog_auto')
        shutil.rmtree(root, ignore_errors=True)
        try:
            dummy = np.zeros((40, 40, 3), dtype=np.uint8)
            for folder in ('兵种', '法术', '英雄', '攻城机器'):
                (root / folder).mkdir(parents=True)
            cv2.imwrite(str(root / '兵种/新兵种.png'), dummy)
            cv2.imwrite(str(root / '法术/狂暴法术.png'), dummy)
            cv2.imwrite(str(root / '法术/毒药法术.png'), dummy)
            cv2.imwrite(str(root / '英雄/大守护者.png'), dummy)
            cv2.imwrite(str(root / '攻城机器/飞艇.png'), dummy)

            catalog = load_army_catalog(root)
            self.assertEqual(list(catalog.keys()), ['新兵种', '毒药法术', '狂暴法术', '大守护者', '飞艇'])
            self.assertEqual(default_army_units(root), ('新兵种', '狂暴法术', '大守护者', '飞艇'))

            # Duplicate name across categories raises ValueError
            cv2.imwrite(str(root / '英雄/新兵种.png'), dummy)
            with self.assertRaises(ValueError):
                load_army_catalog(root)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_normalization_and_validation_issues(self):
        with self.assertRaises(ValueError):
            normalize_army_units(['不存在的兵种'], strict=True)

        self.assertEqual(normalize_army_units(['飞龙', '不存在'], strict=False), ('飞龙',))
        self.assertIsNotNone(army_units_issue([]))
        self.assertIsNotNone(army_units_issue(['狂暴法术', '毒药法术']))
        self.assertIsNone(army_units_issue(['飞龙']))
        self.assertIsNone(army_units_issue(['弓箭女皇', '毒药法术']))
        self.assertIsNone(army_units_issue(['飞艇']))


class HomeArmyStoreAndApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path('/tmp/autoclash_test_army_store')
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True)
        self.store = Store(self.tmp_dir / 'launcher.sqlite3')
        self.store.devices({'emulator-5554': {'model': 'Test', 'state': 'device'}})
        self.store.db.execute(
            "UPDATE devices SET scan_id='s1', scan_state='done' WHERE serial='emulator-5554'"
        )
        self.store.db.execute(
            "INSERT INTO accounts(serial, display_name, scan_id, position, selected, home_enabled, gold) "
            "VALUES ('emulator-5554', 'Acc1', 's1', 0, 1, 1, 500000)"
        )
        self.store.db.commit()

    def tearDown(self):
        self.store.db.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_store_patch_dynamic_default_and_queue_validation(self):
        defaults = list(default_army_units())
        data = self.store.accounts('emulator-5554')
        self.assertEqual(len(data['army_units']), len(load_army_catalog()))
        acc = data['accounts'][0]
        self.assertEqual(acc['home']['deploy_units'], defaults)

        # Custom subset including a non-default spell
        custom = ['飞龙', '毒药法术', '弓箭女皇']
        self.store.patch('emulator-5554', Patch(
            config_version=data['config_version'],
            account_ids=[acc['id']],
            changes={'home': {'deploy_units': custom}},
        ))
        updated = self.store.accounts('emulator-5554')['accounts'][0]
        self.assertEqual(updated['home']['deploy_units'], ['飞龙', '毒药法术', '弓箭女皇'])

        # Valid in queue
        self.assertEqual(len(build_queue([updated])), 1)

        # Spell-only rejected by queue
        bad = dict(updated, home=dict(updated['home'], deploy_units=['狂暴法术']))
        with self.assertRaises(ValueError):
            build_queue([bad])

        # Unknown unit rejected by schema
        with self.assertRaises(ValidationError):
            Patch(
                config_version=1,
                account_ids=[acc['id']],
                changes={'home': {'deploy_units': ['超级神秘兵']}},
            )

        # Saving defaults stores NULL for dynamic future discovery
        ver = self.store.accounts('emulator-5554')['config_version']
        self.store.patch('emulator-5554', Patch(
            config_version=ver,
            account_ids=[acc['id']],
            changes={'home': {'deploy_units': defaults}},
        ))
        raw = self.store.db.execute('SELECT deploy_units FROM accounts WHERE id=?', (acc['id'],)).fetchone()['deploy_units']
        self.assertIsNone(raw)
        reloaded = self.store.accounts('emulator-5554')['accounts'][0]
        self.assertEqual(reloaded['home']['deploy_units'], defaults)

    def test_migrate_and_import_preserve_deploy_units(self):
        self.store.devices({'emulator-5556': {'model': 'Target', 'state': 'device'}})
        data = self.store.accounts('emulator-5554')
        acc_id = data['accounts'][0]['id']
        self.store.patch('emulator-5554', Patch(
            config_version=data['config_version'],
            account_ids=[acc_id],
            changes={'home': {'deploy_units': ['气球兵', '藤蔓法术', '飞艇'], 'army_styles': [DRAGON_STYLE]}},
        ))

        self.store.migrate('emulator-5554', 'emulator-5556')
        migrated = self.store.accounts('emulator-5556')['accounts'][0]
        self.assertEqual(migrated['home']['deploy_units'], ['气球兵', '藤蔓法术', '飞艇'])

        self.assertEqual(migrated['home']['army_styles'], [DRAGON_STYLE])

        # Test import_account_config to a third device
        self.store.devices({'emulator-5558': {'model': 'Dest', 'state': 'device'}})
        self.store.db.execute(
            "UPDATE devices SET scan_id='s3', scan_state='done' WHERE serial='emulator-5558'"
        )
        self.store.db.execute(
            "INSERT INTO accounts(serial, display_name, scan_id, position, selected, home_enabled, gold) "
            "VALUES ('emulator-5558', 'AccX', 's3', 0, 1, 1, 100000)"
        )
        self.store.db.commit()
        dest_data = self.store.accounts('emulator-5558')
        self.store.import_account_config('emulator-5558', ImportAccountConfig(
            config_version=dest_data['config_version'],
            source_serial='emulator-5554',
            mode='template',
            source_account_id=acc_id,
            target_account_ids=[dest_data['accounts'][0]['id']],
        ))
        imported = self.store.accounts('emulator-5558')['accounts'][0]
        self.assertEqual(imported['home']['deploy_units'], ['气球兵', '藤蔓法术', '飞艇'])

        self.assertEqual(imported['home']['army_styles'], [DRAGON_STYLE])

    def test_priority_round_trip_and_validation(self):
        data = self.store.accounts('emulator-5554')
        account = data['accounts'][0]
        self.assertEqual(account['home']['siege_priority'], [])
        priority = ['飞艇', '大气球', '空中战车']
        rule = dict(DRAGON_STYLE, deploy_units=['飞龙', *priority], siege_priority=priority[::-1])
        self.store.patch('emulator-5554', Patch(
            config_version=data['config_version'], account_ids=[account['id']],
            changes={'home': {'siege_priority': priority, 'army_styles': [rule]}},
        ))
        home = build_queue(self.store.accounts('emulator-5554')['accounts'])[0]['home']
        self.assertEqual(home['siege_priority'], priority)
        self.assertEqual(home['army_styles'][0]['siege_priority'], priority[::-1])
        for bad in (['飞艇', '飞艇'], ['飞龙'], ['未知机型']):
            for payload in ({'siege_priority': bad}, {'army_styles': [dict(rule, siege_priority=bad)]}):
                with self.subTest(payload=payload), self.assertRaises(ValidationError):
                    Patch(config_version=0, account_ids=[account['id']], changes={'home': payload})

    def test_style_only_patch_keeps_fallback_and_can_be_cleared(self):
        for rules in ([DRAGON_STYLE], []):
            data = self.store.accounts('emulator-5554')
            account = data['accounts'][0]
            self.store.patch('emulator-5554', Patch(
                config_version=data['config_version'], account_ids=[account['id']],
                changes={'home': {'army_styles': rules}},
            ))
            updated = self.store.accounts('emulator-5554')['accounts'][0]
            self.assertEqual(updated['home']['deploy_units'], account['home']['deploy_units'])
            self.assertEqual(build_queue([updated])[0]['home']['army_styles'], rules)

    def test_legacy_db_migration_adds_deploy_units_column(self):
        db_path = self.tmp_dir / 'legacy.sqlite3'
        conn = sqlite3.connect(db_path)
        conn.executescript('''
            CREATE TABLE devices (serial TEXT PRIMARY KEY, model TEXT, last_seen_at TEXT,
                scan_id TEXT, scan_state TEXT DEFAULT 'required', config_version INTEGER DEFAULT 0);
            CREATE TABLE accounts (id INTEGER PRIMARY KEY, serial TEXT, display_name TEXT,
                village TEXT, town_hall INTEGER, scan_id TEXT, position INTEGER,
                selected INTEGER DEFAULT 0, sell INTEGER DEFAULT 0, buy INTEGER DEFAULT 0,
                capital INTEGER DEFAULT 0, home_enabled INTEGER DEFAULT 0,
                battles INTEGER DEFAULT 1, max_skips INTEGER DEFAULT 0,
                gold INTEGER, elixir INTEGER, dark_elixir INTEGER,
                event_rewards INTEGER DEFAULT 0, UNIQUE(serial, display_name));
        ''')
        conn.commit()
        conn.close()
        migrated_store = Store(db_path)
        try:
            cols = {row['name'] for row in migrated_store.db.execute('PRAGMA table_info(accounts)')}
            self.assertIn('deploy_units', cols)
            self.assertIn('army_styles', cols)
            self.assertIn('siege_priority', cols)
        finally:
            migrated_store.db.close()

    def test_web_api_catalog_and_icon_endpoint(self):
        payload = asyncio.run(home_army_catalog())
        units = payload['units']
        self.assertEqual(len(units), len(load_army_catalog()))
        categories = {item['category']: item['category_label'] for item in units}
        self.assertEqual(categories, {
            'troop': '兵种',
            'limited_troop': '限时兵种',
            'spell': '法术',
            'hero': '英雄',
            'siege': '攻城机器',
        })

        resp = asyncio.run(home_army_unit_icon(units[0]['id']))
        self.assertIsInstance(resp, FileResponse)
        self.assertEqual(resp.media_type, 'image/png')
        self.assertTrue(Path(resp.path).is_file())
        for name in ('飞艇', '大气球', '部队发射器', '空中战车'):
            portrait = asyncio.run(home_army_unit_icon(name))
            image = cv2.imread(str(portrait.path))
            self.assertEqual(image.shape[0], image.shape[1])
            self.assertGreaterEqual(image.shape[0], 64)
            self.assertNotEqual(Path(portrait.path), load_army_catalog()[name].icon_path)

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(home_army_unit_icon('不存在的单位'))
        self.assertEqual(ctx.exception.status_code, 404)


class BattleRestartTests(unittest.TestCase):
    def setUp(self):
        self.device = AdbDevice(serial='test')
        self.events = MagicMock()
        self.device._adb = self.events.adb
        self.events.adb.side_effect = [
            b'com.supercell.clashofclans/.Main',
            b'topResumedActivity: com.supercell.clashofclans/.Main',
            b'', b'',
        ]

    def test_deployment_waits_before_stop_and_before_start(self):
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        with patch.object(battle_wf, '_check_home'), patch.object(battle_wf, 'exit_control', return_value=False), \
                patch.object(battle_wf, '_deploy_army', return_value=True), patch.object(battle_wf, 'finish_battle'), \
                patch('time.sleep', self.events.sleep):
            battle_wf.deploy_once(self.device, frame, {}, restart_after_deploy=True)
        self.assertEqual(self.events.mock_calls, [
            call.sleep(2),
            call.adb('shell', 'cmd', 'package', 'resolve-activity', '--brief', 'com.supercell.clashofclans'),
            call.adb('shell', 'dumpsys', 'activity', 'activities'),
            call.adb('shell', 'am', 'force-stop', 'com.supercell.clashofclans'),
            call.sleep(2),
            call.adb('shell', 'am', 'start', '-n', 'com.supercell.clashofclans/.Main'),
        ])

    def test_default_restart_has_no_delay(self):
        with patch('time.sleep', self.events.sleep):
            self.device.restart_game()
        self.events.sleep.assert_not_called()


class BattleDeployUnitsFilterTests(unittest.TestCase):
    def _dummy_frame(self):
        return np.zeros((900, 1600, 3), dtype=np.uint8)

    def _make_templates(self):
        img = np.full((40, 40, 3), 128, dtype=np.uint8)
        return {
            '飞龙': Template(UnitType.TROOP, img),
            '气球兵': Template(UnitType.TROOP, img),
            '弓箭女皇': Template(UnitType.HERO, img),
            '野蛮人之王': Template(UnitType.HERO, img),
            '飞艇': Template(UnitType.SIEGE, img),
            '狂暴法术': Template(UnitType.SPELL, img),
            '毒药法术': Template(UnitType.SPELL, img),
        }

    def _make_cards(self):
        return {
            '飞龙': Card((100, 820), False, UnitType.TROOP, 0.95),
            '气球兵': Card((200, 820), False, UnitType.TROOP, 0.95),
            '飞艇': Card((300, 820), False, UnitType.SIEGE, 0.95),
            '弓箭女皇': Card((400, 820), False, UnitType.HERO, 0.95),
            '野蛮人之王': Card((500, 820), False, UnitType.HERO, 0.95),
            '狂暴法术': Card((600, 820), False, UnitType.SPELL, 0.95),
            '毒药法术': Card((700, 820), False, UnitType.SPELL, 0.95),
        }

    def test_finish_deployment_and_activate_heroes_respect_allowed_units(self):
        frame = self._dummy_frame()
        templates = self._make_templates()
        cards = self._make_cards()
        tapped = []

        class _Dev:
            def screenshot(self):
                return frame

            def tap(self, x, y, **kwargs):
                tapped.append((x, y))
                return (x, y)

        mask = np.zeros((900, 1600), dtype=np.uint8)
        allowed = frozenset({'飞龙', '弓箭女皇', '毒药法术'})

        with patch.object(battle_wf, '_check_home'), \
                patch.object(battle_wf, 'exit_control', return_value=None), \
                patch.object(battle_wf, 'match_card', side_effect=lambda _f, name, _t: cards[name]), \
                patch.object(battle_wf, 'card_count', return_value=1), \
                patch.object(battle_wf, 'totem_points', return_value=[(800, 450)]), \
                patch.object(battle_wf, 'inspect_opponent', return_value={'state': 'IN_BATTLE'}), \
                patch.object(battle_wf, 'card_faded', return_value=False), \
                patch.object(battle_wf, 'sleep_jitter'):
            ok = battle_wf._finish_deployment(
                _Dev(), frame, cards, templates, random.Random(1), None,
                area_frame=frame, mask=mask, allowed_units=allowed,
            )

        self.assertTrue(ok)
        # 毒药法术 (700, 820) tapped and cast at (800, 450); 狂暴法术 (600, 820) NOT tapped
        self.assertIn((700, 820), tapped)
        self.assertIn((800, 450), tapped)
        self.assertNotIn((600, 820), tapped)
        # 弓箭女皇 (400, 820) skill activated; 野蛮人之王 (500, 820) NOT activated
        self.assertIn((400, 820), tapped)
        self.assertNotIn((500, 820), tapped)

    def test_deploy_army_raises_when_no_checked_units_present(self):
        frame = self._dummy_frame()
        templates = self._make_templates()
        cards = self._make_cards()
        device = MagicMock()

        with patch.object(battle_wf, '_prepare_field', return_value=frame), \
                patch.object(battle_wf, '_check_home'), \
                patch.object(battle_wf, 'exit_control', return_value=None), \
                patch.object(battle_wf, '_assert_still_in_battle', return_value=(True, frame)), \
                patch.object(battle_wf, 'inspect_opponent', return_value={'state': 'OPPONENT_PREVIEW'}), \
                patch.object(battle_wf, 'battle_cards', return_value=cards):
            with self.assertRaises(ValueError) as ctx:
                battle_wf._deploy_army(
                    device, frame, templates, random.Random(1), None,
                    deploy_units=['陨石哥伦', '狂暴法术'],
                )
        self.assertIn('已勾选', str(ctx.exception))

    def test_deploy_army_only_deploys_checked_troops_heroes_and_sieges(self):
        frame = self._dummy_frame()
        templates = self._make_templates()
        cards = self._make_cards()
        tapped = []

        class _Dev:
            def screenshot(self):
                return frame

            def tap(self, x, y, **kwargs):
                tapped.append((x, y))
                return (x, y)

        mask = np.zeros((900, 1600), dtype=np.uint8)
        mask[100:120, 100:120] = 1
        region = mask.copy()

        # Simulate deployment completing after probe tap
        deployed_check = {'calls': 0}

        def fake_unit_deployed(_frame, card):
            deployed_check['calls'] += 1
            return deployed_check['calls'] > 1

        finish_mock = MagicMock(return_value=True)
        with patch.object(battle_wf, '_prepare_field', return_value=frame), \
                patch.object(battle_wf, '_check_home'), \
                patch.object(battle_wf, '_check_disconnect'), \
                patch.object(battle_wf, 'exit_control', return_value=None), \
                patch.object(battle_wf, '_assert_still_in_battle', return_value=(True, frame)), \
                patch.object(battle_wf, 'inspect_opponent', return_value={'state': 'OPPONENT_PREVIEW'}), \
                patch.object(battle_wf, 'battle_cards', return_value=cards), \
                patch.object(battle_wf, 'deployment_mask', return_value=mask), \
                patch.object(battle_wf, 'deployment_region', return_value=region), \
                patch.object(battle_wf, 'match_card', side_effect=lambda _f, name, _t: cards[name]), \
                patch.object(battle_wf, 'card_count', return_value=1), \
                patch.object(battle_wf, 'unit_deployed', side_effect=fake_unit_deployed), \
                patch.object(battle_wf, '_finish_deployment', finish_mock), \
                patch.object(battle_wf, 'sleep_jitter'):
            ok = battle_wf._deploy_army(
                _Dev(), frame, templates, random.Random(1), None,
                deploy_units=['飞龙', '弓箭女皇', '毒药法术'],
            )

        self.assertTrue(ok)
        # 飞龙 (100, 820) was selected; unchecked 气球兵(200), 飞艇(300), 野蛮人之王(500) were never tapped
        self.assertIn((100, 820), tapped)
        self.assertNotIn((200, 820), tapped)
        self.assertNotIn((300, 820), tapped)
        self.assertNotIn((500, 820), tapped)
        finish_mock.assert_called_once()
        self.assertEqual(
            finish_mock.call_args.kwargs['allowed_units'],
            frozenset({'飞龙', '弓箭女皇', '毒药法术'}),
        )

    def test_style_matches_before_filtering_and_controls_spells(self):
        frame = self._dummy_frame()
        cards = self._make_cards()
        rule = dict(DRAGON_STYLE, deploy_units=['气球兵', '毒药法术'])
        device = MagicMock()
        with patch.object(battle_wf, '_prepare_field', return_value=frame), \
                patch.object(battle_wf, '_check_home'), \
                patch.object(battle_wf, 'exit_control', return_value=None), \
                patch.object(battle_wf, '_assert_still_in_battle', return_value=(True, frame)), \
                patch.object(battle_wf, 'inspect_opponent', return_value={'state': 'IN_BATTLE'}), \
                patch.object(battle_wf, 'battle_cards', return_value=cards), \
                patch.object(battle_wf, 'unit_deployed', return_value=True) as deployed, \
                patch.object(battle_wf, '_finish_deployment') as finish:
            battle_wf._deploy_army(device, frame, self._make_templates(), random.Random(1), None,
                                   deploy_units=['飞龙'], army_styles=[rule])
        self.assertEqual(deployed.call_args.args[1], cards['气球兵'])
        self.assertEqual(finish.call_args.kwargs['allowed_units'], frozenset(rule['deploy_units']))
        device.tap.assert_not_called()

    def test_adapter_home_passes_deploy_units_to_search_opponent(self):
        mock_search = MagicMock(return_value={'status': 'DEPLOYED'})
        settings = {
            'army_styles': [DRAGON_STYLE],
            'siege_priority': ['飞艇', '空中战车'],
            'battles': 1,
            'max_skips': 5,
            'gold': 100000,
            'elixir': None,
            'dark_elixir': None,
            'advanced_search': {'enabled': False},
            'clan_games': {'enabled': False},
            'deploy_units': ['飞龙', '弓箭女皇', '毒药法术'],
            'event_rewards': False,
            'wall_threshold': None,
            'wall_spend_percent': 20,
            'donate_reinforcements': False,
            'request_reinforcements': True,
            'restart_after_deploy': False,
        }
        with patch.object(adapters, 'search_opponent', mock_search), \
                patch.object(adapters, '_templates', return_value={}):
            state, _, _ = adapters._home(MagicMock(), settings, lambda *a, **kw: None)
        self.assertEqual(state, 'done')
        self.assertEqual(mock_search.call_args.kwargs['army_styles'], [DRAGON_STYLE])
        self.assertEqual(mock_search.call_args.kwargs['siege_priority'], ['飞艇', '空中战车'])
        self.assertEqual(
            mock_search.call_args.kwargs['deploy_units'],
            ('飞龙', '毒药法术', '弓箭女皇'),
        )


if __name__ == '__main__':
    unittest.main()
