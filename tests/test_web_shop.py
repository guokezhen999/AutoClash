import asyncio
import json
import os
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from autoclash.web import app as web_app
from autoclash.web.schemas import ShopToken
from autoclash.web.shop import Shop
from autoclash.web.store import Conflict


class ShopTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.token_path = Path(self.tmpdir.name) / 'playwright_extension_token'
        self.shop = Shop(self.db, token_path=self.token_path)
        self.accounts = [{'email': 'a@example.org', 'name': '同名'},
                         {'email': 'b@example.org', 'name': '同名'}]
        self.shop.save_accounts(self.accounts)

    async def start_claim(self, ids):
        # No real subprocess or browser will start in these database tests.
        with patch('autoclash.web.shop._store_ready', return_value=True), patch.object(self.shop, '_run') as run:
            self.shop.start(ids)
            with self.assertRaises(Conflict):
                self.shop.start()
            await self.shop.task
            self.shop.task = None
            return run.call_args.args[0]

    async def _run_env(self):
        proc = AsyncMock()
        proc.returncode = 0
        proc.stdin = AsyncMock()
        proc.stdin.write = lambda *a, **kw: None
        proc.stdin.drain = AsyncMock()
        proc.stdin.close = lambda: None
        proc.stdout = AsyncMock()
        proc.stdout.readline = AsyncMock(side_effect=[
            (json.dumps({'event': 'accounts', 'accounts': self.accounts}) + '\n').encode(),
            b'',
        ])
        proc.wait = AsyncMock(return_value=0)
        self.shop.job = dict(kind='scan', total=0, done=0, failed=0, claimed=0, empty=0,
                             message='', error=False, current=None)
        self.shop.ids = {}
        with patch('autoclash.web.shop.asyncio.create_subprocess_exec', AsyncMock(return_value=proc)) as spawn:
            await self.shop._run({'kind': 'scan', 'accounts': []})
            return spawn.call_args.kwargs['env']

    async def test_selected_only_and_rename(self):
        job = await self.start_claim([2])
        self.assertEqual([r['email'] for r in job['accounts']], ['b@example.org'])
        self.shop._event(dict(event='start', id=2))
        for item in ['100颗宝石', '1瓶资源药水']:
            self.shop._event(dict(event='item', item=item))
        self.shop._event(dict(event='finish', status='claimed', message=''))
        self.shop.save_accounts([dict(self.accounts[1], name='新昵称')])
        reopened = Shop(self.db, token_path=self.token_path)
        self.assertEqual(reopened.accounts()[0]['id'], 2)
        self.assertEqual(reopened.history(1, 1)['total'], 0)
        history = reopened.history(2, 1)
        self.assertEqual(history['rows'][0]['items'], ['100颗宝石', '1瓶资源药水'])
        self.assertEqual(history['rows'][0]['name'], '同名')
        self.assertEqual(history['rows'][0]['status'], 'claimed')

    async def test_failed_confirmation_and_restart(self):
        await self.start_claim([1, 2])
        self.shop._event(dict(event='start', id=1))
        self.shop._event(dict(event='item', item='100颗宝石'))
        self.shop._event(dict(event='finish', status='failed', message='未完成复核'))
        reopened = Shop(self.db, token_path=self.token_path)
        a, b = reopened.accounts()
        self.assertEqual((a['status'], a['items']), ('partial', ['100颗宝石']))
        self.assertEqual(b['status'], 'interrupted')

    async def test_reject_stale_or_duplicate(self):
        self.shop.save_accounts(self.accounts[:1])
        with patch('autoclash.web.shop._store_ready', return_value=True):
            for ids in ([], [1, 1], [1, 2], [999]):
                with self.assertRaises(Conflict):
                    self.shop.start(ids)
        self.assertEqual(self.shop.history(None, 1)['total'], 0)
        with self.assertRaises(ValueError):
            self.shop.save_accounts([])
        self.assertEqual(len(self.shop.accounts()), 1)

    def test_token_default_unbound(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PLAYWRIGHT_MCP_EXTENSION_TOKEN', None)
            state = self.shop.state()
            self.assertTrue(state['manual'])
            self.assertEqual(state['token_source'], 'none')
            self.assertFalse(state['token_bound'])
            self.assertEqual(state['token_hint'], '')

    def test_token_bind_normalize_persist_and_mask(self):
        cases = [
            ('raw-secret-1234', 'raw-secret-1234', '••••1234'),
            ('PLAYWRIGHT_MCP_EXTENSION_TOKEN=mid-secret-5678', 'mid-secret-5678', '••••5678'),
            ('export PLAYWRIGHT_MCP_EXTENSION_TOKEN="env-secret-9012"', 'env-secret-9012', '••••9012'),
            ("export PLAYWRIGHT_MCP_EXTENSION_TOKEN='short'", 'short', '••••'),
        ]
        for raw, expected, hint in cases:
            with self.subTest(raw=raw):
                state = self.shop.set_token(raw)
                self.assertFalse(state['manual'])
                self.assertEqual(state['token_source'], 'saved')
                self.assertTrue(state['token_bound'])
                self.assertEqual(state['token_hint'], hint)
                self.assertNotIn(expected, json.dumps(state))
                mode = stat.S_IMODE(self.token_path.stat().st_mode)
                self.assertEqual(mode, 0o600)
                self.assertEqual(self.token_path.read_text(encoding='utf-8').strip(), expected)
                reloaded = Shop(self.db, token_path=self.token_path)
                self.assertEqual(reloaded.state()['token_source'], 'saved')
                self.assertEqual(reloaded.state()['token_hint'], hint)

    def test_token_rejects_invalid(self):
        for bad in ('', '   ', 'has space', 'line1\nline2', 'x' * 513):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.shop.set_token(bad)
        self.assertFalse(self.token_path.exists())

    async def test_token_precedence_and_subprocess_env(self):
        with patch.dict(os.environ, {'PLAYWRIGHT_MCP_EXTENSION_TOKEN': 'env-token-1111'}):
            state = self.shop.state()
            self.assertFalse(state['manual'])
            self.assertEqual(state['token_source'], 'env')
            self.assertFalse(state['token_bound'])
            self.assertEqual(state['token_hint'], '••••1111')
            self.assertEqual((await self._run_env())['PLAYWRIGHT_MCP_EXTENSION_TOKEN'], 'env-token-1111')

            saved_state = self.shop.set_token('saved-token-2222')
            self.assertEqual(saved_state['token_source'], 'saved')
            self.assertTrue(saved_state['token_bound'])
            self.assertEqual(saved_state['token_hint'], '••••2222')
            self.assertEqual((await self._run_env())['PLAYWRIGHT_MCP_EXTENSION_TOKEN'], 'saved-token-2222')

            cleared = self.shop.clear_token()
            self.assertFalse(self.token_path.exists())
            self.assertEqual(cleared['token_source'], 'env')
            self.assertFalse(cleared['token_bound'])
            self.assertEqual(cleared['token_hint'], '••••1111')
            self.assertEqual((await self._run_env())['PLAYWRIGHT_MCP_EXTENSION_TOKEN'], 'env-token-1111')

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PLAYWRIGHT_MCP_EXTENSION_TOKEN', None)
            state = self.shop.clear_token()
            self.assertTrue(state['manual'])
            self.assertEqual(state['token_source'], 'none')
            self.assertNotIn('PLAYWRIGHT_MCP_EXTENSION_TOKEN', await self._run_env())

    def test_token_conflict_while_busy(self):
        self.shop.task = object()
        try:
            with self.assertRaises(Conflict):
                self.shop.set_token('busy-token-1234')
            with self.assertRaises(Conflict):
                self.shop.clear_token()
        finally:
            self.shop.task = None

    async def test_token_routes_and_schema(self):
        with self.assertRaises(ValidationError):
            ShopToken(token='')
        with self.assertRaises(ValidationError):
            ShopToken(token='x' * 1025)
        with patch.object(web_app.app.state, 'shop', self.shop, create=True), \
                patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PLAYWRIGHT_MCP_EXTENSION_TOKEN', None)
            res = await web_app.shop_set_token(ShopToken(token='route-token-9999'))
            self.assertEqual(res['token_source'], 'saved')
            self.assertEqual(res['token_hint'], '••••9999')
            with self.assertRaises(HTTPException) as ctx:
                await web_app.shop_set_token(ShopToken(token='bad token'))
            self.assertEqual(ctx.exception.status_code, 422)
            cleared = await web_app.shop_clear_token()
            self.assertEqual(cleared['token_source'], 'none')
            self.assertTrue(cleared['manual'])
