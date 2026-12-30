import asyncio
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from autoclash.search.catalog import (
    APK_ICON_FOLDERS,
    APK_ICONS_DIR,
    catalog_payload,
    extract_metric_value,
    normalize_clan_payload,
    normalize_player_payload,
    normalize_tag,
    normalize_war_log_item,
    normalize_war_payload,
)
from autoclash.search.client import ClashApiClient, ClashAuthError, _extract_ip_from_jwt
from autoclash.search.service import SearchService, parse_bulk_tags
from autoclash.search.store import SearchStore


SAMPLE_PLAYER_RAW = {
    'tag': '#QRYU2892P',
    'name': '闭关锁国',
    'townHallLevel': 19,
    'expLevel': 250,
    'trophies': 502,
    'bestTrophies': 6032,
    'warStars': 1800,
    'attackWins': 42,
    'defenseWins': 5,
    'builderHallLevel': 10,
    'builderBaseTrophies': 5000,
    'bestBuilderBaseTrophies': 5200,
    'role': 'coLeader',
    'donations': 1234,
    'donationsReceived': 567,
    'clanCapitalContributions': 987654,
    'clan': {
        'tag': '#Q2JV2JRL',
        'name': '我们都很弱小 ! 必须团结一致',
        'badgeUrls': {'medium': 'https://api-assets.clashofclans.com/badges/200/test.png'},
    },
    'leagueTier': {
        'id': 105000028,
        'name': 'Dragon League 28',
        'iconUrls': {'small': 'https://api-assets.clashofclans.com/leaguetiers/125/tier.png'},
    },
    'heroes': [
        {'name': 'Barbarian King', 'level': 110, 'maxLevel': 115, 'village': 'home', 'equipment': [{'name': 'Spiky Ball'}]},
        {'name': 'Dragon Duke', 'level': 23, 'maxLevel': 30, 'village': 'home', 'equipment': [{'name': 'Fire Heart'}]},
        {'name': 'Battle Machine', 'level': 35, 'maxLevel': 35, 'village': 'builderBase'},
    ],
    'troops': [
        {'name': 'Barbarian', 'level': 13, 'maxLevel': 14, 'village': 'home'},
        {'name': 'Super Bowler', 'level': 6, 'maxLevel': 6, 'village': 'home', 'superTroopIsActive': True},
        {'name': 'Sneezy', 'level': 10, 'maxLevel': 10, 'village': 'home'},
        {'name': 'Raged Barbarian', 'level': 10, 'maxLevel': 20, 'village': 'builderBase'},
    ],
    'spells': [
        {'name': 'Lightning Spell', 'level': 11, 'maxLevel': 12, 'village': 'home'},
        {'name': 'Revive Spell', 'level': 4, 'maxLevel': 4, 'village': 'home'},
    ],
    'heroEquipment': [
        {'name': 'Spiky Ball', 'level': 27, 'maxLevel': 27, 'village': 'home'},
        {'name': 'Fire Heart', 'level': 18, 'maxLevel': 18, 'village': 'home'},
    ],
    'achievements': [
        {'name': 'Gold Grab', 'value': 2000000000, 'target': 100000000, 'stars': 3, 'village': 'home'},
        {'name': 'Most Valuable Clanmate', 'value': 987654, 'target': 500000, 'stars': 3, 'village': 'home'},
    ],
}

SAMPLE_CLAN_RAW = {
    'tag': '#Q2JV2JRL',
    'name': '我们都很弱小 ! 必须团结一致',
    'type': 'inviteOnly',
    'description': '团结一致',
    'location': {'name': 'China'},
    'badgeUrls': {'medium': 'https://api-assets.clashofclans.com/badges/200/test.png'},
    'clanLevel': 22,
    'clanPoints': 45000,
    'clanBuilderBasePoints': 38000,
    'clanCapitalPoints': 4800,
    'requiredTrophies': 2000,
    'requiredBuilderBaseTrophies': 1000,
    'requiredTownhallLevel': 15,
    'requiredLeagueTier': {
        'id': 105000001,
        'name': 'Skeleton League 1',
        'iconUrls': {
            'small': 'https://api-assets.clashofclans.com/leaguetiers/125/test.png',
            'large': 'https://api-assets.clashofclans.com/leaguetiers/326/test.png',
        },
    },
    'warFrequency': 'always',
    'warWinStreak': 5,
    'warWins': 300,
    'warTies': 10,
    'warLosses': 80,
    'isWarLogPublic': True,
    'warLeague': {'name': 'Master League I'},
    'members': 1,
    'clanCapital': {
        'capitalHallLevel': 10,
        'districts': [{'name': 'Capital Peak', 'districtHallLevel': 10}],
    },
    'memberList': [{'tag': '#QRYU2892P', 'name': '闭关锁国', 'role': 'coLeader', 'townHallLevel': 19, 'trophies': 502}],
}

SAMPLE_WAR_RAW = {
    'state': 'inWar',
    'teamSize': 15,
    'attacksPerMember': 2,
    'startTime': '20261226T100000.000Z',
    'endTime': '20261227T100000.000Z',
    'clan': {
        'tag': '#Q2JV2JRL',
        'name': '我们都很弱小 ! 必须团结一致',
        'clanLevel': 22,
        'attacks': 2,
        'stars': 6,
        'destructionPercentage': 40.5,
        'members': [
            {
                'tag': '#QRYU2892P',
                'name': '闭关锁国',
                'townhallLevel': 19,
                'mapPosition': 1,
                'attacks': [
                    {'defenderTag': '#ENEMY1', 'stars': 3, 'destructionPercentage': 100, 'order': 1, 'duration': 110},
                ],
            },
        ],
    },
    'opponent': {
        'tag': '#ENEMYCLAN',
        'name': '对手部落',
        'clanLevel': 20,
        'attacks': 1,
        'stars': 2,
        'destructionPercentage': 20.0,
        'members': [
            {'tag': '#ENEMY1', 'name': '敌方一号', 'townhallLevel': 19, 'mapPosition': 1, 'attacks': []},
        ],
    },
}


class CatalogAndClientTest(unittest.TestCase):
    def test_normalize_tag_and_bulk_parser(self):
        self.assertEqual(normalize_tag(' qryu2892p '), '#QRYU2892P')
        self.assertEqual(normalize_tag('#qryu2892p'), '#QRYU2892P')
        with self.assertRaises(ValueError):
            normalize_tag('bad tag!')

        parsed = parse_bulk_tags('脚本1-#QRYU2892P\n#2J29JJC20\nqryu2892p\ninvalid!!\n')
        self.assertEqual(parsed, ['#QRYU2892P', '#2J29JJC20'])

    def test_normalize_modern_player_clan_war(self):
        p = normalize_player_payload(SAMPLE_PLAYER_RAW)
        self.assertEqual(p['tag'], '#QRYU2892P')
        self.assertEqual(p['town_hall'], 19)
        self.assertEqual(p['home_heroes_sum'], 133)
        self.assertEqual(p['builder_heroes_sum'], 35)
        self.assertEqual(p['payload']['heroes']['Dragon Duke']['level'], 23)
        self.assertEqual(p['payload']['pets']['Sneezy']['level'], 10)
        self.assertEqual(p['payload']['equipments']['Fire Heart']['level'], 18)
        self.assertEqual(p['payload']['equipped']['Dragon Duke'], ['Fire Heart'])
        self.assertIn('Super Bowler', p['payload']['super_troops'])
        self.assertEqual(extract_metric_value(p, 'heroes.Dragon Duke'), 23)
        self.assertEqual(extract_metric_value(p, 'achievements.Gold Grab'), 2000000000)

        c = normalize_clan_payload(SAMPLE_CLAN_RAW)
        self.assertEqual(c['capital_peak_level'], 10)
        self.assertEqual(c['member_tags'], ['#QRYU2892P'])
        self.assertEqual(c['payload']['required_league_tier'], {
            'id': 105000001,
            'name': 'Skeleton League 1',
            'icon': 'https://api-assets.clashofclans.com/leaguetiers/125/test.png',
        })
        c_legacy = normalize_clan_payload({k: v for k, v in SAMPLE_CLAN_RAW.items() if k != 'requiredLeagueTier'})
        self.assertIsNone(c_legacy['payload']['required_league_tier'])
        self.assertEqual(c_legacy['required_trophies'], 2000)

        w = normalize_war_payload(SAMPLE_WAR_RAW)
        self.assertEqual(w['clan']['members'][0]['attacks'][0]['defender_name'], '敌方一号')
        self.assertEqual(w['clan']['members'][0]['attacks'][0]['stars'], 3)

        wl = normalize_war_log_item({
            'result': 'win',
            'endTime': '20261225T155312.000Z',
            'teamSize': 50,
            'attacksPerMember': 2,
            'clan': {'tag': '#Q2JV2JRL', 'name': 'A', 'clanLevel': 22, 'attacks': 90, 'stars': 140, 'destructionPercentage': 95.4, 'expEarned': 300, 'badgeUrls': {}},
            'opponent': {'tag': '#OPP', 'name': 'B', 'clanLevel': 18, 'stars': 120, 'destructionPercentage': 88.0, 'badgeUrls': {}},
        }, '#Q2JV2JRL')
        self.assertEqual(wl['end_date'], '2026-12-25')
        self.assertEqual(wl['stars'], 140)

        cat = catalog_payload()
        self.assertTrue(any(h['key'] == 'Dragon Duke' for h in cat['heroes']))
        self.assertTrue(any(p_item['key'] == 'Sneezy' for p_item in cat['pets']))
        clan_fields = {f['key']: f['label'] for f in cat['clan_info_fields']}
        self.assertEqual(clan_fields['required_league'], '需要联赛')
        self.assertEqual(clan_fields['required_builder_base_trophies'], '需要夜杯')
        self.assertNotIn('required_trophies', clan_fields)

    def test_apk_catalog_covers_all_exported_icons_and_equipment_owners(self):
        cat = catalog_payload()
        icons = cat['icons']
        manifest = json.loads((APK_ICONS_DIR / 'manifest.json').read_text(encoding='utf-8'))
        urls = {url for group in icons.values() for url in group.values() if url.startswith('/search_icons/apk/')}
        self.assertEqual(urls, {f"/search_icons/apk/{item['file']}" for item in manifest['items']})
        owners = {
            item['key']: group['hero']
            for group in cat['equipment_by_hero'] for item in group['items']
        }
        for item in manifest['items']:
            self.assertIn(item['file'].split('/')[0], APK_ICON_FOLDERS)
            if 'allowed_heroes' in item:
                self.assertIn(owners[item['name']], item['allowed_heroes'])
        for category in ('heroes', 'troops', 'pets', 'spells', 'equipments', 'builder_heroes',
                         'builder_troops', 'super_troops'):
            self.assertEqual(set(icons[category]), {entry['key'] for entry in cat[category]})
            for entry in cat[category]:
                self.assertRegex(entry['label'], r'[一-鿿]')
        self.assertNotEqual(icons['troops']['Baby Dragon'], icons['builder_troops']['Baby Dragon'])
        self.assertIn('19', icons['town_hall'])
        self.assertIn('1', icons['builder_hall'])

    def test_localized_display_keeps_api_keys_and_league_categories_separate(self):
        cat = catalog_payload()
        translations = cat['translations']
        self.assertEqual(translations['league_tier']['Unranked'], '未进入联赛')
        self.assertEqual(translations['war_league']['Unranked'], '未排名')
        self.assertEqual(translations['locations']['International'], '全球')
        self.assertEqual(translations['clan_labels']['International'], '国际化')
        self.assertEqual(translations['districts']['Capital Peak'], '都城之巅')
        achievements = {entry['key']: entry['label'] for entry in cat['achievements']}
        self.assertEqual(achievements['Gold Grab'], '抓金手')
        self.assertEqual(achievements['Spoils of War'], '部落战奖励')
        player = normalize_player_payload({
            **SAMPLE_PLAYER_RAW, 'builderBaseLeague': {'name': 'Wood League V'},
            'troops': [{'name': 'P.E.K.K.A', 'level': 7}, {'name': 'L.A.S.S.I', 'level': 3}],
        })
        self.assertEqual(translations['league_tier'][player['league_name']], '飞龙联赛28')
        self.assertEqual(translations['builder_league'][player['payload']['builder_league']], '木头联赛5')
        self.assertEqual(extract_metric_value(player, 'troops.P.E.K.K.A'), 7)
        self.assertEqual(extract_metric_value(player, 'pets.L.A.S.S.I'), 3)

    def test_normalize_legend_statistics_and_ranked_league(self):
        raw = {
            **SAMPLE_PLAYER_RAW,
            'leagueTier': {
                'id': 105000036,
                'name': 'Legend League I',
                'iconUrls': {'small': 'https://api-assets.clashofclans.com/leaguetiers/125/legend1.png'},
            },
            'currentLeagueGroupTag': '#0',
            'currentLeagueSeasonId': 1798434000,
            'previousLeagueGroupTag': '#99P8RLY',
            'previousLeagueSeasonId': 1797829200,
            'legendStatistics': {
                'legendTrophies': 7237,
                'currentSeason': {'rank': 1, 'trophies': 5435},
                'previousSeason': {'id': '2026-11-30', 'rank': 12, 'trophies': 5901},
                'bestSeason': {'id': '2026-02-23', 'rank': 93, 'trophies': 5832},
                'previousBuilderBaseSeason': {'id': '2026-11', 'rank': 420, 'trophies': 5600},
                'bestBuilderBaseSeason': {'id': '2024-11', 'rank': 15809, 'trophies': 5212},
            },
        }
        p = normalize_player_payload(raw)
        self.assertEqual(p['legend_trophies'], 7237)
        self.assertEqual(p['league_name'], 'Legend League I')
        self.assertEqual(p['payload']['legend_statistics'], {
            'legend_trophies': 7237,
            'current_season': {'rank': 1, 'trophies': 5435},
            'previous_season': {'id': '2026-11-30', 'rank': 12, 'trophies': 5901},
            'best_season': {'id': '2026-02-23', 'rank': 93, 'trophies': 5832},
            'previous_builder_base_season': {'id': '2026-11', 'rank': 420, 'trophies': 5600},
            'best_builder_base_season': {'id': '2024-11', 'rank': 15809, 'trophies': 5212},
        })
        self.assertEqual(p['payload']['ranked_league'], {
            'tier_id': 105000036,
            'tier_name': 'Legend League I',
            'current_season_id': 1798434000,
            'previous_group_tag': '#99P8RLY',
            'previous_season_id': 1797829200,
        })
        self.assertEqual(extract_metric_value(p, 'legend_statistics.legend_trophies'), 7237)
        self.assertEqual(extract_metric_value(p, 'legend_statistics.current_season.rank'), 1)
        self.assertEqual(extract_metric_value(p, 'legend_statistics.current_season.trophies'), 5435)
        self.assertEqual(extract_metric_value(p, 'legend_statistics.best_season.rank'), 93)
        self.assertEqual(extract_metric_value(p, 'legend_statistics.best_builder_base_season.trophies'), 5212)
        self.assertIsNone(extract_metric_value(p, 'legend_statistics.best_season.id'))

        # Non-legend player returns None cleanly without polluting trend values with 0.
        plain = normalize_player_payload(SAMPLE_PLAYER_RAW)
        self.assertIsNone(plain['payload']['legend_statistics'])
        self.assertIsNone(extract_metric_value(plain, 'legend_statistics.current_season.rank'))
        self.assertIsNone(extract_metric_value(plain, 'legend_statistics.current_season.trophies'))
        self.assertEqual(plain['payload']['ranked_league'], {'tier_id': 105000028, 'tier_name': 'Dragon League 28'})

        cat = catalog_payload()
        legend_keys = [f['key'] for f in cat['legend_statistics_fields']]
        self.assertIn('current_season.rank', legend_keys)
        self.assertIn('best_season.trophies', legend_keys)

    def test_credentials_persistence_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            cred_path = Path(tmp) / 'creds.json'
            client = ClashApiClient(credentials_path=cred_path, assets_dir=Path(tmp) / 'assets')
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('COC_API_TOKEN', None)
                os.environ.pop('COC_API_EMAIL', None)
                os.environ.pop('COC_API_PASSWORD', None)
                self.assertFalse(client.auth_state()['configured'])

            st = client.save_credentials(mode='token', token='Bearer secret-token-9999')
            self.assertTrue(st['configured'])
            self.assertEqual(st['hint'], '••••9999')
            self.assertEqual(stat.S_IMODE(cred_path.stat().st_mode), 0o600)

            reopened = ClashApiClient(credentials_path=cred_path)
            self.assertTrue(reopened.auth_state()['configured'])
            reopened.clear_credentials()
            self.assertFalse(cred_path.exists())

    def test_asset_proxy_rejects_non_official_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = ClashApiClient(assets_dir=Path(tmp))
            with self.assertRaises(ValueError):
                client._download_asset_sync('https://evil.example.com/badge.png')

    def test_extract_ip_from_jwt(self):
        import base64
        import json
        payload = base64.urlsafe_b64encode(
            json.dumps({'limits': [{'type': 'client', 'cidrs': ['1.2.3.4/32']}]}).encode()
        ).decode().rstrip('=')
        self.assertEqual(_extract_ip_from_jwt(f'hdr.{payload}.sig'), '1.2.3.4')


class StoreAndServiceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.store = SearchStore(Path(self.tmpdir.name) / 'clash_search.sqlite3')
        self.addCleanup(self.store.close)
        self.client = ClashApiClient(
            credentials_path=Path(self.tmpdir.name) / 'creds.json',
            assets_dir=Path(self.tmpdir.name) / 'assets',
        )
        self.client.save_credentials(mode='token', token='dummy-token-1234')
        self.service = SearchService(self.store, self.client)

    async def test_player_crud_snapshots_and_trends(self):
        p1 = normalize_player_payload(SAMPLE_PLAYER_RAW)
        self.store.add_player('my_player', '#QRYU2892P', email='test@example.com', bind_date='2026-01-01', note='主号')
        self.store.upsert_player_data('my_player', p1, record_snapshot=True, snapshot_date='2026-12-25')

        p2 = normalize_player_payload({**SAMPLE_PLAYER_RAW, 'trophies': 620, 'warStars': 1810})
        self.store.upsert_player_data('my_player', p2, record_snapshot=True, snapshot_date='2026-12-26')

        players = self.store.list_players('my_player')
        self.assertEqual(len(players), 1)
        self.assertEqual(players[0]['email'], 'test@example.com')
        self.assertEqual(players[0]['trophies'], 620)

        trends = self.store.player_trends(
            'my_player', ['#QRYU2892P'], ['trophies', 'war_stars', 'heroes.Dragon Duke'],
        )
        self.assertEqual(trends['dates'], ['2026-12-25', '2026-12-26'])
        self.assertEqual(trends['charts'][0]['series'][0]['values'], [502, 620])
        self.assertEqual(trends['charts'][1]['series'][0]['values'], [1800, 1810])
        self.assertEqual(trends['charts'][2]['series'][0]['values'], [23, 23])

        # Legend season nested metrics work across daily snapshots (None when not in Legend).
        p3 = normalize_player_payload({
            **SAMPLE_PLAYER_RAW,
            'legendStatistics': {
                'legendTrophies': 7237,
                'currentSeason': {'rank': 42, 'trophies': 5510},
                'bestSeason': {'id': '2026-02-23', 'rank': 12, 'trophies': 5900},
            },
        })
        self.store.upsert_player_data('my_player', p3, record_snapshot=True, snapshot_date='2026-12-27')
        legend_trends = self.store.player_trends(
            'my_player',
            ['#QRYU2892P'],
            ['legend_statistics.current_season.trophies', 'legend_statistics.current_season.rank'],
        )
        self.assertEqual(legend_trends['dates'], ['2026-12-25', '2026-12-26', '2026-12-27'])
        self.assertEqual(legend_trends['charts'][0]['series'][0]['values'], [None, None, 5510])
        self.assertEqual(legend_trends['charts'][1]['series'][0]['values'], [None, None, 42])

        # Edit player & verify private fields updated
        edited = self.service.edit_player('my_player', '#QRYU2892P', email='new@example.com', note='改备注')
        self.assertEqual(edited['email'], 'new@example.com')
        self.assertEqual(edited['note'], '改备注')

        # Verify default groups do not include 'robot'
        default_keys = [g['key'] for g in self.store.list_groups()]
        self.assertEqual(default_keys, ['my_player', 'focus_player'])

        # Create custom group, bulk import into it, rename, trends, and delete
        created = self.service.create_group('联赛主力')
        custom_key = created['group']['key']
        self.assertFalse(created['group']['is_system'])

        imp = self.service.import_players(custom_key, '号1-#QRYU2892P\n#2J29JJC20\n#QRYU2892P')
        self.assertEqual(imp['added'], 2)
        self.assertEqual(len(self.store.list_players(custom_key)), 2)

        renamed = self.service.rename_group(custom_key, '自定义大号')
        self.assertEqual(renamed['group']['name'], '自定义大号')

        self.store.upsert_player_data(custom_key, p1, record_snapshot=True, snapshot_date='2026-12-26')
        custom_trends = self.store.player_trends(custom_key, ['#QRYU2892P'], ['trophies'])
        self.assertEqual(custom_trends['charts'][0]['series'][0]['values'], [502])

        self.service.delete_player(custom_key, '#2J29JJC20')
        self.assertEqual(len(self.store.list_players(custom_key)), 1)

        # System groups cannot be deleted or renamed
        with self.assertRaises(ValueError):
            self.service.delete_group('my_player')
        with self.assertRaises(ValueError):
            self.service.rename_group('focus_player', '改名')

        # Deleting custom group removes its players and snapshots
        self.service.delete_group(custom_key)
        self.assertIsNone(self.store.get_group(custom_key))
        with self.assertRaises(KeyError):
            self.store.list_players(custom_key)

    async def test_timed_sync_is_persistent_and_independent_of_opening_page(self):
        self.store.add_player('my_player', '#QRYU2892P')
        now = datetime(2026, 12, 29, 8, 59)
        with (
            patch('autoclash.search.service._local_minute', return_value=now) as clock,
            patch('autoclash.search.store._now_iso', side_effect=lambda: clock.return_value.isoformat() + '+00:00'),
            patch.object(self.client, 'get_player', AsyncMock(return_value=SAMPLE_PLAYER_RAW)) as fetch,
        ):
            state = self.service.set_auto_daily_sync(True, '09:00', min_update_minutes=30)
            self.assertEqual(state['next_sync_at'], '2026-12-29 09:00')
            self.assertFalse(self.service.maybe_auto_daily_sync())
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))

            # Manual snapshots before the scheduled time do not cancel the scheduled run.
            self.service.start_sync('all')
            clock.return_value = now + timedelta(minutes=1)
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))
            await self.service.task
            self.assertTrue(self.service.maybe_auto_daily_sync(scheduled=True))
            await self.service.task
            fetch.assert_awaited_once()
            self.assertEqual(self.service.job['cached_profiles'], 1)
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))

            await self.service.close()
            reopened = SearchService(SearchStore(self.store.path), self.client)
            self.addAsyncCleanup(reopened.close)
            self.assertEqual(reopened.state()['next_sync_at'], '2026-12-30 09:00')
            self.assertEqual(reopened.state()['min_update_minutes'], 30)
            self.assertFalse(reopened.maybe_auto_daily_sync(scheduled=True))
            clock.return_value = datetime(2027, 1, 1, 10, 30)
            reopened.start_scheduler()
            await asyncio.sleep(0)
            await reopened.task
            self.assertEqual(fetch.await_count, 2)
            self.assertEqual(reopened.state()['next_sync_at'], '2027-01-02 09:00')
            await reopened.close()
            self.assertTrue(reopened.scheduler.cancelled())

    async def test_schedule_changes_take_effect_without_restart(self):
        self.store.add_player('my_player', '#QRYU2892P')
        with (
            patch('autoclash.search.service._local_minute', return_value=datetime(2026, 12, 29, 12)) as clock,
            patch.object(self.client, 'get_player', AsyncMock(return_value=SAMPLE_PLAYER_RAW)) as fetch,
        ):
            self.service.set_auto_daily_sync(True, '12:30')
            self.service.set_auto_daily_sync(True, '13:00')
            clock.return_value = datetime(2026, 12, 29, 12, 30)
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))
            self.service.set_auto_daily_sync(True, '12:30')
            await self.service.task
            self.service.set_auto_daily_sync(False)
            state = self.service.set_auto_daily_sync(True, '12:30')
            self.assertEqual(state['next_sync_at'], '2026-12-30 12:30')
            self.assertFalse(self.service.busy)
            fetch.assert_awaited_once()

    async def test_auto_sync_modes_and_time_validation(self):
        self.assertEqual(self.service.state()['daily_sync_time'], '')
        self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))
        for invalid in ('9:00', '24:00', '12:60', '01:02:03', 'abc'):
            with self.assertRaises(ValueError):
                self.service.set_auto_daily_sync(True, invalid)
        with patch('autoclash.search.service._local_minute', return_value=datetime(2026, 12, 29, 12)) as clock:
            state = self.service.set_auto_daily_sync(True, '00:00')
            self.assertEqual(state['next_sync_at'], '2026-12-30 00:00')
            clock.return_value = datetime(2026, 12, 30)
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))  # empty
            self.store.add_player('my_player', '#QRYU2892P')
            with patch.object(self.client, 'auth_state', return_value={'configured': False}):
                self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))
            state = self.service.set_auto_daily_sync(False)
            self.assertIsNone(state['next_sync_at'])
            self.assertFalse(self.service.maybe_auto_daily_sync(scheduled=True))
            self.assertFalse(self.service.maybe_auto_daily_sync())
            self.service.set_auto_daily_sync(True, '')
            with patch.object(self.client, 'get_player', AsyncMock(return_value=SAMPLE_PLAYER_RAW)):
                self.assertTrue(self.service.maybe_auto_daily_sync())
                await self.service.task
                self.assertFalse(self.service.maybe_auto_daily_sync())

    async def test_sync_all_and_war_tracking(self):
        self.store.add_player('my_player', '#QRYU2892P')
        custom = self.service.create_group('小号组')['group']['key']
        self.store.add_player(custom, '#QRYU2892P')
        self.store.add_clan('#Q2JV2JRL')

        with (
            patch.object(self.client, 'get_player', AsyncMock(return_value=SAMPLE_PLAYER_RAW)),
            patch.object(self.client, 'get_clan', AsyncMock(return_value=SAMPLE_CLAN_RAW)),
            patch.object(self.client, 'get_war_log', AsyncMock(return_value=[{
                'result': 'win',
                'endTime': '20261225T155312.000Z',
                'teamSize': 15,
                'attacksPerMember': 2,
                'clan': {'tag': '#Q2JV2JRL', 'name': 'A', 'clanLevel': 22, 'attacks': 28, 'stars': 45, 'destructionPercentage': 100.0, 'expEarned': 200, 'badgeUrls': {}},
                'opponent': {'tag': '#OPP', 'name': 'B', 'clanLevel': 20, 'stars': 30, 'destructionPercentage': 80.0, 'badgeUrls': {}},
            }])),
            patch.object(self.client, 'get_cwl_wars', AsyncMock(return_value=[])),
            patch.object(self.client, 'get_current_war', AsyncMock(return_value=SAMPLE_WAR_RAW)),
        ):
            self.service.start_sync('all')
            await self.service.task
            self.assertEqual(self.service.job['status'], 'done')
            self.assertEqual(self.service.job['updated_players'], 2)
            self.assertEqual(self.service.job['updated_clans'], 1)
            self.assertEqual(self.service.job['updated_members'], 1)
            self.assertEqual(self.service.job['updated_war_logs'], 1)

            detail = self.service.get_clan_detail('#Q2JV2JRL')
            self.assertEqual(len(detail['members']), 1)
            self.assertEqual(detail['war_log_count'], 1)

            wars = await self.service.query_wars_for_group(custom)
            self.assertEqual(len(wars['wars']), 1)
            self.assertEqual(wars['wars'][0]['matched_members'][0]['tag'], '#QRYU2892P')

    async def test_unconfigured_client_raises_auth_error(self):
        empty_client = ClashApiClient()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('COC_API_TOKEN', None)
            os.environ.pop('COC_API_EMAIL', None)
            os.environ.pop('COC_API_PASSWORD', None)
            with self.assertRaises(ClashAuthError):
                await empty_client.get_player('#QRYU2892P')


if __name__ == '__main__':
    unittest.main()
