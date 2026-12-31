"""Exercise the search router with an in-memory workbench and no external HTTP."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from fastapi import FastAPI

from autoclash.search.client import ClashApiClient
from autoclash.search.errors import ClashApiError, ClashAuthError, ClashNotFoundError
from autoclash.search.service import SearchService
from autoclash.search.store import SearchStore
from autoclash.web.search import router
from autoclash.web.store import Store


class SearchRoutesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router)
        self.client = ClashApiClient()
        self.client.save_credentials(mode='token', token='test-only')
        self.service = SearchService(SearchStore(':memory:'), self.client)
        self.app.state.search = self.service
        self.addAsyncCleanup(self.service.close)

    async def request(self, method, path, body=None, *, status=200, **query):
        # Send the request through FastAPI validation and router dependencies.
        async def receive():
            return {'type': 'http.request', 'body': json.dumps(body).encode(), 'more_body': False}

        messages = []

        async def send(message):
            messages.append(message)

        await self.app({
            'type': 'http', 'http_version': '1.1', 'method': method, 'scheme': 'http',
            'path': '/api/search' + path, 'query_string': urlencode(query).encode(),
            'headers': [(b'content-type', b'application/json')],
        }, receive, send)
        self.assertEqual(messages[0]['status'], status, messages)
        return json.loads(b''.join(m['body'] for m in messages[1:]))

    async def test_error_mapping_and_validation(self):
        for exc, status in (
            (ClashNotFoundError('missing'), 404), (ClashAuthError('auth'), 401),
            (ClashApiError('upstream'), 502), (ValueError('invalid'), 422), (RuntimeError('busy'), 409),
        ):
            with self.subTest(status=status):
                self.client.get_player = AsyncMock(side_effect=exc)
                response = await self.request('GET', '/lookup/player', status=status, tag='#AAA')
                self.assertEqual(response, {'detail': str(exc)})
        await self.request('GET', '/players/unknown', status=404)
        await self.request('GET', '/lookup/player', status=422)
        await self.request('POST', '/groups', {'name': 'team', 'extra': 1}, status=422)
        await self.request('GET', '/asset', status=400, url='https://example.org/icon.png')
        await self.request('GET', '/workbench/devices', status=503)

    async def test_player_history_keeps_all_successes_without_creating_subscriptions(self):
        await self.request('PATCH', '/settings', {'min_update_minutes': 0})
        self.client.get_player = AsyncMock(side_effect=[
            *({'tag': f'#AA{i}', 'name': str(i)} for i in range(8)),
            {'tag': '#AA0', 'name': 'renamed', 'trophies': 321, 'townHallLevel': 14,
             'heroes': [{'name': 'King', 'level': 50}]},
            ClashNotFoundError('missing'),
        ])
        for tag in [*(f'AA{i}' for i in range(8)), 'aa0']:
            await self.request('GET', '/lookup/player', tag=tag)
        await self.request('GET', '/lookup/player', tag='ZZZ', status=404)
        players = (await self.request('GET', '/history/players'))['players']
        self.assertEqual(len(players), 8)
        self.assertEqual(players[0]['payload']['heroes']['King']['level'], 50)
        self.assertEqual(self.client.get_player.await_count, 10)
        self.assertEqual([p['tag'] for p in players], ['#AA0', *(f'#AA{i}' for i in range(7, 0, -1))])
        self.assertEqual((players[0]['name'], players[0]['trophies'], players[0]['town_hall']), ('renamed', 321, 14))
        self.assertFalse(self.service.store.has_sync_targets())
        counts = (await self.request('GET', '/state'))['counts']
        self.assertEqual((counts['history'], counts['snapshots']), (8, 0))

    async def test_update_interval_setting_is_independent_of_schedule(self):
        self.assertEqual((await self.request('GET', '/state'))['min_update_minutes'], 15)
        state = await self.request('PATCH', '/settings', {
            'auto_daily_sync': False, 'daily_sync_time': '17:45', 'min_update_minutes': 30,
        })
        self.assertEqual(state['min_update_minutes'], 30)
        for invalid in (-1, 1.5, True):
            await self.request('PATCH', '/settings', {'min_update_minutes': invalid}, status=422)
        await self.request('PATCH', '/settings', {'min_update_minutes': 4, 'daily_sync_time': '25:00'}, status=422)
        state = await self.request('PATCH', '/settings', {'auto_daily_sync': False})
        self.assertEqual(state['min_update_minutes'], 30)
        state = await self.request('PATCH', '/settings', {'min_update_minutes': 0})
        self.assertEqual((state['auto_daily_sync'], state['daily_sync_time'], state['min_update_minutes']),
                         (False, '17:45', 0))

    async def test_player_interval_uses_last_success_and_expires_at_exact_boundary(self):
        self.client.get_player = AsyncMock(side_effect=[
            {'tag': '#AAA', 'name': 'Alice', 'heroes': [{'name': 'King', 'level': 25}]},
            ClashApiError('offline'), {'tag': '#AAA', 'name': 'Alice 2'},
        ])
        with patch('autoclash.search.store._now_iso', return_value='2026-12-29T23:50:00+00:00') as now:
            initial = await self.request('GET', '/lookup/player', tag='aaa')
            now.return_value = '2026-12-30T00:04:59+00:00'
            await self.request('POST', '/players/my_player', {'tag': '#AAA', 'note': 'private'}, status=201)
            cached = await self.request('GET', '/lookup/player', tag='#AAA')
            self.assertEqual(cached['source'], 'database')
            self.assertEqual(cached['payload'], initial['payload'])
            self.assertNotIn('note', cached)
            self.assertNotIn('payload_id', cached)
            self.assertEqual(cached['in_groups'], ['my_player'])
            self.assertEqual(cached['updated_at'], '2026-12-29T23:50:00+00:00')
            self.assertEqual(self.service.store.counts()['snapshots'], 1)
            self.client.get_player.assert_awaited_once()
            now.return_value = '2026-12-30T00:05:00+00:00'
            await self.request('GET', '/lookup/player', tag='#AAA', status=502)
            fresh = await self.request('GET', '/lookup/player', tag='#AAA')
            self.assertEqual((fresh['name'], fresh['source']), ('Alice 2', 'api'))
            self.assertEqual(self.client.get_player.await_count, 3)

    async def test_player_name_matches_are_local_until_tag_is_selected(self):
        store = self.service.store
        store.import_recent_players([
            {'tag': '#AAA', 'name': '小星'}, {'tag': '#BBB', 'name': '小星'},
            {'tag': '#CCC', 'name': '小星_100%'}, {'tag': '#DDD', 'name': 'Étoile'},
        ])
        self.client.clear_credentials()
        self.client._request = AsyncMock(return_value={
            'tag': '#BBB', 'name': '新名字', 'townHallLevel': 17, 'trophies': 4500, 'expLevel': 235,
            'leagueTier': {'name': 'Dragon League 30', 'iconUrls': {'small': 'dragon-icon'}},
        })

        async def matches(name):
            return (await self.request('GET', '/lookup/player/matches', name=name))['items']

        rows = await matches('  小星  ')
        self.assertEqual([r['tag'] for r in rows], ['#AAA', '#BBB', '#CCC'])
        self.assertEqual(await matches('AAA'), [])
        self.assertEqual(await matches('%'), [rows[2]])
        self.assertEqual(await matches('_'), [rows[2]])
        self.assertEqual((await matches('éTO'))[0]['tag'], '#DDD')
        self.client._request.assert_not_awaited()

        await self.request('GET', '/lookup/player', tag=rows[1]['tag'])
        self.client._request.assert_awaited_once_with('GET', '/players/%23BBB')
        self.assertEqual([r['tag'] for r in await matches('小星')], ['#AAA', '#CCC'])
        fresh, = await matches('新名字')
        self.assertEqual((fresh['town_hall'], fresh['trophies']), (17, 4500))
        self.assertEqual((fresh['exp_level'], fresh['league_name'], fresh['league_icon_url']),
                         (235, 'Dragon League 30', 'dragon-icon'))
        self.assertNotIn('payload', fresh)
        self.assertFalse(store.has_sync_targets())

    async def test_player_name_matches_include_roster_only_and_prefer_latest_per_tag(self):
        self.client.get_clan = AsyncMock(return_value={
            'tag': '#CCC', 'name': '星河', 'memberList': [
                {'tag': '#AAA', 'name': '夜星', 'townHallLevel': 16, 'trophies': 3600, 'expLevel': 175,
                 'leagueTier': {'name': 'Titan League 25', 'iconUrls': {'small': 'titan-icon'}}},
                {'tag': '#BBB', 'name': '夜星'},
            ],
        })
        await self.request('GET', '/lookup/clan', tag='#CCC')
        self.client.get_player = AsyncMock(return_value={'tag': '#BBB', 'name': '朝阳'})
        await self.request('GET', '/lookup/player', tag='#BBB')
        result = await self.request('GET', '/lookup/player/matches', name='星')
        row, = result['items']
        self.assertEqual((row['tag'], row['clan_name'], row['town_hall'], row['trophies']),
                         ('#AAA', '星河', 16, 3600))
        self.assertEqual((row['exp_level'], row['league_name'], row['league_icon_url']),
                         (175, 'Titan League 25', 'titan-icon'))
        self.assertEqual(self.service.store.counts()['history'], 1)
        self.client.get_player.assert_awaited_once()

    async def test_clan_name_matches_forward_cursor_and_do_not_save_partial_profiles(self):
        self.client._request = AsyncMock(side_effect=[
            {'items': [
                {'tag': '#AAA', 'name': '星 & 月', 'type': 'inviteOnly', 'clanLevel': 20, 'members': 42, 'clanPoints': 12345},
                {'tag': '#BBB', 'name': '星 & 月', 'type': 'closed', 'badgeUrls': {'small': 'badge'}},
            ], 'paging': {'cursors': {'after': 'a+b/='}}},
            {'items': [{'tag': '#CCC', 'name': '星 & 月'}]},
        ])
        path = '/lookup/clan/matches'
        page = await self.request('GET', path, name='星 & 月')
        a, b = page['items']
        self.assertEqual(
            (a['tag'], a['level'], a['member_count'], a['points'], a['clan_type']),
            ('#AAA', 20, 42, 12345, 'inviteOnly'),
        )
        self.assertEqual((b['tag'], b['badge_url'], b['clan_type']), ('#BBB', 'badge', 'closed'))
        self.assertEqual(page['after'], 'a+b/=')
        last = await self.request('GET', path, name='星 & 月', after=page['after'])
        self.assertEqual((last['items'][0]['tag'], last['items'][0]['clan_type']), ('#CCC', 'open'))
        self.assertIsNone(last['after'])
        self.client._request.assert_awaited_with(
            'GET', '/clans?' + urlencode({'name': '星 & 月', 'limit': 100, 'after': 'a+b/='}),
        )
        self.assertEqual(self.service.store.clan_history(), [])
        await self.request('GET', path, name='   ', status=422)
        await self.request('GET', '/lookup/other/matches', name='abc', status=422)

    async def test_import_recent_players_only_fills_missing_history(self):
        self.client.get_player = AsyncMock(return_value={'tag': '#AAA', 'name': 'current'})
        await self.request('GET', '/lookup/player', tag='AAA')
        recent = {'players': [{'tag': 'aaa', 'name': 'old'}, {'tag': '#BBB', 'name': 'browser'}]}
        for _ in range(2):
            await self.request('POST', '/history/players/import', recent)
        first, second = (await self.request('GET', '/history/players'))['players']
        self.assertEqual((first['name'], second['name'], second['updated_at']), ('current', 'browser', None))
        self.assertIsNotNone(first['created_at'])
        self.assertIsNone(second['created_at'])
        self.client.get_player.assert_awaited_once()

    async def test_clan_history_shares_profiles_without_automatic_follow_or_live_detail(self):
        store = self.service.store
        raw = {'tag': '#CCC', 'name': 'Clan', 'clanLevel': 10, 'memberList': [{'tag': '#AAA', 'name': 'Alice'}]}
        self.client.get_clan = AsyncMock(return_value=raw)
        await self.request('GET', '/lookup/clan', tag='ccc')
        self.assertFalse(store.has_sync_targets())
        self.assertEqual(store.db.execute('SELECT count(*) FROM clan_snapshots').fetchone()[0], 0)
        followed = await self.request('POST', '/clans', {'tag': 'CCC', 'fetch_now': False}, status=201)
        self.assertEqual(followed['clan']['level'], 10)
        self.client.get_clan.return_value = {**raw, 'clanLevel': 11}
        cached = await self.request('GET', '/lookup/clan', tag='CCC')
        self.assertEqual((cached['level'], cached['source'], cached['followed']), (10, 'database', True))
        self.assertEqual(cached['member_tags'], ['#AAA'])
        self.client.get_clan.assert_awaited_once()
        await self.request('PATCH', '/settings', {'min_update_minutes': 0})
        await self.request('GET', '/lookup/clan', tag='CCC')
        self.assertEqual(store.list_clans()[0]['level'], 11)
        await self.request('DELETE', '/clans/#CCC')
        await self.request('POST', '/history/clans/import', {'clans': [
            {'tag': 'CCC', 'name': 'old'}, {'tag': 'DDD', 'name': 'browser'},
        ]})
        first, second = (await self.request('GET', '/history/clans'))['clans']
        self.assertEqual((first['name'], second['name']), ('Clan', 'browser'))
        self.assertFalse(first['followed'])
        detail = await self.request('GET', '/history/clans/#CCC')
        self.assertEqual(detail['members'][0]['name'], 'Alice')
        self.assertEqual(self.client.get_clan.await_count, 2)
        self.assertFalse(store.has_sync_targets())
        self.assertNotEqual(store.add_clan('CCC')['id'], followed['clan']['id'])

    async def test_resolve_clan_uses_database_first_and_only_queries_api_when_missing(self):
        store = self.service.store
        raw_clan = {
            'tag': '#CCC',
            'name': 'Saved Clan',
            'clanLevel': 15,
            'members': 1,
            'memberList': [{'tag': '#AAA', 'name': 'Alice', 'townHallLevel': 17, 'trophies': 5000}],
        }
        self.client.get_player = AsyncMock(return_value={
            'tag': '#AAA',
            'name': 'Alice',
            'trophies': 5000,
            'clan': {'tag': '#CCC', 'name': 'Saved Clan'},
        })
        self.client.get_clan = AsyncMock(return_value=raw_clan)

        await self.request('POST', '/players/my_player', {'tag': '#AAA', 'fetch_now': True}, status=201)
        players = (await self.request('GET', '/players/my_player'))['players']
        self.assertFalse(players[0]['clan_in_db'])

        # Legacy name-only stub (updated_at IS NULL) should still trigger a one-time API fetch.
        await self.request('POST', '/history/clans/import', {'clans': [{'tag': '#CCC', 'name': 'Old Stub'}]})
        players = (await self.request('GET', '/players/my_player'))['players']
        self.assertFalse(players[0]['clan_in_db'])

        first = await self.request('GET', '/clans/#CCC/resolve')
        self.assertEqual(first['source'], 'api')
        self.assertEqual(first['clan']['level'], 15)
        self.assertFalse(first['clan']['followed'])
        self.assertEqual(first['members'][0]['tag'], '#AAA')
        self.assertFalse(first['members'][0].get('partial'))
        self.client.get_clan.assert_awaited_once()

        # Player listing now reports clan_in_db=True, and resolving again uses DB without calling API.
        players = (await self.request('GET', '/players/my_player'))['players']
        self.assertTrue(players[0]['clan_in_db'])
        second = await self.request('GET', '/clans/#CCC/resolve')
        self.assertEqual(second['source'], 'database')
        self.assertEqual(second['clan']['level'], 15)
        self.client.get_clan.assert_awaited_once()

        # Even explicit refresh respects a recent profile.
        await self.request('POST', '/clans', {'tag': '#CCC', 'fetch_now': False}, status=201)
        third = await self.request('GET', '/clans/#CCC/resolve')
        self.assertEqual(third['source'], 'database')
        self.assertTrue(third['clan']['followed'])
        self.client.get_clan.assert_awaited_once()

        self.client.get_clan.return_value = {**raw_clan, 'clanLevel': 16}
        cached = await self.request('GET', '/clans/#CCC/resolve', refresh='true')
        self.assertEqual((cached['source'], cached['clan']['level']), ('database', 15))
        self.client.get_clan.assert_awaited_once()
        await self.request('PATCH', '/settings', {'min_update_minutes': 0})
        refreshed = await self.request('GET', '/clans/#CCC/resolve', refresh='true')
        self.assertEqual(refreshed['source'], 'api')
        self.assertEqual(refreshed['clan']['level'], 16)
        self.assertTrue(refreshed['clan']['followed'])
        self.assertEqual(self.client.get_clan.await_count, 2)
        self.assertEqual(store.get_clan('#CCC')['level'], 16)

    async def test_clan_warlog_route_returns_logs_and_cwl_wars(self):
        store = self.service.store
        store.upsert_war_logs([
            {
                'clan_tag': '#CCC', 'end_time': '2026-12-25T10:00:00+00:00', 'end_date': '2026-12-25',
                'clan_name': 'Clan C', 'clan_level': 20, 'clan_badge_url': None,
                'opponent_name': 'Opp', 'opponent_tag': '#OPP', 'opponent_level': 18, 'opponent_badge_url': None,
                'result': 'win', 'team_size': 15, 'attacks_per_member': 2, 'attacks': 28,
                'stars': 45, 'destruction': 100.0, 'opponent_stars': 38, 'opponent_destruction': 90.0, 'exp_earned': 300,
            },
            {
                'clan_tag': '#CCC', 'end_time': '2026-12-09T10:00:00+00:00', 'end_date': '2026-12-09',
                'clan_name': 'Clan C', 'clan_level': 20, 'clan_badge_url': None,
                'opponent_name': '', 'opponent_tag': '', 'opponent_level': 0, 'opponent_badge_url': None,
                'result': 'unknown', 'team_size': 15, 'attacks_per_member': 1, 'attacks': 105,
                'stars': 277, 'destruction': 655.67, 'opponent_stars': 301, 'opponent_destruction': 0.0, 'exp_earned': 0,
            },
        ])
        store.upsert_cwl_wars([{
            'clan_tag': '#CCC', 'war_tag': '#W1', 'season': '2026-12', 'round_num': 1,
            'state': 'warEnded', 'result': 'win', 'team_size': 15,
            'start_time': '2026-12-02T10:00:00+00:00', 'end_time': '2026-12-03T10:00:00+00:00', 'end_date': '2026-12-03',
            'clan_name': 'Clan C', 'clan_level': 20, 'clan_badge_url': None,
            'attacks': 15, 'stars': 42, 'destruction': 97.5,
            'opponent_tag': '#E1', 'opponent_name': 'Enemy 1', 'opponent_level': 19, 'opponent_badge_url': None,
            'opponent_attacks': 14, 'opponent_stars': 35, 'opponent_destruction': 86.0,
        }])
        all_data = await self.request('GET', '/clans/#CCC/warlog')
        self.assertEqual(len(all_data['logs']), 2)
        self.assertEqual(len(all_data['cwl_wars']), 1)
        self.assertEqual((all_data['cwl_wars'][0]['season'], all_data['cwl_wars'][0]['opponent_name']), ('2026-12', 'Enemy 1'))

        regular_only = await self.request('GET', '/clans/#CCC/warlog', regular_only='true')
        self.assertEqual(len(regular_only['logs']), 1)
        self.assertEqual(regular_only['cwl_wars'], [])

    async def test_sync_logs_filter_and_page_completed_runs(self):
        self.assertEqual((await self.request('GET', '/sync/logs'))['logs'], [])
        await self.request('GET', '/sync/logs', page=0, status=422)
        self.service.store.add_player('my_player', '#AAA')
        player = {'tag': '#AAA', 'name': 'Alice'}
        self.client.get_player = AsyncMock(side_effect=[ClashApiError('offline')] + [player] * 6)
        for _ in range(7):
            await self.request('POST', '/sync', {'scope': 'my_player'}, status=202)
            await self.service.task
        first = await self.request('GET', '/sync/logs')
        self.assertEqual((first['total'], first['pages'], len(first['logs'])), (7, 2, 6))
        self.assertEqual(first['logs'][0]['id'], self.service.job['id'])
        self.assertEqual(first['logs'][0]['updated_players'], 0)
        self.assertEqual(first['logs'][0]['cached_profiles'], 1)
        self.assertEqual(self.client.get_player.await_count, 2)
        second = await self.request('GET', '/sync/logs', page=2)
        issues = await self.request('GET', '/sync/logs', issues_only='true')
        self.assertEqual(issues['total'], 1)
        self.assertEqual(issues['logs'], second['logs'])
        failure, = issues['logs']
        self.assertEqual((failure['trigger'], failure['result']), ('manual', 'failed'))
        self.assertEqual(failure['errors'], [{'tag': '#AAA', 'error': 'offline'}])
        self.assertNotIn('test-only', json.dumps(issues))

    async def test_player_edit_and_trends(self):
        self.client.get_player = AsyncMock(return_value={'tag': '#AAA', 'name': 'Alice', 'trophies': 123})
        path = '/players/my_player'
        created = await self.request('POST', path, {'tag': 'aaa', 'note': 'first'}, status=201)
        self.assertEqual(created['player']['note'], 'first')
        changed = await self.request('PUT', path + '/#AAA', {'note': 'second'})
        self.assertEqual(changed['player']['note'], 'second')
        self.client.get_player.assert_awaited_once()
        players = await self.request('GET', path)
        self.assertEqual(players['players'][0]['tag'], '#AAA')
        dates = await self.request('GET', '/trends/dates', group_type='my_player')
        trends = await self.request('POST', '/trends', {
            'group_type': 'my_player', 'tags': ['#AAA'], 'metrics': ['trophies'],
            'start_date': dates['dates'][0], 'end_date': dates['dates'][0],
        })
        self.assertEqual(trends['charts'][0]['series'][0]['values'], [123])

    async def test_workbench_latest_scan_and_import(self):
        workbench = Store(':memory:')
        self.addCleanup(workbench.db.close)
        self.app.state.store = workbench
        workbench.db.executescript("""
            INSERT INTO devices(serial, model, scan_id) VALUES ('B', NULL, NULL), ('A', 'Phone', 'now');
            INSERT INTO accounts(serial, display_name, tag, scan_id, position) VALUES
                ('A','old','OLD','old',0), ('A','new',' bbb ','now',2),
                ('A','saved','aaa','now',1), ('A','bad','?','now',3), ('A','blank',NULL,'now',4);
        """)
        self.service.store.add_player('my_player', '#AAA')
        statements = []
        workbench.db.set_trace_callback(statements.append)
        response = await self.request('GET', '/workbench/devices')
        self.assertEqual(len(statements), 1)
        phone, empty = response['devices']
        self.assertEqual((phone['model'], empty['model'], empty['accounts']), ('Phone', 'B', []))
        self.assertEqual((phone['account_count'], phone['valid_count'], phone['new_count']), (4, 2, 1))
        self.assertEqual([a['tag'] for a in phone['accounts']], ['#AAA', '#BBB', '?', ''])
        self.assertTrue(phone['accounts'][0]['already_in_group'])
        result = await self.request('POST', '/players/my_player/import-workbench', {
            'items': [{'tag': '#AAA'}, {'tag': '#BBB', 'note': 'new'}],
        })
        self.assertEqual(result, {'selected': 2, 'added': 1, 'skipped': 1})
        self.assertEqual(self.service.store.get_player('my_player', '#BBB')['note'], 'new')
        await self.request('GET', '/workbench/devices', group='missing', status=404)

    async def test_player_clan_history_route_and_lookup_payload(self):
        await self.request('PATCH', '/settings', {'min_update_minutes': 0})
        self.client.get_player = AsyncMock(side_effect=[
            {'tag': '#AAA', 'name': 'Alice', 'role': 'member', 'clan': {'tag': '#C11', 'name': 'Alpha'}},
            {'tag': '#AAA', 'name': 'Alice', 'role': 'coLeader', 'clan': {'tag': '#C22', 'name': 'Beta'}},
        ])
        self.client.get_clan = AsyncMock(return_value={
            'tag': '#C11', 'name': 'Alpha', 'clanLevel': 20, 'members': 0, 'memberList': [],
        })
        with patch('autoclash.search.store._now_iso', side_effect=[
            '2026-02-01T10:00:00+00:00',
            '2026-02-05T10:00:00+00:00',
            '2026-02-06T10:00:00+00:00',
        ]):
            first = await self.request('GET', '/lookup/player', tag='aaa')
            self.assertEqual([(c['clan_tag'], c['is_current']) for c in first['clan_history']], [('#C11', True)])

            second = await self.request('GET', '/lookup/player', tag='#AAA')
            self.assertEqual(
                [(c['clan_tag'], c['is_current'], c['left_at']) for c in second['clan_history']],
                [('#C22', True, None), ('#C11', False, '2026-02-05T10:00:00+00:00')],
            )
            self.assertFalse(second['clan_history'][1]['clan_in_db'])

            # Resolving the historical clan stores it locally and enriches subsequent history queries.
            await self.request('GET', '/clans/#C11/resolve')
            history = await self.request('GET', '/history/players/aaa/clans')
            self.assertEqual(history['tag'], '#AAA')
            self.assertEqual([c['clan_tag'] for c in history['clans']], ['#C22', '#C11'])
            self.assertTrue(history['clans'][1]['clan_in_db'])
            self.assertEqual(history['clans'][1]['clan_level'], 20)

        await self.request('GET', '/history/players/!!/clans', status=422)


class ClientAuthTest(unittest.IsolatedAsyncioTestCase):
    async def test_developer_login_shared_across_concurrent_requests(self):
        client = ClashApiClient()
        client.save_credentials(mode='developer', email='test@example.org', password='test')
        with patch.object(client.auth, '_login_developer_sync', return_value=('test-key', '192.0.2.1')) as login:
            tokens = await asyncio.gather(*(client.auth.ensure_token() for _ in range(5)))
        self.assertEqual(tokens, ['test-key'] * 5)
        login.assert_called_once()
        self.assertEqual(client.auth_state()['active_ip'], '192.0.2.1')

    async def test_concurrent_rejections_reuse_refreshed_token(self):
        client = ClashApiClient()
        client.save_credentials(mode='developer', email='test@example.org', password='test')
        with patch.object(client.auth, '_login_developer_sync', side_effect=[('old', 'ip1'), ('new', 'ip2')]) as login:
            self.assertEqual(await client.auth.ensure_token(), 'old')
            tokens = await asyncio.gather(*(client.auth.ensure_token(rejected_token='old') for _ in range(5)))
        self.assertEqual(tokens, ['new'] * 5)
        self.assertEqual(login.call_count, 2)

    async def test_password_change_while_logging_in_discards_old_session(self):
        client = ClashApiClient()
        client.save_credentials(mode='developer', email='test@example.org', password='old')

        async def switch_credentials(*args):
            client.save_credentials(mode='developer', email='other@example.org', password='new')
            return 'stale', 'ip1'

        with patch('autoclash.search.auth.asyncio.to_thread', side_effect=switch_credentials):
            with self.assertRaises(ClashAuthError):
                await client.auth.ensure_token()
        self.assertFalse(client.auth_state()['has_active_token'])
        self.assertIsNone(client.auth_state()['active_ip'])

    async def test_only_developer_credentials_refresh_after_auth_error(self):
        client = ClashApiClient()
        client.save_credentials(mode='developer', email='test@example.org', password='test')
        with (
            patch.object(client.auth, '_login_developer_sync', side_effect=[('first', 'ip1'), ('second', 'ip2')]),
            patch.object(client, '_api_request_sync', side_effect=[ClashAuthError('expired'), {'tag': '#AAA'}]) as api,
        ):
            self.assertEqual(await client.get_player('#AAA'), {'tag': '#AAA'})
            self.assertEqual([c.args[2] for c in api.call_args_list], ['first', 'second'])

        client.save_credentials(mode='token', token='manual')
        with patch.object(client, '_api_request_sync', side_effect=ClashAuthError('expired')) as api:
            with self.assertRaises(ClashAuthError):
                await client.get_player('#AAA')
            api.assert_called_once()

    async def test_split_proxy_invalid_ip_rebinds_developer_key_to_api_ip(self):
        client = ClashApiClient()
        client.save_credentials(mode='developer', email='test@example.org', password='test')
        invalid_ip_err = ClashAuthError(
            'API 令牌与当前出口 IP（203.0.113.9）不匹配。',
            status_code=403,
            reason='accessDenied.invalidIp',
            ip='203.0.113.9',
        )
        with (
            patch.object(
                client.auth, '_login_developer_sync',
                side_effect=[('portal-key', '198.51.100.2'), ('api-ip-key', '203.0.113.9')],
            ) as login,
            patch.object(client, '_api_request_sync', side_effect=[invalid_ip_err, {'tag': '#AAA'}]) as api,
        ):
            self.assertEqual(await client.get_player('#AAA'), {'tag': '#AAA'})
        self.assertEqual([c.args[2] for c in api.call_args_list], ['portal-key', 'api-ip-key'])
        self.assertEqual(login.call_args_list[1].kwargs, {'required_ip': '203.0.113.9'})
        self.assertEqual(client.auth_state()['active_ip'], '203.0.113.9')
