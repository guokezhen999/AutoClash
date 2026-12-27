import random
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from pydantic import ValidationError

from autoclash.runner import adapters
from autoclash.vision._common import normalize_16_9_frame
from autoclash.vision.clan_war import (
    CLAN_WAR_DIRECTIONS,
    battle_star_count,
    clan_war_deployment_mask,
    clan_war_entrance,
    detect_clan_war,
    directional_deployment_region,
    has_one_star,
    war_totem_points,
)
from autoclash.web.schemas import ClanWarStart
from autoclash.web.store import Conflict, Store
from autoclash.workflows import clan_war as cw_workflow


PIPELINE_DIR = Path(__file__).resolve().parent.parent / 'cache/pipeline/clan_war'
HOME_BATTLE_DIR = Path(__file__).resolve().parent.parent / 'cache/home_battle'


def _blank_frame(fill=0):
    return np.full((900, 1600, 3), fill, dtype=np.uint8)


class ClanWarVisionPipelineTest(unittest.TestCase):
    @unittest.skipUnless((PIPELINE_DIR / '20261227_230411_328551.png').is_file(),
                         'Split-label war map screenshot not present')
    def test_split_label_selects_one_star_base_without_scrolling(self):
        frame = cv2.imread(str(PIPELINE_DIR / '20261227_230411_328551.png'))
        screen = detect_clan_war(frame, scan_bases=True)
        self.assertEqual(screen['base_stars'][30], 1)
        self.assertEqual(screen['base_stars'][31], 0)
        x, y = screen['bases'][30]
        self.assertAlmostEqual(x, 762, delta=4)
        self.assertAlmostEqual(y, 475, delta=15)
        device = MagicMock()
        card = {'target_index': 30, 'attack_enabled': True, 'best_stars': 1}
        with patch.object(cw_workflow, '_wait_cleanup_card', return_value=(frame, card)):
            _, _, index = cw_workflow._find_cleanup_base(device, frame, screen, 21, 45, [], None)
        self.assertEqual(index, 30)
        device.tap.assert_called_once_with(x, y, jitter=cw_workflow.BUTTON_JITTER)
        device.swipe.assert_not_called()

    def test_cleanup_checks_current_view_before_scrolling(self):
        device = MagicMock()
        screen = {
            'bases': {i: (700, i * 20) for i in (20, 25, 26, 27, 28, 29, 30, 31, 46)},
            'base_stars': {20: 1, 25: 3, 26: None, 27: 1, 28: 2, 29: 0, 30: 1, 31: 0, 46: 1},
        }
        with (
            patch.object(cw_workflow, '_wait_cleanup_card', side_effect=[
                (None, {'attack_enabled': False}), (None, {'attack_enabled': True}),
            ]),
            patch.object(cw_workflow, '_dismiss_base_card', return_value=(None, screen)),
            patch.object(cw_workflow, '_scroll_war_map') as scroll,
        ):
            skipped = [27]
            _, _, index = cw_workflow._find_cleanup_base(
                device, None, screen, 21, 45, skipped, None, attacked={30},
            )
        self.assertEqual(index, 29)
        self.assertEqual(skipped, [27, 28])
        self.assertEqual([call.args for call in device.tap.call_args_list], [(700, 560), (700, 580)])
        scroll.assert_not_called()

    @unittest.skipUnless(PIPELINE_DIR.is_dir() and len(list(PIPELINE_DIR.glob('*.png'))) >= 11,
                         'Clan war pipeline screenshots not present')
    def test_all_pipeline_screens_classified_accurately(self):
        files = sorted(PIPELINE_DIR.glob('*.png'))
        frames = [cv2.imread(str(p)) for p in files]

        # 1. Home with clan war badge "2"
        self.assertEqual(detect_clan_war(frames[0])['state'], 'HOME')
        entrance = clan_war_entrance(frames[0])
        self.assertIsNotNone(entrance)
        self.assertEqual(entrance['badge'], 2)

        # 2. Enemy war map with 2 remaining attacks
        s2 = detect_clan_war(frames[1], scan_bases=True)
        self.assertEqual(s2['state'], 'WAR_MAP')
        self.assertTrue(s2['battle_day'])
        self.assertTrue(s2['is_enemy_map'])
        self.assertEqual(s2['remaining_attacks'], 2)
        self.assertIn(3, s2['bases'])

        # 3. Base 3 card open, attack enabled
        s3 = detect_clan_war(frames[2])
        self.assertEqual(s3['state'], 'WAR_BASE_CARD')
        self.assertEqual(s3['target_index'], 3)
        self.assertTrue(s3['attack_enabled'])
        self.assertIsNotNone(s3['left_arrow'])
        self.assertIsNotNone(s3['right_arrow'])
        self.assertEqual(s3['remaining_attacks'], 2)

        # 4. Already destroyed confirmation dialog
        self.assertEqual(detect_clan_war(frames[3])['state'], 'CONFIRM_DESTROYED')

        # 5. Pre-attack army confirmation screen
        self.assertEqual(detect_clan_war(frames[4])['state'], 'ARMY_SCREEN')

        # 6. Confirm consume attack dialog
        self.assertEqual(detect_clan_war(frames[5])['state'], 'CONFIRM_ATTACK')

        # 7. Clan war battle screen + deployment mask + 8 directions + totem points
        self.assertEqual(detect_clan_war(frames[6])['state'], 'BATTLE')
        self.assertFalse(has_one_star(frames[6]))
        mask = clan_war_deployment_mask(frames[6])
        self.assertGreater(int(mask.sum()), 30000)
        rng = random.Random(42)
        for direction in CLAN_WAR_DIRECTIONS:
            region = directional_deployment_region(mask, direction, rng=rng)
            self.assertGreater(int(region.sum()), 1000)
        totems = war_totem_points(frames[6], mask, 3)
        self.assertEqual(len(totems), 3)

        # 8. Confirm end battle dialog
        self.assertEqual(detect_clan_war(frames[7])['state'], 'CONFIRM_END')

        # 9. War battle result screen with 战争地图 button
        self.assertEqual(detect_clan_war(frames[8])['state'], 'WAR_RESULT')

        # 10. Back on war map with base 3 card open, attack disabled, 1 attack remaining
        s10 = detect_clan_war(frames[9])
        self.assertEqual(s10['state'], 'WAR_BASE_CARD')
        self.assertEqual(s10['target_index'], 3)
        self.assertFalse(s10['attack_enabled'])
        self.assertEqual(s10['remaining_attacks'], 1)

        # 11. Card dismissed back to war map with 1 attack remaining
        s11 = detect_clan_war(frames[10], scan_bases=True)
        self.assertEqual(s11['state'], 'WAR_MAP')
        self.assertEqual(s11['remaining_attacks'], 1)

    @unittest.skipUnless(PIPELINE_DIR.is_dir() and len(list(PIPELINE_DIR.glob('*.png'))) >= 7,
                         'Clan war battle screenshot not present')
    def test_deployment_mask_under_all_eight_simulated_swipes(self):
        img7 = cv2.imread(str(sorted(PIPELINE_DIR.glob('*.png'))[6]))
        h, w = img7.shape[:2]
        shifts = (
            ('上', 0, 180),
            ('下', 0, -180),
            ('左', 220, 0),
            ('右', -220, 0),
            ('左上', 180, 140),
            ('右上', -180, 140),
            ('左下', 180, -140),
            ('右下', -180, -140),
        )
        rng = random.Random(7)
        for direction, dx, dy in shifts:
            matrix = np.float32([[1, 0, dx], [0, 1, dy]])
            shifted = cv2.warpAffine(img7, matrix, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=(45, 55, 85))
            shifted[741:, :] = img7[741:, :]
            mask = clan_war_deployment_mask(shifted)
            region = directional_deployment_region(mask, direction, rng=rng)
            self.assertGreater(int(region.sum()), 500, msg=f'Failed for direction {direction}')

    @unittest.skipUnless((HOME_BATTLE_DIR / '20261213_111341.png').is_file(),
                         'One-star home battle screenshot not present')
    def test_one_star_detection_on_active_battle(self):
        lit_frame = normalize_16_9_frame(cv2.imread(str(HOME_BATTLE_DIR / '20261213_111341.png')))
        self.assertGreaterEqual(battle_star_count(lit_frame), 1)
        self.assertTrue(has_one_star(lit_frame))


class ClanWarWorkflowTest(unittest.TestCase):
    def test_normalize_targets(self):
        self.assertEqual(
            cw_workflow.normalize_clan_war_targets([
                {'index': 3, 'direction': '左上'},
                {'index': 8, 'direction': '右下'},
            ]),
            [{'index': 3, 'direction': '左上'}, {'index': 8, 'direction': '右下'}],
        )
        with self.assertRaises(ValueError):
            cw_workflow.normalize_clan_war_targets([])
        with self.assertRaises(ValueError):
            cw_workflow.normalize_clan_war_targets([
                {'index': 3, 'direction': '左上'},
                {'index': 3, 'direction': '右下'},
            ])
        with self.assertRaises(ValueError):
            cw_workflow.normalize_clan_war_targets([{'index': 51, 'direction': '上'}])
        with self.assertRaises(ValueError):
            cw_workflow.normalize_clan_war_targets([{'index': 1, 'direction': '中'}])

    def test_two_attacks_flow_with_dismiss_and_return_home(self):
        f_home = _blank_frame(1)
        f_map2 = _blank_frame(2)
        f_card2 = _blank_frame(3)
        f_card3 = _blank_frame(4)
        f_battle1 = _blank_frame(5)
        f_card3_after = _blank_frame(6)
        f_map1 = _blank_frame(7)
        f_card5 = _blank_frame(8)
        f_battle2 = _blank_frame(9)
        f_card5_after = _blank_frame(10)
        f_map0 = _blank_frame(11)

        device = MagicMock()
        device.tap.side_effect = lambda x, y, **_k: (x, y)

        # Sequence of frames read across the workflow
        seq = iter([
            f_map2,       # entered war map (2 remaining)
            f_card2,      # clicked base -> opened card #2
            f_card3,      # tapped right arrow -> card #3
            f_map1,       # dismissed card after attack 1 -> war map (1 remaining)
            f_card5,      # tapped base 5 directly -> card #5
            f_map0,       # dismissed card after attack 2 -> war map (0 remaining)
        ])
        device.screenshot.side_effect = lambda: next(seq)

        def fake_detect(frame, *, scan_bases=False):
            if frame is f_map2:
                return {'state': 'WAR_MAP', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 2, 'return_home': (103, 813), 'bases': {2: (990, 440)}}
            if frame is f_card2:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 2, 'target_index': 2, 'attack_enabled': True,
                        'attack': (1016, 685), 'right_arrow': (1185, 716), 'left_arrow': (414, 716),
                        'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_card3:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 2, 'target_index': 3, 'attack_enabled': True,
                        'attack': (1016, 685), 'right_arrow': (1185, 716), 'left_arrow': (414, 716),
                        'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_card3_after:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 1, 'target_index': 3, 'attack_enabled': False,
                        'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_map1:
                return {'state': 'WAR_MAP', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 1, 'return_home': (103, 813), 'bases': {5: (652, 752)}}
            if frame is f_card5:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 1, 'target_index': 5, 'attack_enabled': True,
                        'attack': (1016, 685), 'right_arrow': (1185, 716), 'left_arrow': (414, 716),
                        'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_card5_after:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 0, 'target_index': 5, 'attack_enabled': False,
                        'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_map0:
                return {'state': 'WAR_MAP', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 0, 'return_home': (103, 813), 'bases': {}}
            return {'state': 'HOME'}

        deployed_dirs = []

        def fake_enter(_dev, frame, _screen, _rec):
            return f_battle1 if frame is f_card3 else f_battle2

        def fake_deploy(_dev, frame, direction, _tpl, _rng, _rec, **_kw):
            deployed_dirs.append(direction)
            return frame

        def fake_wait_exit(_dev, _rec, frame=None):
            if frame is f_battle1:
                return f_card3_after, fake_detect(f_card3_after)
            return f_card5_after, fake_detect(f_card5_after)

        with (
            patch.object(cw_workflow, 'wait_home', return_value=f_home),
            patch.object(cw_workflow, 'clan_war_entrance', return_value={'target': (90, 586), 'badge': 2}),
            patch.object(cw_workflow, 'detect_clan_war', side_effect=fake_detect),
            patch.object(cw_workflow, '_enter_war_battle', side_effect=fake_enter),
            patch.object(cw_workflow, '_deploy_war_army', side_effect=fake_deploy),
            patch.object(cw_workflow, '_wait_one_star_and_exit', side_effect=fake_wait_exit),
            patch.object(cw_workflow, 'sleep_jitter'),
        ):
            result = cw_workflow.attack_clan_war(
                device,
                [{'index': 3, 'direction': '左上'}, {'index': 5, 'direction': '右下'}],
                templates={},
            )

        self.assertEqual(result['status'], 'DONE')
        self.assertEqual(result['completed_attacks'], 2)
        self.assertEqual(deployed_dirs, ['左上', '右下'])
        self.assertEqual(result['remaining_attacks'], 0)


class ClanWarStoreAndAdapterTest(unittest.TestCase):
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

    def test_schema_validation(self):
        with self.assertRaises(ValidationError):
            ClanWarStart(
                scan_id='scan1',
                config_version=self.data['config_version'],
                account_ids=[self.ids[0]],
                targets=[{'index': 3, 'direction': '左上'}, {'index': 3, 'direction': '右下'}],
            )
        with self.assertRaises(ValidationError):
            ClanWarStart(
                scan_id='scan1',
                config_version=self.data['config_version'],
                account_ids=[self.ids[0]],
                targets=[{'index': 3, 'direction': '无效'}],
            )

    def test_store_create_progress_and_log(self):
        start = ClanWarStart(
            scan_id='scan1',
            config_version=self.data['config_version'],
            account_ids=[self.ids[0], self.ids[1]],
            targets=[
                {'index': 3, 'direction': '左上'},
                {'index': 7, 'direction': '右下'},
            ],
        )
        job = self.store.create('dev1', start)
        self.assertEqual(job['kind'], 'clan_war')
        self.assertEqual(len(job['queue']), 2)
        self.assertEqual(job['queue'][0]['targets'], [
            {'index': 3, 'direction': '左上'},
            {'index': 7, 'direction': '右下'},
        ])

        progress = self.store.progress(job['run_id'])
        self.assertEqual(progress['targets'], [
            {'index': 3, 'direction': '左上'},
            {'index': 7, 'direction': '右下'},
        ])

        log_text = self.store.format_run_log(job['run_id'])
        self.assertIn('部落战', log_text)
        self.assertIn('3号(左上)', log_text)
        self.assertIn('7号(右下)', log_text)

    def test_reject_unknown_account(self):
        start = ClanWarStart(
            scan_id='scan1',
            config_version=self.data['config_version'],
            account_ids=[99999],
            targets=[{'index': 1, 'direction': '上'}],
        )
        with self.assertRaises(Conflict):
            self.store.create('dev1', start)

    def test_execute_clan_war_adapter(self):
        queue = [
            {
                'id': 1, 'name': 'acc1', 'village': 'V1', 'ordinal': 1, 'tasks': ['clan_war'],
                'targets': [{'index': 3, 'direction': '左上'}, {'index': 5, 'direction': '右下'}],
                'deploy_units': None,
            },
        ]
        events = []
        with (
            patch.object(adapters, '_prepare_queue', return_value=(queue, 'acc1')),
            patch.object(adapters, '_enter_account', return_value=_blank_frame()),
            patch.object(adapters, '_templates', return_value={}),
            patch.object(adapters, 'attack_clan_war', return_value={
                'status': 'DONE',
                'completed_attacks': 2,
                'attacked_targets': [{'index': 3, 'direction': '左上'}, {'index': 5, 'direction': '右下'}],
                'skipped_targets': [],
                'remaining_attacks': 0,
            }),
        ):
            status = adapters.execute_clan_war(
                MagicMock(), queue, lambda s, m, **kw: events.append((s, m, kw)),
            )
        self.assertEqual(status, 'done')
        done_tasks = [e for e in events if e[0] == 'done' and e[2].get('task') == 'clan_war']
        self.assertEqual(len(done_tasks), 1)
        self.assertEqual(done_tasks[0][2]['details']['completed_attacks'], 2)

    def test_store_clan_war_uses_home_army_and_restart(self):
        from autoclash.web.schemas import Patch
        style = {
            'name': '龙球流',
            'mode': 'all',
            'match_troops': ['气球兵', '飞龙'],
            'deploy_units': ['飞龙', '狂暴法术', '飞艇'],
            'siege_priority': ['飞艇'],
        }
        self.store.patch('dev1', Patch(
            config_version=self.data['config_version'],
            account_ids=[self.ids[0]],
            changes={'home': {
                'deploy_units': ['飞龙', '弓箭女皇'],
                'siege_priority': ['飞艇'],
                'army_styles': [style],
            }},
        ))
        data = self.store.accounts('dev1')

        start = ClanWarStart(
            scan_id='scan1',
            config_version=data['config_version'],
            account_ids=[self.ids[0]],
            targets=[{'index': 2, 'direction': '左上'}],
            restart_after_deploy=True,
        )
        job = self.store.create('dev1', start)
        entry = job['queue'][0]
        self.assertTrue(entry['restart_after_deploy'])
        self.assertEqual(entry['deploy_units'], ['飞龙', '弓箭女皇'])
        self.assertEqual(entry['siege_priority'], ['飞艇'])
        self.assertEqual(entry['army_styles'], [style])

    def test_clan_war_restart_after_deploy_reenters_for_second_attack(self):
        f_home = _blank_frame(1)
        f_map2 = _blank_frame(2)
        f_card3 = _blank_frame(3)
        f_battle1 = _blank_frame(4)
        f_home2 = _blank_frame(5)
        f_map1 = _blank_frame(6)
        f_card5 = _blank_frame(7)
        f_battle2 = _blank_frame(8)
        f_home3 = _blank_frame(9)

        device = MagicMock()
        device.tap.side_effect = lambda x, y, **_k: (x, y)

        def fake_detect(frame, *, scan_bases=False):
            if frame is f_battle1 or frame is f_battle2:
                return {'state': 'BATTLE'}
            if frame is f_map2:
                return {'state': 'WAR_MAP', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 2, 'return_home': (103, 813), 'bases': {3: (990, 440)}}
            if frame is f_card3:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 2, 'target_index': 3, 'attack_enabled': True,
                        'attack': (1016, 685), 'dismiss': (280, 420), 'return_home': (103, 813)}
            if frame is f_map1:
                return {'state': 'WAR_MAP', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 1, 'return_home': (103, 813), 'bases': {5: (652, 752)}}
            if frame is f_card5:
                return {'state': 'WAR_BASE_CARD', 'battle_day': True, 'is_enemy_map': True,
                        'remaining_attacks': 1, 'target_index': 5, 'attack_enabled': True,
                        'attack': (1016, 685), 'dismiss': (280, 420), 'return_home': (103, 813)}
            return {'state': 'HOME'}

        screenshots = iter([f_map2, f_card3, f_map1, f_card5])
        device.screenshot.side_effect = lambda: next(screenshots)
        stop_flags = []

        def fake_deploy(_dev, frame, _dir, _tpl, _rng, _rec, **kw):
            stop_flags.append(kw.get('stop_at_one'))
            return frame

        with (
            patch.object(cw_workflow, 'wait_home', side_effect=[f_home, f_home2, f_home3]),
            patch.object(cw_workflow, 'clan_war_entrance', return_value={'target': (90, 586), 'badge': 2}),
            patch.object(cw_workflow, 'detect_clan_war', side_effect=fake_detect),
            patch.object(cw_workflow, '_enter_war_battle', side_effect=[f_battle1, f_battle2]),
            patch.object(cw_workflow, '_deploy_war_army', side_effect=fake_deploy),
            patch.object(cw_workflow, '_return_to_home') as return_home,
            patch.object(cw_workflow, 'sleep_jitter'),
            patch('time.sleep'),
        ):
            result = cw_workflow.attack_clan_war(
                device,
                [{'index': 3, 'direction': '左上'}, {'index': 5, 'direction': '右下'}],
                templates={},
                restart_after_deploy=True,
            )

        self.assertEqual(result['status'], 'DONE')
        self.assertEqual(result['completed_attacks'], 2)
        self.assertEqual(result['remaining_attacks'], 0)
        self.assertEqual(stop_flags, [False, False])
        self.assertEqual(device.restart_game.call_count, 2)
        return_home.assert_not_called()

    def test_store_and_adapter_preserve_custom_clan_war_order(self):
        start = ClanWarStart(
            scan_id='scan1',
            config_version=self.data['config_version'],
            account_ids=[self.ids[1], self.ids[0]],
            targets=[{'index': 1, 'direction': '左上'}],
            custom_order=True,
        )
        job = self.store.create('dev1', start)
        self.assertTrue(job['preserve_order'])
        self.assertEqual([a['id'] for a in job['queue']], [self.ids[1], self.ids[0]])

        # Even if currently logged into the second account (id1), preserve_order must NOT rotate.
        with patch.object(adapters, 'detect_current_account', return_value='id1'):
            ordered, active = adapters._prepare_queue(
                MagicMock(), job['queue'], lambda *a, **kw: None, None, preserve_order=True,
            )
        self.assertEqual([a['name'] for a in ordered], ['id2', 'id1'])
        self.assertIsNone(active)
