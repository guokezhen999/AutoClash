import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from autoclash.vision.home import detect_home, read_home_gems, read_home_resources
from autoclash.web import statistics


def home_frame(icon):
    # Only the two HUD icons are retained from each 1600×900 screenshot.
    strip = cv2.imread(str(Path(__file__).parent / 'fixtures' / 'home' / f'{icon}.jpg'))
    frame = np.zeros((900, 1600, 3), dtype=np.uint8)
    frame[638:681, 1431:1562] = strip
    return frame


def _draw_gem_bar(frame, *, row_offset=0):
    y_top = 215 - row_offset
    y_bot = 257 - row_offset
    # Background interior so borders stand out as dark (<40).
    frame[y_top - 2:y_bot + 3, 1320:1585] = (90, 90, 90)
    frame[y_top, 1374:1532] = (10, 10, 10)
    frame[y_bot, 1374:1532] = (10, 10, 10)
    # Green '+' button and green gem icon in BGR (HSV H≈60, S=255, V=200).
    frame[217 - row_offset:253 - row_offset, 1326:1369] = (0, 200, 0)
    frame[217 - row_offset:255 - row_offset, 1538:1577] = (0, 200, 0)
    # Three white digit-like strokes so connected-component digit count is 3.
    for x in (1474, 1492, 1510):
        frame[224 - row_offset:242 - row_offset, x:x + 10] = (255, 255, 255)
    return frame


class HomeDetectionTest(unittest.TestCase):
    def test_both_right_icons_are_supported(self):
        for icon in ('barbarian_potion', 'goblin'):
            with self.subTest(icon=icon):
                state, scores = detect_home(home_frame(icon))
                self.assertEqual(state, 'HOME')
                self.assertGreaterEqual(scores[icon], 0.65)

    def test_goblin_without_builder_is_not_enough(self):
        frame = home_frame('goblin')
        frame[:, :1496] = 0
        self.assertEqual(detect_home(frame)[0], 'UNKNOWN')

    def test_builder_with_plain_green_patch_is_not_enough(self):
        frame = home_frame('goblin')
        frame[638:681, 1496:1562] = (90, 245, 225)
        self.assertEqual(detect_home(frame)[0], 'UNKNOWN')

    def test_read_home_gems_supports_standard_and_low_th_rows(self):
        for offset in (0, 62):
            with self.subTest(row_offset=offset):
                frame = _draw_gem_bar(home_frame('barbarian_potion'), row_offset=offset)
                with patch('autoclash.vision.home.read_int', return_value=745):
                    self.assertEqual(read_home_gems(frame), 745)

    def test_read_home_gems_ignores_missing_icons(self):
        frame = home_frame('barbarian_potion')
        with patch('autoclash.vision.home.read_int', return_value=745):
            self.assertIsNone(read_home_gems(frame))

    def test_read_home_resources_includes_gems(self):
        frame = _draw_gem_bar(home_frame('barbarian_potion'))
        # Make gold bar borders visible so read_home_resources returns a dict.
        frame[26:72, 1250:1536] = (90, 90, 90)
        frame[28, 1252:1534] = (10, 10, 10)
        frame[70, 1252:1534] = (10, 10, 10)
        with patch('autoclash.vision.home.read_int', return_value=745):
            res = read_home_resources(frame)
        self.assertIsNotNone(res)
        self.assertEqual(res['gems'], {'amount': 745})


class StatisticsGemsTest(unittest.TestCase):
    def _make_db(self):
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        db.executescript('''
            CREATE TABLE devices (serial TEXT PRIMARY KEY, scan_id TEXT);
            CREATE TABLE accounts (id INTEGER PRIMARY KEY, serial TEXT, display_name TEXT, village TEXT, scan_id TEXT);
            CREATE TABLE runs (run_id TEXT PRIMARY KEY, kind TEXT, started_at TEXT, ended_at TEXT, capture_dir TEXT);
            CREATE TABLE run_accounts (run_id TEXT, ordinal INTEGER, target_name TEXT,
                                       home_attacks INTEGER DEFAULT 0, capital_attacks INTEGER DEFAULT 0);
            CREATE TABLE run_events (run_id TEXT, seq INTEGER, timestamp TEXT, ordinal INTEGER,
                                     task TEXT, state TEXT, details TEXT);
        ''')
        statistics.initialize(db)
        return db

    def test_records_gems_from_resources_and_direct_field_and_keeps_latest(self):
        db = self._make_db()
        db.execute("INSERT INTO runs VALUES ('r1', 'run', '2026-12-31T08:00:00+00:00', NULL, NULL)")
        db.execute("INSERT INTO run_accounts VALUES ('r1', 1, 'AccA', 0, 0)")
        db.execute("INSERT INTO runs VALUES ('r2', 'cwl_medals', '2026-12-31T09:00:00+00:00', NULL, NULL)")
        db.execute("INSERT INTO run_accounts VALUES ('r2', 1, 'AccB', 0, 0)")

        statistics.record(db, 'r1', 1, '2026-12-31T08:10:00+00:00', False,
                          {'resources': {'gold': {'amount': 100, 'ratio': 10.0}, 'gems': {'amount': 745}}})
        # Older timestamp should not overwrite newer value.
        statistics.record(db, 'r1', 1, '2026-12-31T08:05:00+00:00', False, {'gems': 500})
        # CWL medals run should record both gems and cwl_medals.
        statistics.record(db, 'r2', 1, '2026-12-31T09:01:00+00:00', False, {'gems': 1234})
        statistics.record(db, 'r2', 1, '2026-12-31T09:02:00+00:00', False, {'cwl_medals': 600})

        data = statistics.summary(db, '2026-12-31T10:00:00+00:00')
        by_name = {row['name']: row for row in data['accounts']}
        self.assertEqual(by_name['AccA']['gems'], 745)
        self.assertEqual(by_name['AccA']['gems_updated_at'], '2026-12-31T08:10:00+00:00')
        self.assertEqual(by_name['AccB']['gems'], 1234)
        self.assertEqual(by_name['AccB']['cwl_medals'], 600)
