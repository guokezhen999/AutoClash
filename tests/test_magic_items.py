import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY, Mock, patch

import cv2
import numpy as np

from autoclash.device.adb_device import normalize_frame
from autoclash.runner.queue import build_queue
from autoclash.vision.buy_magic_item import _tent, detect_buy_magic_item
from autoclash.vision.magic_item_catalog import (
    BUY_ITEMS, DEFAULT_BUY_ITEMS, DEFAULT_SELL_ITEMS, SELL_ITEMS,
    magic_item_catalog_payload, match_item_text, normalize_buy_items, normalize_sell_items,
)
from autoclash.vision.sell_magic_item import detect_sell_magic_item
from autoclash.web.schemas import Changes, Patch
from autoclash.web.store import Store
from autoclash.workflows import buy_magic_item as buy_workflow
from autoclash.workflows import sell_magic_item as sell_workflow


ROOT = Path(__file__).resolve().parents[1]
SELL_SHOTS = ROOT / 'cache/pipeline/sell_magic_items'
BUY_SHOTS = ROOT / 'cache/pipeline/buy_magic_items'


def _load(path: Path):
    frame = cv2.imread(str(path))
    assert frame is not None, f'missing image: {path}'
    return normalize_frame(frame)


class CatalogTest(unittest.TestCase):
    def test_expected_items_and_defaults(self):
        expected = {
            'power_potion', 'resource_potion', 'clock_tower_potion', 'hero_potion',
            'research_potion', 'pet_potion', 'builder_star_jar', 'wall_ring',
        }
        self.assertEqual(set(SELL_ITEMS), expected)
        self.assertEqual(set(BUY_ITEMS), expected)
        self.assertEqual(DEFAULT_SELL_ITEMS, ('resource_potion', 'clock_tower_potion', 'wall_ring'))
        self.assertEqual(DEFAULT_BUY_ITEMS, ('clock_tower_potion', 'resource_potion', 'wall_ring'))

    def test_normalization_dedupes_orders_and_validates(self):
        self.assertEqual(normalize_sell_items(None), DEFAULT_SELL_ITEMS)
        self.assertEqual(normalize_buy_items(None), DEFAULT_BUY_ITEMS)
        self.assertEqual(normalize_sell_items([]), ())
        self.assertEqual(normalize_buy_items([]), ())
        self.assertEqual(
            normalize_sell_items(['wall_ring', 'builder_star_jar', 'power_potion', 'wall_ring']),
            ('power_potion', 'builder_star_jar', 'wall_ring'),
        )
        self.assertEqual(
            normalize_buy_items(['wall_ring', 'builder_star_jar', 'clock_tower_potion']),
            ('clock_tower_potion', 'builder_star_jar', 'wall_ring'),
        )
        with self.assertRaises(ValueError):
            normalize_sell_items(['unknown_potion'])
        with self.assertRaises(ValueError):
            normalize_buy_items(['unknown_potion'])

    def test_aliases_and_payload(self):
        self.assertEqual(match_item_text('资源约水', SELL_ITEMS, exact=True), 'resource_potion')
        self.assertEqual(match_item_text('壁垒之式', BUY_ITEMS, exact=True), 'wall_ring')
        self.assertEqual(match_item_text('购买1x建筑大师星瓶?', BUY_ITEMS, exact=False), 'builder_star_jar')
        payload = magic_item_catalog_payload()
        self.assertEqual(len(payload['sell']), 8)
        self.assertEqual(len(payload['buy']), 8)
        self.assertNotIn('price', payload['sell'][0])
        self.assertIn('price', payload['buy'][0])


class TraderTentTest(unittest.TestCase):
    def test_new_badge_can_overlap_roof_but_is_not_a_target(self):
        crop = cv2.imread(str(ROOT / 'tests/fixtures/home/trader_new.jpg'))
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        frame[124:220, 320:392] = crop
        self.assertEqual(_tent(frame), (354, 190))
        # Move the badge down to obscure the upper part of the template.
        frame[134:177, 320:392] = crop[:43]
        self.assertEqual(_tent(frame), (354, 190))
        frame[177:220, 320:392] = 0
        self.assertIsNone(_tent(frame))

    def test_zoomed_tent_with_resource_bubble(self):
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        frame[560:656, 768:864] = cv2.imread(str(ROOT / 'tests/fixtures/home/trader_resource.jpg'))
        col, row = _tent(frame)
        self.assertAlmostEqual(col, 792, delta=2)
        self.assertAlmostEqual(row, 614, delta=2)

    def test_zoom_out_and_recheck_before_tapping(self):
        device = Mock()
        missing = (None, {'state': 'HOME', 'target': None})
        found = (None, {'state': 'HOME', 'target': (354, 190)})
        shop = (None, {'state': 'SHOP'})
        misses = [missing] * (1 + len(buy_workflow.TOP_LEFT_SWIPES))
        with (
            patch.object(buy_workflow, '_wait', side_effect=[*misses, found, shop]),
            patch.object(buy_workflow, 'zoom_out_home') as zoom,
            patch.object(buy_workflow, 'sleep_jitter'),
        ):
            self.assertIs(buy_workflow._open_shop(device, None), shop)
            zoom.assert_called_once_with(device)
            device.tap.assert_called_once_with(354, 190, jitter=ANY)

    def test_no_tap_when_still_hidden_after_zoom(self):
        device = Mock()
        with (
            patch.object(buy_workflow, '_wait', return_value=(None, {'state': 'HOME', 'target': None})),
            patch.object(buy_workflow, 'zoom_out_home') as zoom,
            patch.object(buy_workflow, 'sleep_jitter'),
        ):
            with self.assertRaisesRegex(ValueError, '未找到商人帐篷'):
                buy_workflow._open_shop(device, None)
            zoom.assert_called_once_with(device)
            device.tap.assert_not_called()


@unittest.skipUnless(SELL_SHOTS.is_dir() and BUY_SHOTS.is_dir(), 'pipeline screenshots unavailable')
class ScreenshotDetectionTest(unittest.TestCase):
    def test_sell_inventory_row1_and_row2(self):
        screen = detect_sell_magic_item(_load(SELL_SHOTS / '20261213_205946.png'))
        self.assertEqual(screen['state'], 'INVENTORY')
        items = screen['items']
        self.assertEqual(set(items), set(SELL_ITEMS))
        self.assertEqual(items['power_potion']['count'], 5)
        self.assertEqual(items['resource_potion']['count'], 2)
        self.assertEqual(items['clock_tower_potion']['count'], 4)
        self.assertEqual(items['hero_potion']['count'], 5)
        self.assertEqual(items['research_potion']['count'], 6)
        self.assertEqual(items['pet_potion']['count'], 5)
        self.assertEqual(items['builder_star_jar']['count'], 2)
        self.assertFalse(items['wall_ring']['count_visible'])

    def test_sell_inventory_scrolled_and_subset(self):
        screen = detect_sell_magic_item(
            _load(SELL_SHOTS / '20261213_210000.png'),
            items=('pet_potion', 'builder_star_jar', 'wall_ring'),
        )
        self.assertEqual(screen['state'], 'INVENTORY')
        self.assertEqual(set(screen['items']), {'pet_potion', 'builder_star_jar', 'wall_ring'})
        self.assertEqual((screen['items']['pet_potion']['count'], screen['items']['pet_potion']['capacity']), (5, 5))
        self.assertEqual((screen['items']['builder_star_jar']['count'], screen['items']['builder_star_jar']['capacity']), (2, 5))
        self.assertEqual((screen['items']['wall_ring']['count'], screen['items']['wall_ring']['capacity']), (4, 25))

    def test_sell_detail_and_confirm(self):
        detail = detect_sell_magic_item(_load(SELL_SHOTS / '20261213_210006.png'))
        self.assertEqual(detail['state'], 'DETAIL')
        self.assertEqual(detail['item'], 'wall_ring')
        self.assertIsNotNone(detail['target'])

        confirm = detect_sell_magic_item(_load(SELL_SHOTS / '20261213_210010.png'))
        self.assertEqual(confirm['state'], 'CONFIRM')
        self.assertEqual(confirm['item'], 'wall_ring')
        self.assertIsNotNone(confirm['target'])

    def test_buy_shop_pages_and_confirm(self):
        page1 = detect_buy_magic_item(_load(BUY_SHOTS / '20261213_210748.png'))
        self.assertEqual(page1['state'], 'SHOP')
        self.assertEqual(
            set(page1['items']),
            {'clock_tower_potion', 'builder_star_jar', 'power_potion', 'hero_potion'},
        )
        self.assertEqual(page1['items']['clock_tower_potion']['count'], 1)
        self.assertFalse(page1['items']['clock_tower_potion']['gray'])
        self.assertEqual(page1['items']['builder_star_jar']['count'], 3)
        self.assertFalse(page1['items']['builder_star_jar']['gray'])
        self.assertTrue(page1['items']['power_potion']['gray'])
        self.assertTrue(page1['items']['hero_potion']['gray'])

        page2 = detect_buy_magic_item(_load(BUY_SHOTS / '20261213_210807.png'))
        self.assertEqual(page2['state'], 'SHOP')
        self.assertEqual(
            set(page2['items']),
            {'resource_potion', 'research_potion', 'pet_potion', 'wall_ring'},
        )
        self.assertEqual(page2['items']['resource_potion']['count'], 3)
        self.assertFalse(page2['items']['resource_potion']['gray'])
        self.assertTrue(page2['items']['research_potion']['gray'])
        self.assertTrue(page2['items']['pet_potion']['gray'])
        self.assertEqual(page2['items']['wall_ring']['count'], 3)
        self.assertFalse(page2['items']['wall_ring']['gray'])

        confirm = detect_buy_magic_item(_load(BUY_SHOTS / '20261213_210755.png'))
        self.assertEqual(confirm['state'], 'CONFIRM')
        self.assertEqual(confirm['item'], 'clock_tower_potion')
        self.assertEqual(confirm['price'], 100)
        self.assertIsNotNone(confirm['target'])


class StoreAndQueueTest(unittest.TestCase):
    def _setup_store(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        store = Store(Path(tmpdir.name) / 'app.db')
        store.devices({
            'src': {'model': 'SRC', 'state': 'device'},
            'dst': {'model': 'DST', 'state': 'device'},
        })
        store._save_scan('src', 'scan-1', {'state': 'DONE', 'accounts': [{'name': 'acc1'}]})
        return store

    def test_separate_sell_buy_items_patch_and_migrate(self):
        store = self._setup_store()
        data = store.accounts('src')
        self.assertEqual(len(data['magic_items']['sell']), 8)
        self.assertEqual(len(data['magic_items']['buy']), 8)
        acc = data['accounts'][0]
        self.assertEqual(acc['sell_items'], list(DEFAULT_SELL_ITEMS))
        self.assertEqual(acc['buy_items'], list(DEFAULT_BUY_ITEMS))

        body = Patch(
            config_version=data['config_version'],
            account_ids=[acc['id']],
            changes=Changes(
                selected=True,
                sell=True,
                buy=True,
                sell_items=['builder_star_jar', 'power_potion'],
                buy_items=['pet_potion', 'research_potion'],
            ),
        )
        store.patch('src', body)
        updated = store.accounts('src')['accounts'][0]
        self.assertEqual(updated['sell_items'], ['power_potion', 'builder_star_jar'])
        self.assertEqual(updated['buy_items'], ['research_potion', 'pet_potion'])

        store.migrate('src', 'dst')
        migrated = store.accounts('dst')['accounts'][0]
        self.assertEqual(migrated['sell_items'], ['power_potion', 'builder_star_jar'])
        self.assertEqual(migrated['buy_items'], ['research_potion', 'pet_potion'])

    def test_schema_rejects_unknown_item_and_queue_rejects_empty_selection(self):
        with self.assertRaises(ValueError):
            Changes(sell_items=['no_such_item'])
        with self.assertRaises(ValueError):
            Changes(buy_items=['no_such_item'])

        base = {
            'id': 1, 'name': 'acc1', 'selected': True, 'sell': True, 'buy': False, 'capital': False,
            'sell_items': [], 'buy_items': list(DEFAULT_BUY_ITEMS),
            'home': {'enabled': False, 'gold': None, 'elixir': None, 'dark_elixir': None},
        }
        with self.assertRaisesRegex(ValueError, '出售'):
            build_queue([base])
        with self.assertRaisesRegex(ValueError, '购买'):
            build_queue([dict(base, sell=False, buy=True, buy_items=[])])


class WorkflowSubsetTest(unittest.TestCase):
    def test_empty_item_lists_short_circuit(self):
        self.assertEqual(sell_workflow.sell_magic_item(None, items=[]), {'state': 'DONE', 'submitted': {}})
        self.assertEqual(
            buy_workflow.buy_verified(None, items=[]),
            {'state': 'DONE', 'submitted': {}, 'expected': 0, 'spent': 0, 'raid_medals': None},
        )

    def test_buy_verified_subset_and_expected_cost(self):
        class FakeDevice:
            def __init__(self, frames):
                self.frames = list(frames)
                self.taps = []
                self.swipes = []

            def screenshot(self):
                return self.frames.pop(0)

            def tap(self, *args, **kwargs):
                self.taps.append(args)

            def swipe(self, *args, **kwargs):
                self.swipes.append(args)

        blank = np.zeros((900, 1600, 3), dtype=np.uint8)
        device = FakeDevice([blank] * 8)
        screens = [
            {'state': 'SHOP', 'items': {'builder_star_jar': {'target': (612, 691), 'gray': False, 'count_visible': True}}, 'close': (1384, 96)},
            {'state': 'CONFIRM', 'item': 'builder_star_jar', 'price': 150, 'target': (797, 569), 'close': (1126, 274)},
            {'state': 'SHOP', 'items': {'builder_star_jar': {'target': (612, 691), 'gray': True, 'count_visible': True}}, 'close': (1384, 96)},
            {'state': 'HOME', 'target': None},
        ]
        balances = iter([1000, 550])
        with (
            patch.object(buy_workflow, 'detect_buy_magic_item', side_effect=screens),
            patch.object(buy_workflow, 'remaining', return_value=3),
            patch.object(buy_workflow, 'medal_balance', side_effect=lambda _: next(balances)),
            patch.object(buy_workflow, 'sleep_jitter'),
            patch.object(sell_workflow, 'sleep_jitter'),
        ):
            result = buy_workflow.buy_verified(device, items=['builder_star_jar'])
        self.assertEqual(result['state'], 'DONE')
        self.assertEqual(result['submitted'], {'builder_star_jar': 3})
        self.assertEqual(result['expected'], 450)
        self.assertEqual(result['spent'], 450)
        self.assertEqual(result['raid_medals'], 550)

    def test_sell_subset_skips_gray_item(self):
        class FakeDevice:
            def __init__(self, frames):
                self.frames = list(frames)
                self.taps = []

            def screenshot(self):
                return self.frames.pop(0)

            def tap(self, *args, **kwargs):
                self.taps.append(args)

        blank = np.zeros((900, 1600, 3), dtype=np.uint8)
        device = FakeDevice([blank] * 4)
        screens = [
            {'state': 'INVENTORY', 'items': {'builder_star_jar': {'target': (403, 542), 'gray': True, 'count_visible': True}}, 'close': (1513, 111)},
            {'state': 'HOME', 'target': (1330, 830)},
        ]
        with (
            patch.object(sell_workflow, 'detect_sell_magic_item', side_effect=screens),
            patch.object(sell_workflow, 'sleep_jitter'),
        ):
            result = sell_workflow.sell_magic_item(device, items=['builder_star_jar'])
        self.assertEqual(result, {'state': 'DONE', 'submitted': {'builder_star_jar': 0}})


if __name__ == '__main__':
    unittest.main()
