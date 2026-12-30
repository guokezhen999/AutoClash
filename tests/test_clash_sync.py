"""Offline regression tests for search sync, identity changes and API failures."""

import asyncio
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from autoclash.search.auth import ClashAuth
from autoclash.search.client import ClashApiClient
from autoclash.search.errors import ClashApiError, ClashAuthError, ClashNotFoundError
from autoclash.search.normalize import normalize_player_payload
from autoclash.search.service import SearchService
from autoclash.search.store import SearchStore
from autoclash.web.search import PlayerEditBody, search_edit_player


A = {'tag': '#AAA', 'name': 'Alice', 'trophies': 123}
B = {'tag': '#BBB', 'name': 'Bob', 'trophies': 456}
CLAN = {'tag': '#CCC', 'members': 2, 'memberList': [A, B]}
GROUP = 'my_player'


class SyncTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = SearchStore(':memory:')
        self.client = ClashApiClient()
        self.client.save_credentials(mode='token', token='test')
        self.svc = SearchService(self.db, self.client)
        self.addAsyncCleanup(self.svc.close)
        self.client.get_player = AsyncMock(side_effect=ClashApiError('offline'))
        self.client.get_clan = AsyncMock(return_value=CLAN)
        self.client.get_war_log = AsyncMock(return_value=[])
        self.client.get_cwl_wars = AsyncMock(return_value=[])

    async def sync(self, scope='all'):
        self.svc.start_sync(scope)
        await self.svc.task
        return self.svc.job

    def seed_clan(self):
        self.db.add_clan('#CCC')
        self.db.replace_clan_members('#CCC', [normalize_player_payload(p) for p in (A, B)])

    def members(self):
        return {m['tag']: m['trophies'] for m in self.db.list_clan_members('#CCC')}

    async def test_members_preserve_failed_details_and_remove_departed(self):
        self.svc.set_auto_daily_sync(False, min_update_minutes=0)
        self.seed_clan()
        self.client.get_player.side_effect = [{**A, 'trophies': 999}, ClashApiError('timeout')]
        job = await self.sync('clans')
        self.assertEqual(self.members(), {'#AAA': 999, '#BBB': 456})
        self.assertEqual(job['updated_members'], 1)
        self.assertEqual(job['result'], 'partial')
        self.client.get_clan.return_value = {**CLAN, 'members': 1, 'memberList': [B]}
        self.client.get_player.side_effect = ClashApiError('timeout')
        await self.sync('clans')
        self.assertEqual(self.members(), {'#BBB': 456})

    async def test_empty_and_missing_rosters_are_different(self):
        self.seed_clan()
        for raw in ({'tag': '#CCC'}, {**CLAN, 'memberList': []}, {**CLAN, 'memberList': [A, A]}):
            self.client.get_clan.return_value = raw
            job = await self.sync('clans')
            self.assertTrue(job['errors'])
            self.assertEqual(self.members(), {'#AAA': 123, '#BBB': 456})
        self.client.get_clan.return_value = {**CLAN, 'members': 0, 'memberList': []}
        await self.sync('clans')
        self.assertEqual(self.members(), {})

    async def test_incomplete_cached_roster_keeps_existing_members_without_another_request(self):
        self.seed_clan()
        self.client.get_clan.return_value = {'tag': '#CCC', 'name': 'Clan'}
        await self.svc.lookup_clan('#CCC')
        job = await self.sync('clans')
        self.assertEqual(job['cached_profiles'], 3)
        self.client.get_clan.assert_awaited_once()
        self.client.get_player.assert_not_awaited()
        self.assertEqual(self.members(), {'#AAA': 123, '#BBB': 456})

    async def test_one_fetch_per_tag_and_independent_group_snapshots(self):
        for group in (GROUP, 'focus_player'):
            self.db.add_player(group, '#AAA', note=group)
        self.db.add_clan('#CCC')
        self.client.get_player.side_effect = [A, B]
        with patch.object(self.db, '_save_profile', wraps=self.db._save_profile) as save:
            job = await self.sync()
        self.assertEqual(save.call_count, 2)
        self.assertEqual(self.client.get_player.await_count, 2)
        self.assertEqual(job['result'], 'success')
        self.assertEqual(job['updated_players'], 2)
        self.assertEqual(self.db.counts()['snapshots'], 2)
        self.assertEqual(self.members(), {'#AAA': 123, '#BBB': 456})
        for group in (GROUP, 'focus_player'):
            self.assertEqual(self.db.get_player(group, '#AAA')['note'], group)
        self.assertIsNotNone(self.svc.state()['last_sync_at'])

    async def test_cached_clan_and_members_have_independent_intervals_and_daily_snapshots(self):
        self.client.get_clan.return_value = {**CLAN, 'isWarLogPublic': True}
        self.client.get_player.side_effect = [A, B, {**A, 'trophies': 999}]
        with (
            patch('autoclash.search.store._now_iso', return_value='2026-12-29T23:45:00+00:00') as now,
            patch('autoclash.search.service._today_local', return_value='2026-12-29') as day,
        ):
            await self.svc.lookup_player('#AAA')
            now.return_value = '2026-12-29T23:55:00+00:00'
            await self.svc.lookup_clan('#CCC')
            await self.svc.add_clan('#CCC')
            await self.svc.add_player(GROUP, '#AAA')
            self.db.add_player('focus_player', '#AAA')
            first = await self.sync()
            self.assertEqual((first['cached_profiles'], first['updated_members']), (2, 1))
            self.assertEqual(self.members(), {'#AAA': 123, '#BBB': 456})
            self.assertEqual(self.db.counts()['snapshots'], 2)
            self.client.get_clan.assert_awaited_once()
            self.client.get_war_log.assert_not_awaited()
            self.assertEqual(self.client.get_player.await_count, 2)

            now.return_value = '2026-12-30T00:01:00+00:00'
            day.return_value = '2026-12-30'
            second = await self.sync()
            self.assertEqual((second['cached_profiles'], second['updated_members']), (2, 1))
            self.assertEqual(self.members(), {'#AAA': 999, '#BBB': 456})
            self.assertEqual(self.db.counts()['snapshots'], 4)
            self.assertEqual(self.db.db.execute('SELECT COUNT(*) FROM clan_snapshots').fetchone()[0], 2)
            self.assertEqual(self.db.get_clan('#CCC')['updated_at'], '2026-12-29T23:55:00+00:00')
            self.client.get_clan.assert_awaited_once()
            self.client.get_player.assert_awaited_with('#AAA')

            cached = await self.sync()
            self.assertEqual((cached['result'], cached['cached_profiles']), ('success', 3))
            self.assertEqual(self.svc.state()['last_sync_date'], '2026-12-30')
            self.assertEqual(self.client.get_player.await_count, 3)
            self.assertEqual(self.db.get_player(GROUP, '#AAA')['updated_at'], now.return_value)

            now.return_value = '2026-12-30T00:02:00+00:00'
            self.svc.set_auto_daily_sync(False, min_update_minutes=5)
            self.client.get_player.side_effect = [B]
            expired = await self.sync('clans')
            self.assertEqual((expired['updated_clans'], expired['updated_members'], expired['cached_profiles']),
                             (1, 1, 1))
            self.client.get_player.assert_awaited_with('#BBB')
            self.assertEqual(self.client.get_clan.await_count, 2)
            self.client.get_war_log.assert_awaited_once()

    async def test_tag_change_reuses_shared_profile_without_resetting_its_age(self):
        self.db.add_player(GROUP, '#AAA')
        self.db.record_player_lookup(normalize_player_payload(B))
        before = self.db.player_history()[0]['updated_at']
        result = await self.svc.edit_and_refresh_player(GROUP, '#AAA', new_tag='#BBB')
        self.assertEqual((result['player']['name'], result['player']['updated_at']), ('Bob', before))
        self.assertEqual(self.db.counts()['snapshots'], 1)
        self.client.get_player.assert_not_awaited()

    async def test_failure_does_not_advance_success_and_first_open_can_retry(self):
        self.db.add_player(GROUP, '#AAA')
        job = await self.sync()
        self.assertEqual(job['status'], 'error')
        self.assertEqual(job['result'], 'failed')
        self.assertIsNone(self.svc.state()['last_sync_at'])
        self.assertIsNotNone(self.svc.state()['last_sync_attempt_at'])
        self.assertEqual(self.db.counts()['snapshots'], 0)
        self.client.get_player.side_effect = [A]
        self.assertTrue(self.svc.maybe_auto_daily_sync())
        await self.svc.task
        self.assertFalse(self.svc.maybe_auto_daily_sync())
        recent, previous = self.db.sync_logs()['logs']
        self.assertEqual((recent['trigger'], recent['result']), ('open', 'success'))
        self.assertEqual((previous['trigger'], previous['result']), ('manual', 'failed'))

    async def test_partial_and_invalid_response_do_not_advance_success(self):
        self.db.set_meta('last_daily_sync_at', '2020-01-01 00:00:00')
        self.db.add_player(GROUP, '#AAA')
        self.db.add_player(GROUP, '#BBB')
        self.client.get_player.side_effect = [{**A, 'trophies': 'invalid'}, B]
        job = await self.sync()
        self.assertEqual(job['result'], 'partial')
        self.assertEqual(job['errors'][0]['tag'], '#AAA')
        log, = self.db.sync_logs(issues_only=True)['logs']
        self.assertEqual((log['result'], log['updated_players'], log['error_count']), ('partial', 1, 1))
        self.assertEqual(self.db.counts()['snapshots'], 1)
        self.assertEqual(self.svc.state()['last_sync_at'], '2020-01-01 00:00:00')

    async def test_delete_while_fetching_cannot_resurrect_player_or_clan(self):
        self.db.add_player(GROUP, '#AAA')
        self.db.add_clan('#CCC')

        async def fetch_clan(tag):
            self.svc.delete_clan(tag)
            return CLAN

        async def fetch_player(tag):
            self.svc.delete_player(GROUP, tag)
            return A

        self.client.get_clan.side_effect = fetch_clan
        self.client.get_player.side_effect = fetch_player
        await self.sync()
        self.assertEqual(self.db.list_players(GROUP), [])
        self.assertEqual(self.db.list_clans(), [])
        self.assertEqual(self.db.counts()['snapshots'], 0)
        self.assertEqual(self.members(), {})
        self.assertIsNone(self.svc.state()['last_sync_at'])

    async def test_readding_same_tag_does_not_receive_inflight_result(self):
        async def replace(tag):
            self.svc.delete_player(GROUP, tag)
            self.db.add_player(GROUP, tag, note='replacement')
            return A

        self.client.get_player.side_effect = replace
        await self.svc.add_player(GROUP, '#AAA')
        player = self.db.get_player(GROUP, '#AAA')
        self.assertEqual((player['note'], player['name']), ('replacement', ''))
        self.assertEqual(self.db.counts()['snapshots'], 0)

    async def test_deleted_clan_cannot_receive_late_members_or_logs(self):
        self.svc.set_auto_daily_sync(False, min_update_minutes=0)
        self.seed_clan()
        self.client.get_clan.return_value = {**CLAN, 'isWarLogPublic': True}

        async def remove_clan(tag):
            if tag == '#AAA':
                self.svc.delete_clan('#CCC')
            return A if tag == '#AAA' else B

        self.client.get_player.side_effect = remove_clan
        await self.sync('clans')
        self.assertEqual(self.members(), {})
        self.client.get_war_log.assert_not_awaited()

    async def test_tag_change_resets_profile_and_preserves_history(self):
        self.db.add_player(GROUP, '#AAA')
        self.db.upsert_player_data(GROUP, normalize_player_payload(A))
        edited = self.svc.edit_player(GROUP, '#AAA', new_tag='#BBB', note='new')
        self.assertEqual((edited['name'], edited['trophies'], edited['payload']), ('', 0, {}))
        self.assertEqual(edited['note'], 'new')
        self.assertEqual(self.db.player_trends(GROUP, ['#BBB'], ['trophies'])['dates'], [])
        self.assertTrue(self.db.player_trends(GROUP, ['#AAA'], ['trophies'])['dates'])
        self.db.add_player(GROUP, '#AAA')
        with self.assertRaises(ValueError):
            self.svc.edit_player(GROUP, '#BBB', new_tag='#AAA')
        self.assertEqual(self.db.get_player(GROUP, '#BBB')['note'], 'new')

    async def test_edit_route_refreshes_only_when_tag_changes(self):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(search=self.svc)))
        self.db.add_player(GROUP, '#AAA')
        await search_edit_player(request, GROUP, '#AAA', PlayerEditBody(new_tag='aaa', note='x'))
        self.client.get_player.assert_not_awaited()
        self.client.get_player.side_effect = [B, ClashApiError('offline')]
        result = await search_edit_player(request, GROUP, '#AAA', PlayerEditBody(new_tag='#BBB'))
        self.assertEqual(result['player']['name'], 'Bob')
        self.assertIsNone(result['warning'])
        result = await search_edit_player(request, GROUP, '#BBB', PlayerEditBody(new_tag='#AAA'))
        self.assertIn('offline', result['warning'])
        self.assertEqual(result['player']['name'], '')

    async def test_late_war_log_is_discarded_after_refollow(self):
        self.db.add_clan('#CCC')
        self.client.get_clan.return_value = {**CLAN, 'members': 0, 'memberList': [], 'isWarLogPublic': True}

        async def replace(tag, *, limit):
            self.db.delete_clan(tag)
            self.db.add_clan(tag)
            return [{'endTime': '20261225T155312.000Z', 'clan': {'tag': tag}}]

        self.client.get_war_log.side_effect = replace
        await self.sync('clans')
        self.client.get_war_log.assert_awaited_once()
        self.assertEqual(self.db.list_war_logs('#CCC'), [])

    async def test_sync_persists_cwl_rounds_and_skips_finished_on_resync(self):
        self.svc.set_auto_daily_sync(False, min_update_minutes=0)
        self.db.add_clan('#CCC')
        self.client.get_clan.return_value = {**CLAN, 'members': 0, 'memberList': [], 'isWarLogPublic': True}
        # Use the real get_cwl_wars implementation backed by mocked leaguegroup + league wars.
        self.client.get_cwl_wars = ClashApiClient.get_cwl_wars.__get__(self.client, ClashApiClient)
        league_group = {
            'season': '2026-12',
            'rounds': [
                {'warTags': ['#W1A', '#W1B']},
                {'warTags': ['#W2A', '#W2B']},
                {'warTags': ['#0', '#0']},
            ],
        }
        round_wars = {
            '#W1A': {
                'state': 'warEnded', 'teamSize': 15,
                'startTime': '20261202T100000.000Z', 'endTime': '20261203T100000.000Z',
                'clan': {'tag': '#OTHER1', 'name': 'Other 1', 'clanLevel': 10, 'attacks': 15, 'stars': 30, 'destructionPercentage': 80.0},
                'opponent': {'tag': '#OTHER2', 'name': 'Other 2', 'clanLevel': 11, 'attacks': 15, 'stars': 28, 'destructionPercentage': 75.0},
            },
            '#W1B': {
                'state': 'warEnded', 'teamSize': 15,
                'startTime': '20261202T100000.000Z', 'endTime': '20261203T100000.000Z',
                'clan': {'tag': '#OPP1', 'name': 'Enemy 1', 'clanLevel': 20, 'attacks': 15, 'stars': 36, 'destructionPercentage': 92.5},
                'opponent': {'tag': '#CCC', 'name': 'My Clan', 'clanLevel': 25, 'attacks': 15, 'stars': 40, 'destructionPercentage': 96.2},
            },
            '#W2A': {
                'state': 'inWar', 'teamSize': 15,
                'startTime': '20261203T100000.000Z', 'endTime': '20261204T100000.000Z',
                'clan': {'tag': '#CCC', 'name': 'My Clan', 'clanLevel': 25, 'attacks': 10, 'stars': 25, 'destructionPercentage': 62.0},
                'opponent': {'tag': '#OPP2', 'name': 'Enemy 2', 'clanLevel': 19, 'attacks': 12, 'stars': 30, 'destructionPercentage': 74.0},
            },
            '#W2B': {
                'state': 'inWar', 'teamSize': 15,
                'clan': {'tag': '#OTHER1', 'name': 'Other 1'}, 'opponent': {'tag': '#OTHER2', 'name': 'Other 2'},
            },
        }
        self.client.get_league_group = AsyncMock(return_value=league_group)
        self.client.get_league_war = AsyncMock(side_effect=lambda wt: round_wars[wt])

        await self.sync('clans')
        saved = self.db.list_cwl_wars('#CCC')
        self.assertEqual(len(saved), 2)
        # Round 1 had #CCC on the opponent side in API payload and must be swapped + marked win.
        self.assertEqual((saved[0]['war_tag'], saved[0]['season'], saved[0]['round_num']), ('#W1B', '2026-12', 1))
        self.assertEqual((saved[0]['clan_name'], saved[0]['opponent_name'], saved[0]['result']), ('My Clan', 'Enemy 1', 'win'))
        self.assertEqual((saved[0]['stars'], saved[0]['opponent_stars']), (40, 36))
        # Round 2 is still inWar, so result must remain empty until warEnded.
        self.assertEqual((saved[1]['war_tag'], saved[1]['round_num'], saved[1]['state'], saved[1]['result']), ('#W2A', 2, 'inWar', ''))

        # On resync, round 1 (#W1B already warEnded) should be skipped, while round 2 updates to warEnded + lose.
        self.client.get_league_war.reset_mock()
        round_wars['#W2A'] = {
            **round_wars['#W2A'], 'state': 'warEnded',
            'clan': {'tag': '#CCC', 'name': 'My Clan', 'clanLevel': 25, 'attacks': 15, 'stars': 38, 'destructionPercentage': 91.0},
            'opponent': {'tag': '#OPP2', 'name': 'Enemy 2', 'clanLevel': 19, 'attacks': 15, 'stars': 38, 'destructionPercentage': 93.4},
        }
        await self.sync('clans')
        fetched_tags = [call.args[0] for call in self.client.get_league_war.call_args_list]
        self.assertNotIn('#W1A', fetched_tags)
        self.assertNotIn('#W1B', fetched_tags)
        self.assertIn('#W2A', fetched_tags)
        updated = self.db.list_cwl_wars('#CCC')
        self.assertEqual((updated[1]['state'], updated[1]['result']), ('warEnded', 'lose'))

    async def test_timed_failure_does_not_loop_or_claim_success(self):
        self.db.add_player(GROUP, '#AAA')
        with patch('autoclash.search.service._local_minute', return_value=datetime(2026, 12, 29, 8)):
            self.svc.set_auto_daily_sync(True, '08:00')
            await self.svc.task
            self.assertEqual(self.svc.job['result'], 'failed')
            self.assertEqual(self.db.sync_logs()['logs'][0]['trigger'], 'timed')
            self.assertIsNone(self.svc.state()['last_sync_at'])
            self.assertFalse(self.svc.maybe_auto_daily_sync(scheduled=True))
            self.assertEqual(self.svc.state()['next_sync_at'], '2026-12-30 08:00')

    async def test_response_with_another_tag_is_not_applied(self):
        self.db.add_player(GROUP, '#AAA')
        self.db.add_player(GROUP, '#BBB')
        self.client.get_player.side_effect = [B, ClashApiError('offline')]
        job = await self.sync()
        self.assertEqual(job['result'], 'failed')
        self.assertEqual(len(job['errors']), 2)
        self.assertEqual(self.db.counts()['snapshots'], 0)

    async def test_cancelled_run_does_not_record_success(self):
        started = asyncio.Event()

        async def wait(tag):
            started.set()
            await asyncio.Event().wait()

        self.db.add_player(GROUP, '#AAA')
        self.client.get_player.side_effect = wait
        self.svc.start_sync('all')
        await asyncio.wait_for(started.wait(), 1)
        self.svc.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.svc.task
        self.assertEqual(self.svc.job['result'], 'cancelled')
        self.assertEqual(self.db.sync_logs(issues_only=True)['logs'][0]['result'], 'cancelled')
        self.assertIsNone(self.svc.state()['last_sync_at'])


class ClientTest(unittest.IsolatedAsyncioTestCase):
    def test_key_limit_never_revokes_by_name(self):
        auth = ClashAuth()
        keys = [{'id': i, 'name': 'AutoClash' if i else 'Created with coc.py'} for i in range(10)]
        with (
            patch('autoclash.search.auth._extract_ip_from_jwt', return_value='192.0.2.10'),
            patch.object(auth, '_portal_post', side_effect=[{'temporaryAPIToken': 'test'}, {'keys': keys}]) as post,
        ):
            with self.assertRaises(ClashAuthError):
                auth._login_developer_sync('test@example.org', 'test')
        self.assertEqual([call.args[1] for call in post.call_args_list], ['/login', '/apikey/list'])

    async def test_concurrent_identical_profile_requests_share_one_fetch(self):
        client = ClashApiClient()
        client._request = AsyncMock(return_value=A)
        await asyncio.gather(client.get_player('aaa'), client.get_player('#AAA'), client.get_players(['#AAA']))
        client._request.assert_awaited_once_with('GET', '/players/%23AAA')
        await asyncio.gather(client.get_clan('aaa'), client.get_clan('#AAA'))
        self.assertEqual(client._request.await_count, 2)
        await client.get_player('aaa')
        self.assertEqual(client._request.await_count, 3)

    async def test_batch_concurrency_is_bounded_and_order_is_stable(self):
        client = ClashApiClient()
        active = peak = 0

        async def fetch(tag):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01 if tag == '#AAA' else 0)
            active -= 1
            if tag == '#CCC':
                raise ClashApiError('offline')
            return {'tag': tag}

        client.get_player = fetch
        rows, errors = await client.get_players(['#AAA', '#BBB', '#CCC', '#DDD'], concurrency=2)
        self.assertEqual(peak, 2)
        self.assertEqual([r['tag'] for r in rows], ['#AAA', '#BBB', '#DDD'])
        self.assertEqual(errors, [{'tag': '#CCC', 'error': 'offline'}])

    async def test_cwl_network_errors_are_reported(self):
        client = ClashApiClient()
        client._request = AsyncMock(return_value={'state': 'notInWar'})
        client.get_league_group = AsyncMock(side_effect=ClashApiError('offline'))
        wars, errors = await client.get_current_wars(['#CCC'])
        self.assertEqual(wars, [])
        self.assertEqual(errors, [{'tag': '#CCC', 'error': 'offline'}])
        client.get_league_group.side_effect = ClashNotFoundError('no league')
        wars, errors = await client.get_current_wars(['#CCC'])
        self.assertEqual((wars[0]['state'], errors), ('notInWar', []))
        client.get_league_group = AsyncMock(return_value={'rounds': [{'warTags': ['#XYZ']}]})
        client.get_league_war = AsyncMock(side_effect=ClashApiError('offline'))
        wars, errors = await client.get_current_wars(['#CCC'])
        self.assertEqual(errors, [{'tag': '#CCC', 'error': 'offline'}])
