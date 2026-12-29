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
