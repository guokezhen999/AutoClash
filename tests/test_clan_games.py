"""Tests for Clan Games catalog, vision, workflow, storage, and web API."""

import asyncio
import json
from pathlib import Path
import random
import shutil
import unittest
from unittest.mock import patch

import cv2
from fastapi import HTTPException
from fastapi.responses import FileResponse
import numpy as np

from autoclash.cli.tools.clan_games_crop import (
    detect_board_layout,
    parse_crop_items,
    save_cropped_tasks,
)
from autoclash.runner.queue import build_queue
from autoclash.vision.clan_games import detect_clan_games, parse_score_text
from autoclash.vision.clan_games_catalog import (
    clan_games_catalog_payload,
    clan_games_issue,
    default_clan_games_tasks,
    load_clan_games_catalog,
    normalize_clan_games_config,
    normalize_clan_games_tasks,
)
from autoclash.web.app import clan_games_catalog, clan_games_task_icon
from autoclash.web.schemas import Patch
from autoclash.web.store import Store
from autoclash.workflows import clan_games as cg_workflow


PIPELINE_DIR = Path(__file__).resolve().parents[1] / 'cache/pipeline/clan_games'


class ClanGamesCatalogTests(unittest.TestCase):
    def test_default_catalog_loads_tasks_with_unified_icons(self):
        catalog = load_clan_games_catalog()
        expected_ids = [
            'destroy_mortar',
            'destroy_air_sweeper',
            'destroy_gold_mine',
            'destroy_buildings',
            'destroy_builder_hut',
            'destroy_air_defense',
            'destroy_dark_elixir_drill',
            'destroy_elixir_storage',
            'destroy_elixir_collector',
            'destroy_clan_castle',
            'destroy_bomb_tower',
            'destroy_laboratory',
            'destroy_spell_factory',
            'destroy_hidden_tesla',
            'destroy_gold_storage',
            'destroy_inferno_tower',
            'destroy_army_camp',
            'queen_hunt',
            'hero_hunt',
            'dark_elixir_heist',
            'gold_hunter',
            'dark_elixir_challenge',
            'elixir_heist',
            'elixir_challenge',
            'destruction_lord',
            'winning_streak',
            'star_collector',
        ]
        expected_categories = {
            'destroy_mortar': ('destroy_building', '摧毁建筑'),
            'destroy_air_sweeper': ('destroy_building', '摧毁建筑'),
            'destroy_gold_mine': ('destroy_building', '摧毁建筑'),
            'destroy_buildings': ('destroy_building', '摧毁建筑'),
            'destroy_builder_hut': ('destroy_building', '摧毁建筑'),
            'destroy_air_defense': ('destroy_building', '摧毁建筑'),
            'destroy_dark_elixir_drill': ('destroy_building', '摧毁建筑'),
            'destroy_elixir_storage': ('destroy_building', '摧毁建筑'),
            'destroy_elixir_collector': ('destroy_building', '摧毁建筑'),
            'destroy_clan_castle': ('destroy_building', '摧毁建筑'),
            'destroy_bomb_tower': ('destroy_building', '摧毁建筑'),
            'destroy_laboratory': ('destroy_building', '摧毁建筑'),
            'destroy_spell_factory': ('destroy_building', '摧毁建筑'),
            'destroy_hidden_tesla': ('destroy_building', '摧毁建筑'),
            'destroy_gold_storage': ('destroy_building', '摧毁建筑'),
            'destroy_inferno_tower': ('destroy_building', '摧毁建筑'),
            'destroy_army_camp': ('destroy_building', '摧毁建筑'),
            'queen_hunt': ('kill_hero', '击杀英雄'),
            'hero_hunt': ('kill_hero', '击杀英雄'),
            'dark_elixir_heist': ('collect_resource', '获得资源'),
            'gold_hunter': ('collect_resource', '获得资源'),
            'dark_elixir_challenge': ('collect_resource', '获得资源'),
            'elixir_heist': ('collect_resource', '获得资源'),
            'elixir_challenge': ('collect_resource', '获得资源'),
            'destruction_lord': ('attack', '进攻任务'),
            'winning_streak': ('attack', '进攻任务'),
            'star_collector': ('attack', '进攻任务'),
        }
        self.assertEqual(list(catalog.keys()), expected_ids)
        for task_id, (cat_key, cat_label) in expected_categories.items():
            self.assertEqual(catalog[task_id].category, cat_key)
            self.assertEqual(catalog[task_id].category_label, cat_label)
        self.assertEqual(catalog['destroy_mortar'].label, '摧毁迫击炮')
        self.assertEqual(catalog['destroy_air_sweeper'].label, '摧毁空气炮')
        self.assertEqual(catalog['queen_hunt'].label, '悬赏女皇')
        self.assertEqual(catalog['destroy_gold_mine'].label, '摧毁金矿')
        self.assertEqual(catalog['destroy_buildings'].label, '摧毁建筑')
        self.assertEqual(catalog['destruction_lord'].label, '毁灭领主')
        self.assertEqual(catalog['destroy_builder_hut'].label, '小屋破坏王')
        self.assertEqual(catalog['destroy_air_defense'].label, '摧毁防空火箭')
        self.assertEqual(catalog['dark_elixir_heist'].label, '暗黑重油大案')
        self.assertEqual(catalog['winning_streak'].label, '连胜连捷')
        self.assertEqual(catalog['destroy_dark_elixir_drill'].label, '摧毁暗黑重油钻井')
        self.assertEqual(catalog['gold_hunter'].label, '金币猎手')
        self.assertEqual(catalog['dark_elixir_challenge'].label, '暗黑重油挑战')
        self.assertEqual(catalog['destroy_elixir_storage'].label, '摧毁圣水瓶')
        self.assertEqual(catalog['destroy_elixir_collector'].label, '拆除圣水收集器')
        self.assertEqual(catalog['destroy_clan_castle'].label, '攻占部落城堡')
        self.assertEqual(catalog['destroy_bomb_tower'].label, '摧毁炸弹塔')
        self.assertEqual(catalog['hero_hunt'].label, '悬赏英雄')
        self.assertEqual(catalog['destroy_laboratory'].label, '扫荡实验室')
        self.assertEqual(catalog['destroy_spell_factory'].label, '破坏法术工厂')
        self.assertEqual(catalog['destroy_hidden_tesla'].label, '摧毁特斯拉电磁塔')
        self.assertEqual(catalog['destroy_gold_storage'].label, '摧毁储金罐')
        self.assertEqual(catalog['destroy_inferno_tower'].label, '摧毁地狱之塔')
        self.assertEqual(catalog['star_collector'].label, '胜利之星收藏家')
        self.assertEqual(catalog['destroy_army_camp'].label, '全力拆营')
        self.assertEqual(catalog['elixir_heist'].label, '斩获圣水')
        self.assertEqual(catalog['elixir_challenge'].label, '圣水挑战')
        for spec in catalog.values():
            self.assertTrue(spec.icon_path.is_file())
            for path in (spec.icon_paths or (spec.icon_path,)):
                self.assertTrue(path.is_file())
                img = cv2.imread(str(path))
                self.assertEqual(img.shape[:2], (96, 120))
        self.assertEqual(len(catalog['destroy_gold_mine'].icon_paths), 2)
        self.assertEqual(len(catalog['destroy_dark_elixir_drill'].icon_paths), 2)
        self.assertEqual(len(catalog['destroy_elixir_storage'].icon_paths), 2)
        self.assertEqual(len(catalog['destroy_laboratory'].icon_paths), 2)
        self.assertEqual(len(catalog['destroy_army_camp'].icon_paths), 2)
        self.assertEqual(default_clan_games_tasks(), tuple(expected_ids))

    def test_extensible_catalog_supports_manifest_and_auto_discovery(self):
        tmp = Path(self.id().replace('.', '_'))
        root = Path('/tmp') / f'autoclash_cg_test_{tmp.name}'
        shutil.rmtree(root, ignore_errors=True)
        try:
            tasks_dir = root / 'tasks'
            tasks_dir.mkdir(parents=True)
            dummy = np.zeros((32, 32, 3), dtype=np.uint8)
            cv2.imwrite(str(tasks_dir / 'custom_a.png'), dummy)
            cv2.imwrite(str(tasks_dir / '摧毁加农炮.png'), dummy)
            (root / 'tasks.json').write_text(json.dumps({
                'tasks': [
                    {'id': 'custom_a', 'label': '自定义任务A', 'icon': 'custom_a.png', 'default': True},
                ]
            }, ensure_ascii=False), encoding='utf-8')

            catalog = load_clan_games_catalog(root)
            self.assertIn('custom_a', catalog)
            self.assertEqual(catalog['custom_a'].label, '自定义任务A')
            self.assertTrue(catalog['custom_a'].default)
            self.assertIn('摧毁加农炮', catalog)
            self.assertEqual(catalog['摧毁加农炮'].label, '摧毁加农炮')
            self.assertTrue(catalog['摧毁加农炮'].default)
            self.assertEqual(default_clan_games_tasks(root), ('custom_a', '摧毁加农炮'))

            payload = clan_games_catalog_payload(root)
            self.assertEqual(len(payload), 2)
            self.assertTrue(payload[0]['icon_url'].startswith('/api/clan-games/tasks/'))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_validation_and_normalization(self):
        with self.assertRaises(ValueError):
            normalize_clan_games_tasks(['nonexistent_task'], strict=True)

        cfg = normalize_clan_games_config({'enabled': True, 'mode': 'accept', 'tasks': []})
        self.assertIsNotNone(clan_games_issue(cfg))

        abandon_cfg = normalize_clan_games_config({'enabled': True, 'mode': 'abandon_only', 'tasks': []})
        self.assertIsNone(clan_games_issue(abandon_cfg))


class ClanGamesVisionTests(unittest.TestCase):
    def test_parse_score_text(self):
        self.assertEqual(parse_score_text('0/10000'), (0, 10000))
        self.assertEqual(parse_score_text('3,450 / 4,000'), (3450, 4000))
        self.assertEqual(parse_score_text('O/4000'), (0, 4000))
        self.assertEqual(parse_score_text('abc'), (None, None))

    @unittest.skipUnless(PIPELINE_DIR.is_dir(), 'Reference clan_competition screenshots not present')
    def test_detect_reference_screenshots(self):
        home_path = PIPELINE_DIR / '20261223_184830_543680.png'
        if home_path.is_file():
            home_img = cv2.imread(str(home_path))
            home = detect_clan_games(home_img)
            self.assertEqual(home['state'], 'HOME')
            self.assertIsNotNone(home['target'])
            self.assertGreater(home['target'][1], 290)
            self.assertAlmostEqual(home['target'][0], 759, delta=10)
            self.assertAlmostEqual(home['target'][1], 328, delta=10)

            # Entrance uses caravan template matching, NOT the floating "选择" OCR bubble
            masked_home = home_img.copy()
            masked_home[240:290, 710:805] = 0
            masked_det = detect_clan_games(masked_home)
            self.assertEqual(masked_det['state'], 'HOME')
            self.assertEqual(masked_det['target'], home['target'])

            # Zoomed-in caravan should also be detected via multi-scale template matching
            zoomed_home = home_img.copy()
            caravan_patch = cv2.resize(home_img[280:380, 700:820], None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)
            zoomed_home[280:380, 700:820] = 0
            h, w = caravan_patch.shape[:2]
            zoomed_home[220:220 + h, 500:500 + w] = caravan_patch
            zoomed_det = detect_clan_games(zoomed_home)
            self.assertEqual(zoomed_det['state'], 'HOME')
            self.assertIsNotNone(zoomed_det['target'])
            self.assertAlmostEqual(zoomed_det['target'][0], 500 + round(59 * 1.6), delta=12)

        # Home screenshot without the caravan should return HOME with target=None
        no_caravan_path = PIPELINE_DIR.parent / 'require' / '20261220_102410_092569.png'
        if no_caravan_path.is_file():
            no_caravan = detect_clan_games(cv2.imread(str(no_caravan_path)))
            self.assertEqual(no_caravan['state'], 'HOME')
            self.assertIsNone(no_caravan['target'])

        board1_path = PIPELINE_DIR / '20261223_184835_687194.png'
        if board1_path.is_file():
            board1 = detect_clan_games(cv2.imread(str(board1_path)))
            self.assertEqual(board1['state'], 'BOARD')
            self.assertEqual((board1['score'], board1['max_score']), (0, 10000))
            self.assertFalse(board1['has_active_task'])
            self.assertIsNone(board1['active_card'])
            self.assertEqual(len(board1['cards']), 8)
            self.assertEqual(board1['cards'][2]['task_id'], 'destroy_mortar')
            self.assertEqual(board1['cards'][2]['points'], 300)
            self.assertEqual(board1['cards'][3]['task_id'], 'destroy_mortar')
            self.assertEqual(board1['cards'][3]['points'], 600)
            self.assertEqual(board1['cards'][4]['task_id'], 'destroy_air_sweeper')
            self.assertEqual(board1['cards'][5]['task_id'], 'queen_hunt')
            self.assertIsNone(board1['cards'][0]['task_id'])
            self.assertIsNone(board1['cards'][6]['task_id'])

        board2_path = PIPELINE_DIR / '20261223_184855_476917.png'
        if board2_path.is_file():
            board2 = detect_clan_games(cv2.imread(str(board2_path)))
            self.assertEqual(board2['state'], 'BOARD')
            self.assertEqual(board2['cards'][0]['task_id'], 'destroy_air_sweeper')
            self.assertEqual(board2['cards'][1]['task_id'], 'queen_hunt')
            self.assertEqual(board2['cards'][4]['task_id'], 'destroy_gold_mine')
            self.assertEqual(board2['cards'][4]['points'], 600)
            self.assertEqual(board2['cards'][7]['task_id'], 'winning_streak')
            self.assertEqual(board2['cards'][7]['points'], 800)

        board3_path = PIPELINE_DIR / '20261224_115639_760564.png'
        if board3_path.is_file():
            board3 = detect_clan_games(cv2.imread(str(board3_path)))
            self.assertEqual(board3['state'], 'BOARD')
            self.assertEqual(
                [c['task_id'] for c in board3['cards']],
                [
                    'destroy_mortar',
                    None,
                    None,
                    'destroy_buildings',
                    None,
                    'destruction_lord',
                    'destroy_builder_hut',
                    'destroy_air_defense',
                ],
            )

        board4_path = PIPELINE_DIR / '20261224_115704_199066.png'
        if board4_path.is_file():
            board4 = detect_clan_games(cv2.imread(str(board4_path)))
            self.assertEqual(board4['state'], 'BOARD')
            self.assertEqual(
                [c['task_id'] for c in board4['cards']],
                [
                    None,
                    'destruction_lord',
                    'destroy_builder_hut',
                    'destroy_air_defense',
                    'dark_elixir_heist',
                    'destroy_air_sweeper',
                    'winning_streak',
                    None,
                ],
            )

        board5_path = PIPELINE_DIR / '20261224_123455_230293.png'
        if board5_path.is_file():
            board5 = detect_clan_games(cv2.imread(str(board5_path)))
            self.assertEqual(board5['state'], 'BOARD')
            self.assertEqual(
                [c['task_id'] for c in board5['cards']],
                [
                    None,
                    None,
                    'destroy_dark_elixir_drill',
                    'gold_hunter',
                    None,
                    'dark_elixir_challenge',
                    'destroy_elixir_storage',
                    'winning_streak',
                ],
            )

        board6_path = PIPELINE_DIR / '20261224_123923_825979.png'
        if board6_path.is_file():
            board6 = detect_clan_games(cv2.imread(str(board6_path)))
            self.assertEqual(board6['state'], 'BOARD')
            self.assertEqual(
                [c['task_id'] for c in board6['cards']],
                [
                    None,
                    None,
                    'destroy_dark_elixir_drill',
                    'gold_hunter',
                    None,
                    'dark_elixir_challenge',
                    'winning_streak',
                    'destroy_elixir_collector',
                ],
            )

        gold_variant_path = PIPELINE_DIR / '20261224_132206_078069.png'
        if gold_variant_path.is_file():
            board7 = detect_clan_games(cv2.imread(str(gold_variant_path)))
            self.assertEqual(board7['state'], 'BOARD')
            self.assertEqual(
                [c['task_id'] for c in board7['cards']],
                [
                    None,
                    'destroy_dark_elixir_drill',
                    None,
                    'destroy_elixir_collector',
                    'destroy_gold_mine',
                    None,
                    'dark_elixir_challenge',
                    None,
                ],
            )

        board8_path = PIPELINE_DIR / '20261225_115301_363589.png'
        if board8_path.is_file():
            board8 = detect_clan_games(cv2.imread(str(board8_path)))
            self.assertEqual(board8['state'], 'BOARD')
            self.assertEqual((board8['score'], board8['max_score']), (1100, 10000))
            self.assertEqual(
                [c['task_id'] for c in board8['cards']],
                [
                    'destroy_hidden_tesla',
                    'destroy_gold_storage',
                    'star_collector',
                    'gold_hunter',
                    'destroy_hidden_tesla',
                    'destruction_lord',
                    'destroy_elixir_storage',
                    'gold_hunter',
                ],
            )

        board9_path = PIPELINE_DIR / '20261225_170002_560664.png'
        if board9_path.is_file():
            board9 = detect_clan_games(cv2.imread(str(board9_path)))
            self.assertEqual(board9['state'], 'BOARD')
            self.assertEqual((board9['score'], board9['max_score']), (2100, 10000))
            self.assertEqual(
                [c['task_id'] for c in board9['cards']],
                [
                    'destroy_dark_elixir_drill',
                    None,
                    'elixir_heist',
                    'hero_hunt',
                    'destroy_laboratory',
                    'destruction_lord',
                    None,
                    'destroy_inferno_tower',
                ],
            )

        board10_path = PIPELINE_DIR / '20261226_223643_173786.png'
        if board10_path.is_file():
            board10 = detect_clan_games(cv2.imread(str(board10_path)))
            self.assertEqual(board10['state'], 'BOARD')
            self.assertEqual(
                [board10['cards'][i]['task_id'] for i in (2, 6, 7)],
                ['elixir_heist', 'destroy_army_camp', 'elixir_challenge'],
            )

        camp_variants_path = PIPELINE_DIR / '20261226_223941_549968.png'
        if camp_variants_path.is_file():
            board = detect_clan_games(cv2.imread(str(camp_variants_path)))
            self.assertEqual(
                [i for i, card in enumerate(board['cards']) if card['task_id'] == 'destroy_army_camp'],
                [2, 7],
            )

        detail1_path = PIPELINE_DIR / '20261223_184901_301626.png'
        if detail1_path.is_file():
            detail1 = detect_clan_games(cv2.imread(str(detail1_path)))
            self.assertEqual(detail1['state'], 'DETAIL_START')
            self.assertIsNotNone(detail1['start'])

        detail2_path = PIPELINE_DIR / '20261223_184908_490458.png'
        if detail2_path.is_file():
            detail2 = detect_clan_games(cv2.imread(str(detail2_path)))
            self.assertEqual(detail2['state'], 'DETAIL_START')
            self.assertIsNotNone(detail2['start'])

        abandon_path = PIPELINE_DIR / '20261223_184917_129245.png'
        if abandon_path.is_file():
            abandon = detect_clan_games(cv2.imread(str(abandon_path)))
            self.assertEqual(abandon['state'], 'DETAIL_ABANDON')
            self.assertIsNotNone(abandon['abandon'])

        confirm_path = PIPELINE_DIR / '20261223_184922_151659.png'
        if confirm_path.is_file():
            confirm = detect_clan_games(cv2.imread(str(confirm_path)))
            self.assertEqual(confirm['state'], 'CONFIRM_ABANDON')
            self.assertIsNotNone(confirm['confirm'])
            self.assertIsNotNone(confirm['cancel'])

        active_path = PIPELINE_DIR / '20261225_115912_455720.png'
        if active_path.is_file():
            active = detect_clan_games(cv2.imread(str(active_path)))
            self.assertEqual(active['state'], 'BOARD')
            self.assertEqual(active['board_state'], 'ACTIVE_TASK')
            self.assertTrue(active['has_active_task'])
            self.assertIsNotNone(active['active_card'])
            self.assertFalse(active['has_failed_task'])
            self.assertEqual((active['score'], active['max_score']), (1100, 10000))

        failed_path = PIPELINE_DIR / '20261225_115330_980034.png'
        if failed_path.is_file():
            failed = detect_clan_games(cv2.imread(str(failed_path)))
            self.assertEqual(failed['state'], 'BOARD')
            self.assertEqual(failed['board_state'], 'FAILED_TASK')
            self.assertTrue(failed['has_failed_task'])
            self.assertIsNotNone(failed['failed_card'])
            self.assertFalse(failed['has_active_task'])
            self.assertEqual((failed['score'], failed['max_score']), (900, 10000))

        failed_detail_path = PIPELINE_DIR / '20261225_115335_936088.png'
        if failed_detail_path.is_file():
            failed_detail = detect_clan_games(cv2.imread(str(failed_detail_path)))
            self.assertEqual(failed_detail['state'], 'DETAIL_ABANDON')
            self.assertIsNotNone(failed_detail['abandon'])
            self.assertAlmostEqual(failed_detail['abandon'][0], 1287, delta=15)
            self.assertAlmostEqual(failed_detail['abandon'][1], 432, delta=15)

        cooldown_path = PIPELINE_DIR / '20261225_121215_643350.png'
        if cooldown_path.is_file():
            cooldown = detect_clan_games(cv2.imread(str(cooldown_path)))
            self.assertEqual(cooldown['state'], 'COOLDOWN')
            self.assertIsNotNone(cooldown['close'])
            self.assertEqual((cooldown['score'], cooldown['max_score']), (900, 10000))


class _FakeDevice:
    def __init__(self, frames):
        self.frames = list(frames)
        self.index = 0
        self.taps = []
        self.swipes = []

    def screenshot(self):
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame

    def tap(self, x, y, **kwargs):
        self.taps.append((x, y))

    def swipe(self, x1, y1, x2, y2, duration, **kwargs):
        self.swipes.append((x1, y1, x2, y2, duration))


class ClanGamesWorkflowTests(unittest.TestCase):
    def _dummy_frame(self, value):
        return np.full((900, 1600, 3), value, dtype=np.uint8)

    def test_accepts_highest_point_matching_task(self):
        board_screen = {
            'state': 'BOARD',
            'score': 500,
            'max_score': 4000,
            'has_active_task': False,
            'close': (1418, 56),
            'active_card': None,
            'cards': [
                {'target': (685, 257), 'task_id': None, 'label': None, 'match_score': 0.0, 'matched': False, 'points': 300},
                {'target': (1071, 257), 'task_id': 'destroy_mortar', 'label': '摧毁迫击炮', 'match_score': 0.99, 'matched': True, 'points': 300},
                {'target': (1265, 257), 'task_id': 'destroy_mortar', 'label': '摧毁迫击炮', 'match_score': 0.99, 'matched': True, 'points': 600},
            ],
        }
        screens = [
            {'state': 'HOME', 'target': (760, 326)},
            board_screen,
            board_screen,
            {'state': 'DETAIL_START', 'start': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        device = _FakeDevice([self._dummy_frame(i * 10) for i in range(10)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'max_score': 4000,
                'after_max_score': 'stop',
                'tasks': ['destroy_mortar'],
            })
        self.assertEqual(result['status'], 'ACCEPTED')
        self.assertEqual(result['points'], 600)
        self.assertIn((1265, 257), device.taps)
        self.assertIn((810, 441), device.taps)

    def test_abandons_random_card_when_no_matching_task(self):
        screens = [
            {
                'state': 'BOARD',
                'score': 0,
                'max_score': 4000,
                'has_active_task': False,
                'close': (1418, 56),
                'active_card': (685, 255),
                'cards': [
                    {'target': (685, 257), 'task_id': None, 'label': None, 'match_score': 0.0, 'matched': False, 'points': 300},
                ],
            },
            {
                'state': 'BOARD',
                'score': 0,
                'max_score': 4000,
                'has_active_task': False,
                'close': (1418, 56),
                'active_card': (685, 255),
                'cards': [
                    {'target': (685, 257), 'task_id': None, 'label': None, 'match_score': 0.0, 'matched': False, 'points': 300},
                ],
            },
            {'state': 'DETAIL_START', 'start': (1137, 441), 'title': '解除警戒', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (1137, 441), 'title': '解除警戒', 'close': (1418, 56)},
            {'state': 'CONFIRM_ABANDON', 'confirm': (973, 584), 'cancel': (623, 584), 'close': (623, 584)},
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        # Identical frames so scroll sees moved=False immediately after 1 swipe
        device = _FakeDevice([self._dummy_frame(50) for _ in range(12)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'max_score': 4000,
                'after_max_score': 'stop',
                'tasks': ['destroy_gold_mine'],
            }, rng=random.Random(1))
        self.assertEqual(result['status'], 'ABANDONED')
        self.assertEqual(result['title'], '解除警戒')
        self.assertIn((973, 584), device.taps)

    def test_stops_when_max_score_reached(self):
        screens = [
            {
                'state': 'BOARD',
                'score': 4000,
                'max_score': 10000,
                'has_active_task': False,
                'close': (1418, 56),
                'active_card': (685, 255),
                'cards': [],
            },
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        device = _FakeDevice([self._dummy_frame(10) for _ in range(6)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'max_score': 4000,
                'after_max_score': 'stop',
                'tasks': ['destroy_mortar'],
            })
        self.assertEqual(result['status'], 'SCORE_REACHED')

    def test_switches_to_abandon_non_target_after_max_score(self):
        screens = [
            {
                'state': 'BOARD',
                'score': 3500,
                'max_score': 4000,
                'has_active_task': False,
                'close': (1418, 56),
                'active_card': (685, 255),
                'cards': [
                    {'target': (685, 257), 'task_id': None, 'label': None, 'match_score': 0.0, 'matched': False, 'points': 300},
                    {'target': (1265, 257), 'task_id': 'destroy_mortar', 'label': '摧毁迫击炮', 'match_score': 0.99, 'matched': True, 'points': 600},
                ],
            },
            {'state': 'DETAIL_START', 'start': (1137, 441), 'title': '解除警戒', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (1137, 441), 'title': '解除警戒', 'close': (1418, 56)},
            {'state': 'CONFIRM_ABANDON', 'confirm': (973, 584), 'cancel': (623, 584), 'close': (623, 584)},
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        device = _FakeDevice([self._dummy_frame(10) for _ in range(10)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'max_score': 3500,
                'after_max_score': 'abandon_only',
                'tasks': ['destroy_mortar'],
            }, rng=random.Random(1))
        self.assertEqual(result['status'], 'ABANDONED')
        # Should have clicked the non-matching card (685, 257), NOT the mortar card (1265, 257)
        self.assertIn((685, 257), device.taps)
        self.assertNotIn((1265, 257), device.taps)

    def test_abandon_scrolls_up_to_locate_active_card_and_recovers_from_blocked(self):
        # After starting a card from a scrolled-down board, popup closes to BOARD with active_card=None.
        # Workflow must wait, scroll up to find the yellow active card, and even recover from DETAIL_BLOCKED.
        screens = [
            {
                'state': 'BOARD',
                'score': 0,
                'max_score': 10000,
                'has_active_task': False,
                'close': (1418, 56),
                'active_card': None,
                'cards': [
                    {'target': (1071, 500), 'task_id': None, 'label': None, 'match_score': 0.0, 'matched': False, 'points': 300},
                ],
            },
            {'state': 'DETAIL_START', 'start': (810, 500), 'title': '狂暴药水挑战', 'close': (1418, 56)},
            # Poll for DETAIL_ABANDON sees BOARD with active_card=None (still scrolled down)
            {'state': 'BOARD', 'close': (1418, 56), 'active_card': None, 'has_active_task': False},
            # After scroll up, yellow active card appears at (685, 275)
            {'state': 'BOARD', 'close': (1418, 56), 'active_card': (685, 275), 'has_active_task': True},
            # Suppose first tap accidentally lands on DETAIL_BLOCKED -> dismiss via tab -> retry -> DETAIL_ABANDON
            {'state': 'DETAIL_BLOCKED', 'close': (1418, 56), 'title': '建筑大师基地破坏大师'},
            {'state': 'BOARD', 'close': (1418, 56), 'active_card': (685, 275), 'has_active_task': True},
            {'state': 'DETAIL_ABANDON', 'abandon': (1137, 441), 'title': '狂暴药水挑战', 'close': (1418, 56)},
            {'state': 'CONFIRM_ABANDON', 'confirm': (973, 584), 'cancel': (623, 584), 'close': (623, 584)},
            {'state': 'BOARD', 'close': (1418, 56), 'active_card': None, 'has_active_task': False},
            {'state': 'BOARD', 'close': (1418, 56), 'active_card': None, 'has_active_task': False},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        # Distinct frames so scroll-up sees moved=True
        device = _FakeDevice([self._dummy_frame(i * 15) for i in range(15)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'), \
                patch.object(cg_workflow, 'START_ABANDON_WAIT_TIMEOUT', 0.01):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'abandon_only',
                'max_score': None,
                'after_max_score': 'stop',
                'tasks': ['destroy_mortar'],
            }, rng=random.Random(1))
        self.assertEqual(result['status'], 'ABANDONED')
        self.assertEqual(result['title'], '狂暴药水挑战')
        # Must have scrolled up (start_y < end_y) before tapping the detected yellow card
        self.assertTrue(any(s[1] < s[3] for s in device.swipes))
        self.assertIn((685, 275), device.taps)
        self.assertIn((1137, 441), device.taps)
        self.assertIn((973, 584), device.taps)

    def test_cooldown_board_closes_immediately(self):
        screens = [
            {'state': 'HOME', 'target': (759, 328)},
            {'state': 'COOLDOWN', 'score': 900, 'max_score': 10000, 'close': (1418, 56)},
            {'state': 'COOLDOWN', 'score': 900, 'max_score': 10000, 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        device = _FakeDevice([self._dummy_frame(10) for _ in range(6)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'tasks': ['destroy_mortar'],
            })
        self.assertEqual(result['status'], 'COOLDOWN')
        self.assertEqual(result['score'], 900)
        self.assertIn((1418, 56), device.taps)

    def test_failed_task_abandons_closes_and_reenters_to_accept(self):
        idle_board = {
            'state': 'BOARD',
            'board_state': 'IDLE',
            'score': 900,
            'max_score': 10000,
            'has_active_task': False,
            'active_card': None,
            'has_failed_task': False,
            'failed_card': None,
            'close': (1418, 56),
            'cards': [
                {'target': (1265, 257), 'task_id': 'destroy_mortar', 'label': '摧毁迫击炮', 'match_score': 0.99, 'matched': True, 'points': 600},
            ],
        }
        screens = [
            # First entry: HOME -> BOARD (FAILED_TASK)
            {'state': 'HOME', 'target': (759, 328)},
            {'state': 'BOARD', 'board_state': 'FAILED_TASK', 'score': 900, 'max_score': 10000,
             'has_active_task': False, 'active_card': None, 'has_failed_task': True,
             'failed_card': (685, 272), 'cards': [], 'close': (1418, 56)},
            {'state': 'BOARD', 'board_state': 'FAILED_TASK', 'score': 900, 'max_score': 10000,
             'has_active_task': False, 'active_card': None, 'has_failed_task': True,
             'failed_card': (685, 272), 'cards': [], 'close': (1418, 56)},
            # Tap failed card -> DETAIL_ABANDON -> tap abandon -> BOARD
            {'state': 'DETAIL_ABANDON', 'abandon': (1287, 432), 'title': '捣毁金矿', 'close': (1418, 56)},
            {'state': 'BOARD', 'close': (1418, 56)},
            # Close back to HOME
            {'state': 'BOARD', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
            # Re-enter from HOME -> BOARD (IDLE) -> accept task -> close
            {'state': 'HOME', 'target': (759, 328)},
            idle_board,
            idle_board,
            {'state': 'DETAIL_START', 'start': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'DETAIL_ABANDON', 'abandon': (810, 441), 'title': '摧毁迫击炮', 'close': (1418, 56)},
            {'state': 'HOME', 'target': None},
        ]
        idx = {'i': 0}

        def fake_detect(*args, **kwargs):
            res = screens[min(idx['i'], len(screens) - 1)]
            idx['i'] += 1
            return res

        device = _FakeDevice([self._dummy_frame(i * 10) for i in range(20)])
        with patch.object(cg_workflow, 'detect_clan_games', side_effect=fake_detect), \
                patch.object(cg_workflow, 'sleep_jitter'):
            result = cg_workflow.run_clan_games(device, {
                'enabled': True,
                'mode': 'accept',
                'tasks': ['destroy_mortar'],
            })
        self.assertEqual(result['status'], 'ACCEPTED')
        self.assertEqual(result['task'], 'destroy_mortar')
        self.assertEqual(device.taps.count((759, 328)), 2)
        self.assertIn((685, 272), device.taps)
        self.assertIn((1287, 432), device.taps)
        self.assertIn((1265, 257), device.taps)


class ClanGamesStoreAndApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path('/tmp/autoclash_test_cg_store')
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

    def test_store_patch_and_queue_validation(self):
        expected_count = len(load_clan_games_catalog())
        data = self.store.accounts('emulator-5554')
        self.assertEqual(len(data['clan_games_tasks']), expected_count)
        acc = data['accounts'][0]
        self.assertFalse(acc['home']['clan_games']['enabled'])
        self.assertEqual(len(acc['home']['clan_games']['tasks']), expected_count)

        patch_body = Patch(
            config_version=data['config_version'],
            account_ids=[acc['id']],
            changes={
                'home': {
                    'clan_games': {
                        'enabled': True,
                        'mode': 'accept',
                        'max_score': 4000,
                        'after_max_score': 'abandon_only',
                        'tasks': ['destroy_mortar', 'destroy_gold_mine'],
                    }
                }
            },
        )
        self.store.patch('emulator-5554', patch_body)
        updated = self.store.accounts('emulator-5554')['accounts'][0]
        self.assertTrue(updated['home']['clan_games']['enabled'])
        self.assertEqual(updated['home']['clan_games']['max_score'], 4000)
        self.assertEqual(updated['home']['clan_games']['after_max_score'], 'abandon_only')
        self.assertEqual(updated['home']['clan_games']['tasks'], ['destroy_mortar', 'destroy_gold_mine'])

        queue = build_queue([updated])
        self.assertEqual(len(queue), 1)

        # Invalid when accept mode has no tasks
        bad = dict(updated, home=dict(updated['home'], clan_games={
            'enabled': True, 'mode': 'accept', 'max_score': None, 'after_max_score': 'stop', 'tasks': [],
        }))
        with self.assertRaises(ValueError):
            build_queue([bad])

    def test_store_patch_all_tasks_persists_dynamic_default(self):
        data = self.store.accounts('emulator-5554')
        acc = data['accounts'][0]
        all_tasks = list(default_clan_games_tasks())
        self.store.patch('emulator-5554', Patch(
            config_version=data['config_version'],
            account_ids=[acc['id']],
            changes={'home': {'clan_games': {'enabled': True, 'mode': 'accept', 'tasks': all_tasks}}},
        ))
        raw = self.store.db.execute('SELECT clan_games FROM accounts WHERE id=?', (acc['id'],)).fetchone()['clan_games']
        self.assertIsNone(json.loads(raw)['tasks'])
        loaded = self.store.accounts('emulator-5554')['accounts'][0]
        self.assertEqual(loaded['home']['clan_games']['tasks'], all_tasks)

    def test_store_migrate_preserves_clan_games(self):
        self.store.devices({'emulator-5556': {'model': 'Target', 'state': 'device'}})
        data = self.store.accounts('emulator-5554')
        acc_id = data['accounts'][0]['id']
        self.store.patch('emulator-5554', Patch(
            config_version=data['config_version'],
            account_ids=[acc_id],
            changes={'home': {'clan_games': {'enabled': True, 'mode': 'abandon_only', 'tasks': ['queen_hunt']}}},
        ))
        self.store.migrate('emulator-5554', 'emulator-5556')
        migrated = self.store.accounts('emulator-5556')['accounts'][0]
        self.assertTrue(migrated['home']['clan_games']['enabled'])
        self.assertEqual(migrated['home']['clan_games']['mode'], 'abandon_only')
        self.assertEqual(migrated['home']['clan_games']['tasks'], ['queen_hunt'])

    def test_web_api_catalog_and_icon_endpoint(self):
        payload = asyncio.run(clan_games_catalog())
        tasks = payload['tasks']
        self.assertEqual(len(tasks), len(load_clan_games_catalog()))
        self.assertEqual(tasks[0]['category'], 'destroy_building')
        self.assertEqual(tasks[0]['category_label'], '摧毁建筑')
        categories = {item['category']: item['category_label'] for item in tasks}
        self.assertEqual(categories, {
            'destroy_building': '摧毁建筑',
            'kill_hero': '击杀英雄',
            'collect_resource': '获得资源',
            'attack': '进攻任务',
        })

        resp = asyncio.run(clan_games_task_icon(tasks[0]['id']))
        self.assertIsInstance(resp, FileResponse)
        self.assertEqual(resp.media_type, 'image/png')
        self.assertTrue(Path(resp.path).is_file())

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(clan_games_task_icon('does_not_exist'))
        self.assertEqual(ctx.exception.status_code, 404)


class ClanGamesCropCliTests(unittest.TestCase):
    def test_parse_crop_items_formats(self):
        self.assertEqual(
            parse_crop_items(['2,4', '拆除圣水收集器']),
            [{'row': 2, 'col': 4, 'id': None, 'label': '拆除圣水收集器'}],
        )
        self.assertEqual(
            parse_crop_items(['(1,4)', '摧毁建筑'], explicit_id='destroy_buildings'),
            [{'row': 1, 'col': 4, 'id': 'destroy_buildings', 'label': '摧毁建筑'}],
        )
        self.assertEqual(
            parse_crop_items(['(1,3)摧毁暗黑重油钻井', '1,4=gold_hunter:金币猎手']),
            [
                {'row': 1, 'col': 3, 'id': None, 'label': '摧毁暗黑重油钻井'},
                {'row': 1, 'col': 4, 'id': 'gold_hunter', 'label': '金币猎手'},
            ],
        )

    @unittest.skipUnless(PIPELINE_DIR.is_dir(), 'Reference clan_games screenshots not present')
    def test_crop_top_and_bottom_layouts_and_variant(self):
        top_path = PIPELINE_DIR / '20261224_132619_125814.png'
        bottom_path = PIPELINE_DIR / '20261224_132624_068377.png'
        if not (top_path.is_file() and bottom_path.is_file()):
            self.skipTest('Reference top/bottom layout screenshots not present')

        top_img = cv2.imread(str(top_path))
        bottom_img = cv2.imread(str(bottom_path))
        self.assertEqual(detect_board_layout(top_img)[0], 'top')
        self.assertEqual(detect_board_layout(bottom_img)[0], 'bottom')

        tmp_root = Path('/tmp/autoclash_test_cg_crop_cli')
        shutil.rmtree(tmp_root, ignore_errors=True)
        try:
            res1 = save_cropped_tasks(
                top_path,
                parse_crop_items(['1,1=destroy_mortar:摧毁迫击炮', '(2,4)拆除圣水收集器']),
                root=tmp_root,
            )
            self.assertEqual([r['layout'] for r in res1], ['top', 'top'])
            self.assertEqual([r['action'] for r in res1], ['created', 'created'])

            res2 = save_cropped_tasks(
                bottom_path,
                parse_crop_items(['2,1', '摧毁金矿'], explicit_id='destroy_gold_mine'),
                root=tmp_root,
            )
            self.assertEqual(res2[0]['layout'], 'bottom')
            self.assertEqual(res2[0]['size'], [120, 96])

            # Adding a second variant to an existing task by Chinese label
            res3 = save_cropped_tasks(
                bottom_path,
                parse_crop_items(['2,3', '摧毁金矿']),
                root=tmp_root,
                variant=True,
            )
            self.assertEqual(res3[0]['action'], 'added_variant')
            self.assertTrue(res3[0]['icon'].endswith('destroy_gold_mine_2.png'))

            catalog = load_clan_games_catalog(tmp_root)
            self.assertEqual(len(catalog), 3)
            self.assertEqual(len(catalog['destroy_gold_mine'].icon_paths), 2)

            # Verify cropped templates match cleanly on both top and bottom screenshots
            det_top = detect_clan_games(top_img, catalog=catalog)
            self.assertEqual(det_top['cards'][0]['task_id'], 'destroy_mortar')
            self.assertEqual(det_top['cards'][7]['task_id'], '拆除圣水收集器')

            det_bottom = detect_clan_games(bottom_img, catalog=catalog)
            self.assertEqual(det_bottom['cards'][3]['task_id'], '拆除圣水收集器')
            self.assertEqual(det_bottom['cards'][4]['task_id'], 'destroy_gold_mine')
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
