"""Search schema upgrade, shared profile lifetime, and trend query regressions."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from autoclash.search.normalize import normalize_player_payload
from autoclash.search.schema import SCHEMA_VERSION
from autoclash.search.store import SearchStore


def legacy_database(path):
    # Fixed v0 fields, independent of the current schema definitions.
    stats = ', '.join(f'{field} INTEGER NOT NULL DEFAULT 0' for field in (
        'exp_level town_hall town_hall_weapon builder_hall war_stars trophies best_trophies '
        'legend_trophies builder_base_trophies best_builder_base_trophies donations received '
        'attack_wins defense_wins capital_gold home_heroes_sum builder_heroes_sum'
    ).split())
    shared = f"tag TEXT, name TEXT, clan_name TEXT, clan_tag TEXT, payload_json TEXT DEFAULT '{{}}', {stats}"
    profile = f"{shared}, clan_badge_url TEXT, role TEXT, league_name TEXT DEFAULT '', league_icon_url TEXT, updated_at TEXT"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(f"""
            CREATE TABLE players(id INTEGER PRIMARY KEY AUTOINCREMENT, {profile}, group_type TEXT,
                                 email TEXT, bind_date TEXT, note TEXT, created_at TEXT);
            CREATE TABLE clan_members({profile}, PRIMARY KEY(clan_tag, tag));
            CREATE TABLE player_snapshots({shared}, group_type TEXT, snapshot_date TEXT, recorded_at TEXT,
                                          PRIMARY KEY(tag, group_type, snapshot_date));
            CREATE TABLE clans(id INTEGER PRIMARY KEY, tag TEXT UNIQUE, name TEXT);
            CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO meta VALUES ('auto_daily_sync','0');
            INSERT INTO clans VALUES (1, '#CCC', 'clan');
            INSERT INTO players(id,tag,name,group_type,email,note,created_at,updated_at,trophies) VALUES
              (7,'#AAA','old','my_player','private@example.org','mine','2026-01-01','2026-01-01',101),
              (9,'#AAA','middle','focus_player',NULL,'other','2026-01-02','2026-01-02',202),
              (11,'#BBB','other','my_player',NULL,NULL,'2026-01-02',NULL,0);
            INSERT INTO clan_members(clan_tag,tag,name,updated_at,trophies)
              VALUES ('#CCC','#AAA','latest','2026-01-03',303);
            INSERT INTO player_snapshots(tag,group_type,snapshot_date,name,trophies,recorded_at,payload_json) VALUES
              ('#AAA','my_player','2026-01-01','old',101,'t1','{{"heroes":{{"King":{{"level":5}}}}}}'),
              ('#AAA','focus_player','2026-01-01','middle',202,'t2','{{"heroes":{{"King":{{"level":9}}}}}}'),
              ('#OLD','robot','2025-01-01','historic',42,'t3','{{}}');
        """)


def profile(tag='#AAA', trophies=10, level=5):
    return normalize_player_payload({
        'tag': tag, 'name': tag[1:], 'trophies': trophies,
        'heroes': [{'name': 'King', 'level': level}],
    })


class SearchMigrationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'search.sqlite3'
        legacy_database(self.path)

    def test_migrate_once_keep_link_ids_private_fields_and_distinct_group_history(self):
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(store.get_meta('auto_daily_sync'), '0')
            self.assertEqual(store.counts()['snapshots'], 3)
            self.assertEqual(store.list_snapshot_dates('robot'), ['2025-01-01'])
            for group, row_id, note, points in (
                ('my_player', 7, 'mine', [101, 5]), ('focus_player', 9, 'other', [202, 9]),
            ):
                player = store.get_player(group, '#AAA')
                self.assertEqual((player['id'], player['note'], player['name']), (row_id, note, 'latest'))
                self.assertEqual(player['trophies'], 303)
                charts = store.player_trends(group, ['#AAA'], ['trophies', 'heroes.King'])['charts']
                self.assertEqual([c['series'][0]['values'][0] for c in charts], points)
            self.assertIsNone(store.get_player('focus_player', '#AAA')['email'])
            self.assertNotIn('email', store.list_clan_members('#CCC')[0])
            self.assertGreater(store.add_player('my_player', '#NEW')['id'], 11)
        with closing(SearchStore(self.path)) as reopened:
            self.assertEqual(reopened.counts()['snapshots'], 3)
        backup, = self.path.parent.glob('*.bak')
        self.assertEqual(backup.stat().st_mode & 0o077, 0)
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM players').fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT email FROM players WHERE id=7').fetchone()[0], 'private@example.org')

    def test_history_backfills_profiles_and_former_players_on_upgrade(self):
        with closing(SearchStore(self.path)) as store:
            self.assertEqual({p['tag'] for p in store.player_history()}, {'#AAA', '#OLD'})
            store.upsert_player_data('my_player', profile('#NEW', 123))
            store.upsert_player_data('my_player', profile('#NEW', 456), snapshot_date='2025-01-01')
            store.delete_player('my_player', '#NEW')
            store.db.executescript("DELETE FROM players WHERE tag='#NEW'; DROP TABLE player_history; PRAGMA user_version = 2;")
        with closing(SearchStore(self.path)) as store:
            history = {p['tag']: p for p in store.player_history()}
            self.assertEqual(set(history), {'#AAA', '#OLD', '#NEW'})
            self.assertEqual(history['#NEW']['trophies'], 456)
            self.assertEqual(history['#NEW']['payload']['heroes']['King']['level'], 5)
            self.assertNotIn('email', history['#AAA'])
            store.record_player_lookup(profile('#NEW', 789))
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.counts()['history'], 3)
            self.assertEqual(next(p['trophies'] for p in store.player_history() if p['tag'] == '#NEW'), 789)

    def test_v5_upgrade_backfills_first_seen_timestamps_and_preserves_created_at(self):
        with closing(SearchStore(self.path)) as store:
            store.db.executescript("""
                DROP TABLE player_history;
                CREATE TABLE player_history (
                    tag TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    clan_name TEXT,
                    clan_tag TEXT,
                    town_hall INTEGER,
                    trophies INTEGER,
                    updated_at TEXT
                );
                INSERT INTO player_history(tag, name, updated_at) VALUES
                    ('#AAA', 'latest', '2026-01-03'),
                    ('#OLD', 'historic', '2026-01-05'),
                    ('#LEGACY', 'browser', NULL);
                INSERT INTO clan_snapshots(tag, snapshot_date, name, recorded_at)
                VALUES ('#CCC', '2025-12-01', 'clan', '2025-12-01T00:00:00+00:00');
                UPDATE clans SET created_at='2026-01-10T00:00:00+00:00', updated_at='2026-01-10T00:00:00+00:00'
                WHERE tag='#CCC';
                PRAGMA user_version = 5;
            """)
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            history = {p['tag']: p for p in store.player_history()}
            self.assertEqual(history['#AAA']['created_at'], '2026-01-01')
            self.assertEqual(history['#AAA']['updated_at'], '2026-01-03')
            self.assertEqual(history['#OLD']['created_at'], '2026-01-05')
            self.assertIsNone(history['#LEGACY']['created_at'])
            self.assertIsNone(history['#LEGACY']['updated_at'])

            clan = store.get_clan('#CCC', history=True)
            self.assertEqual(clan['created_at'], '2025-12-01T00:00:00+00:00')
            self.assertEqual(clan['updated_at'], '2026-01-10T00:00:00+00:00')

            with patch('autoclash.search.store._now_iso', side_effect=[
                '2026-02-01T10:00:00+00:00',
                '2026-02-02T10:00:00+00:00',
            ]):
                store.record_player_lookup(profile('#LEGACY', 100))
                store.record_player_lookup(profile('#LEGACY', 200))
            updated = {p['tag']: p for p in store.player_history()}['#LEGACY']
            self.assertEqual(updated['created_at'], '2026-02-01T10:00:00+00:00')
            self.assertEqual(updated['updated_at'], '2026-02-02T10:00:00+00:00')

    def test_v1_upgrade_preserves_data_and_bounds_log_history_across_restarts(self):
        with closing(SearchStore(self.path)) as store:
            store.db.executescript('DROP TABLE sync_logs; DROP TABLE player_history; PRAGMA user_version = 1;')
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.counts()['history'], 2)
            self.assertEqual(store.counts()['snapshots'], 3)

    def test_v6_upgrade_creates_cwl_wars_table(self):
        with closing(SearchStore(self.path)) as store:
            store.db.executescript('DROP TABLE cwl_wars; PRAGMA user_version = 6;')
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(store.list_cwl_wars('#CCC'), [])
            self.assertEqual(store.counts()['cwl_wars'], 0)
            self.assertEqual(store.sync_logs()['total'], 0)
            for i in range(101):
                store.record_sync({'result': 'success', 'label': str(i), 'errors': []})
            errors = [{'tag': '#AAA', 'error': 'offline'}] * 51
            store.record_sync({'result': 'failed', 'errors': errors})
        with closing(SearchStore(self.path)) as store:
            logs = store.sync_logs()
            self.assertEqual(logs['total'], 100)
            self.assertEqual(store.sync_logs(page=logs['pages'])['logs'][-1]['label'], '2')
            latest = logs['logs'][0]
            self.assertEqual((latest['error_count'], len(latest['errors'])), (51, 50))
            self.assertEqual(store.get_meta('auto_daily_sync'), '0')

    def test_v7_upgrade_backfills_player_clan_history(self):
        v7_path = self.path.with_name('v7.sqlite3')
        with closing(SearchStore(v7_path)) as store:
            store.db.executescript("""
                DROP TABLE player_clan_history;
                INSERT INTO clans(tag, name, level, badge_url, payload_json, created_at, updated_at)
                VALUES (
                    '#C11', 'Alpha', 18, 'https://api-assets.clashofclans.com/badges/a.png',
                    '{"member_summary":[{"tag":"#MEM","name":"Mem","role":"admin"}]}',
                    '2026-01-01T00:00:00+00:00', '2026-01-05T00:00:00+00:00'
                );
                INSERT INTO player_snapshots(tag, group_type, snapshot_date, name, clan_tag, clan_name, recorded_at) VALUES
                    ('#P11', 'my_player', '2026-01-01', 'P11', '#C11', 'Alpha', '2026-01-01T10:00:00+00:00'),
                    ('#P11', 'my_player', '2026-01-02', 'P11', '#C11', 'Alpha', '2026-01-02T10:00:00+00:00'),
                    ('#P11', 'my_player', '2026-01-03', 'P11', '#C22', 'Beta', '2026-01-03T10:00:00+00:00'),
                    ('#P11', 'my_player', '2026-01-04', 'P11', NULL, NULL, '2026-01-04T10:00:00+00:00');
                INSERT INTO players(tag, name, clan_tag, clan_name, clan_badge_url, role, updated_at) VALUES
                    ('#P11', 'P11', '#C11', 'Alpha', 'https://api-assets.clashofclans.com/badges/a.png', 'coLeader', '2026-01-06T10:00:00+00:00');
                PRAGMA user_version = 7;
            """)
        with closing(SearchStore(v7_path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            history = store.player_clan_history('#P11')
            self.assertEqual(len(history), 3)
            self.assertEqual(
                [(h['clan_tag'], h['is_current'], h['first_seen_at'], h['last_seen_at'], h['left_at']) for h in history],
                [
                    ('#C11', True, '2026-01-06T10:00:00+00:00', '2026-01-06T10:00:00+00:00', None),
                    ('#C22', False, '2026-01-03T10:00:00+00:00', '2026-01-03T10:00:00+00:00', '2026-01-04T10:00:00+00:00'),
                    ('#C11', False, '2026-01-01T10:00:00+00:00', '2026-01-02T10:00:00+00:00', '2026-01-03T10:00:00+00:00'),
                ],
            )
            self.assertTrue(history[0]['clan_in_db'])
            self.assertEqual(history[0]['clan_level'], 18)
            self.assertEqual(history[0]['role'], 'coLeader')
            self.assertFalse(history[1]['clan_in_db'])
            self.assertEqual(history[2]['clan_badge_url'], 'https://api-assets.clashofclans.com/badges/a.png')

            mem_history = store.player_clan_history('#MEM')
            self.assertEqual(len(mem_history), 1)
            self.assertEqual((mem_history[0]['clan_tag'], mem_history[0]['role'], mem_history[0]['is_current']),
                             ('#C11', 'admin', True))

    def test_failed_ddl_and_data_copy_are_rolled_back(self):
        with patch('autoclash.search.schema._create_cleanup_triggers', side_effect=RuntimeError('interrupted')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                SearchStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM players WHERE group_type="my_player"').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM player_snapshots').fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='player_group_members'").fetchall(), [])
        with closing(SearchStore(self.path)) as store:
            self.assertEqual(store.counts()['snapshots'], 3)

    def test_backup_failure_and_newer_version_do_not_modify_legacy_tables(self):
        with patch('autoclash.search.schema._backup', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                SearchStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM players').fetchone()[0], 3)
            db.execute('PRAGMA user_version = 999')
        with self.assertRaisesRegex(RuntimeError, '999'):
            SearchStore(self.path)
        self.assertEqual(list(self.path.parent.glob('*.bak')), [])


class SharedProfilesTest(unittest.TestCase):
    def setUp(self):
        self.store = SearchStore(':memory:')
        self.addCleanup(self.store.close)
        self.db = self.store.db

    def count(self, table):
        return self.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]

    def test_shared_profile_and_payload_cleanup_across_group_and_clan_deletion(self):
        one, two = (self.store.create_group(name)['key'] for name in ('one', 'two'))
        for group in (one, two):
            self.store.add_player(group, '#AAA', note=group)
            self.store.upsert_player_data(group, profile(), snapshot_date='2026-01-01')
        self.store.add_clan('#CCC')
        self.store.replace_clan_members('#CCC', [profile()])
        self.assertEqual((self.count('players'), self.count('player_payloads')), (1, 1))
        self.store.upsert_player_data(one, profile(trophies=20, level=6), snapshot_date='2026-01-01')
        self.assertEqual(self.store.get_player(two, '#AAA')['trophies'], 20)
        self.assertEqual(self.store.list_clan_members('#CCC')[0]['trophies'], 20)
        self.assertEqual(self.count('player_payloads'), 2)
        self.store.delete_group(one)
        self.assertEqual(self.store.get_player(two, '#AAA')['note'], two)
        self.assertEqual(self.count('player_snapshots'), 1)
        self.store.delete_player(two, '#AAA')
        self.assertEqual(self.count('players'), 1)
        self.store.delete_clan('#CCC')
        self.assertEqual((self.count('players'), self.count('player_payloads')), (1, 2))
        history = self.store.player_trends(two, ['#AAA'], ['heroes.King'])
        self.assertEqual(history['charts'][0]['series'][0]['values'], [5])
        self.store.delete_group(two)
        self.assertEqual(self.count('player_payloads'), 1)
        player, = self.store.player_history()
        self.assertEqual(player['payload']['heroes']['King']['level'], 6)
        self.assertEqual(player['in_groups'], [])
        self.assertEqual((player['tag'], player['trophies']), ('#AAA', 20))
        self.assertNotIn('note', player)
        self.assertFalse(self.store.has_sync_targets())
        self.assertFalse(self.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_stale_membership_ids_do_not_create_snapshots_or_replace_profiles(self):
        group = 'my_player'
        old_id = self.store.add_player(group, '#AAA')['id']
        self.store.delete_player(group, '#AAA')
        self.store.add_player(group, '#AAA')
        self.store.upsert_player_data('focus_player', profile(trophies=30), record_snapshot=False)
        self.assertEqual(self.store.refresh_player_groups(profile(), [(group, old_id)], '2026-01-01'), 0)
        self.assertEqual(self.count('player_snapshots'), 0)
        self.assertEqual(self.store.get_player(group, '#AAA')['trophies'], 30)

    def test_scalar_trends_skip_json_preserve_gaps_and_only_select_known_columns(self):
        group = 'my_player'
        self.store.upsert_player_data(group, profile(), snapshot_date='2026-01-01')
        self.store.upsert_player_data(group, profile('#BBB', 22), snapshot_date='2026-01-02')
        self.store.upsert_player_data(group, profile(trophies=33), snapshot_date='2026-01-03')
        self.assertEqual(self.count('player_payloads'), 1)
        sql = []
        self.db.set_trace_callback(sql.append)
        with patch('autoclash.search.store.json.loads', side_effect=AssertionError('unexpected JSON parse')):
            result = self.store.player_trends(
                group, ['#BBB', '#AAA'], ['trophies', 'invalid; DROP TABLE players'], end_date='2026-01-02',
            )
        self.assertNotIn('payload', ' '.join(sql).lower())
        self.assertEqual(result['dates'], ['2026-01-01', '2026-01-02'])
        self.assertEqual([s['values'] for s in result['charts'][0]['series']], [[None, 22], [10, None]])
        self.assertEqual(result['charts'][1]['series'][0]['values'], [None, None])
        self.assertEqual(self.count('players'), 2)
        with patch('autoclash.search.store.json.loads', wraps=json.loads) as decode:
            mixed = self.store.player_trends(group, ['#AAA'], ['heroes.King', 'trophies'], start_date='2026-01-01')
        decode.assert_called_once()
        self.assertEqual([c['series'][0]['values'] for c in mixed['charts']], [[5, 5], [10, 33]])

    def test_player_clan_history_tracks_joins_switches_leaves_rejoins_and_clan_rosters(self):
        from autoclash.search.normalize import normalize_clan_payload

        def player_in(tag, clan_tag=None, clan_name=None, role=None):
            raw = {'tag': tag, 'name': tag[1:], 'trophies': 100}
            if clan_tag:
                raw['clan'] = {'tag': clan_tag, 'name': clan_name or clan_tag}
            if role:
                raw['role'] = role
            return normalize_player_payload(raw)

        times = [
            '2026-01-01T10:00:00+00:00',
            '2026-01-02T10:00:00+00:00',
            '2026-01-03T10:00:00+00:00',
            '2026-01-04T10:00:00+00:00',
            '2026-01-05T10:00:00+00:00',
            '2026-01-06T10:00:00+00:00',
            '2026-01-07T10:00:00+00:00',
        ]
        with patch('autoclash.search.store._now_iso', side_effect=times):
            self.store.record_player_lookup(player_in('#AAA', '#C11', 'Alpha', 'member'))
            self.store.record_player_lookup(player_in('#AAA', '#C11', 'Alpha', 'admin'))
            self.store.record_player_lookup(player_in('#AAA', '#C22', 'Beta', 'member'))
            self.store.record_player_lookup(player_in('#AAA', None))
            self.store.record_player_lookup(player_in('#AAA', '#C11', 'Alpha New', 'coLeader'))

            # Clan lookup records roster member and later marks them departed when missing from full roster.
            self.store.upsert_clan_data(normalize_clan_payload({
                'tag': '#C99', 'name': 'Nine', 'clanLevel': 12, 'members': 1,
                'memberList': [{'tag': '#BBB', 'name': 'Bob', 'role': 'leader'}],
            }), lookup_only=True)
            self.store.upsert_clan_data(normalize_clan_payload({
                'tag': '#C99', 'name': 'Nine', 'clanLevel': 12, 'members': 0,
                'memberList': [],
            }), lookup_only=True)

        history = self.store.player_clan_history('#AAA')
        self.assertEqual(len(history), 3)
        self.assertEqual(
            [(h['clan_tag'], h['clan_name'], h['role'], h['is_current'], h['first_seen_at'], h['last_seen_at'], h['left_at']) for h in history],
            [
                ('#C11', 'Alpha New', 'coLeader', True, times[4], times[4], None),
                ('#C22', 'Beta', 'member', False, times[2], times[2], times[3]),
                ('#C11', 'Alpha', 'admin', False, times[0], times[1], times[2]),
            ],
        )

        bob_history = self.store.player_clan_history('#BBB')
        self.assertEqual(len(bob_history), 1)
        self.assertEqual(
            (bob_history[0]['clan_tag'], bob_history[0]['role'], bob_history[0]['is_current'], bob_history[0]['left_at']),
            ('#C99', 'leader', False, times[6]),
        )
        self.assertTrue(bob_history[0]['clan_in_db'])
        self.assertEqual(bob_history[0]['clan_level'], 12)
