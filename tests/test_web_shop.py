import sqlite3
import unittest
from unittest.mock import patch

from autoclash.web.shop import Shop
from autoclash.web.store import Conflict


class ShopTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.shop = Shop(self.db)
        self.accounts = [{'email': 'a@example.org', 'name': '同名'},
                         {'email': 'b@example.org', 'name': '同名'}]
        self.shop.save_accounts(self.accounts)

    async def start_claim(self, ids):
        # No real subprocess or browser will start in these database tests.
        with patch('autoclash.web.shop.PYTHON') as runtime, patch.object(self.shop, '_run') as run:
            runtime.is_file.return_value = True
            self.shop.start(ids)
            with self.assertRaises(Conflict):
                self.shop.start()
            await self.shop.task
            self.shop.task = None
            return run.call_args.args[0]

    async def test_selected_only_and_rename(self):
        job = await self.start_claim([2])
        self.assertEqual([r['email'] for r in job['accounts']], ['b@example.org'])
        self.shop._event(dict(event='start', id=2))
        for item in ['100颗宝石', '1瓶资源药水']:
            self.shop._event(dict(event='item', item=item))
        self.shop._event(dict(event='finish', status='claimed', message=''))
        self.shop.save_accounts([dict(self.accounts[1], name='新昵称')])
        reopened = Shop(self.db)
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
        reopened = Shop(self.db)
        a, b = reopened.accounts()
        self.assertEqual((a['status'], a['items']), ('partial', ['100颗宝石']))
        self.assertEqual(b['status'], 'interrupted')

    async def test_reject_stale_or_duplicate(self):
        self.shop.save_accounts(self.accounts[:1])
        with patch('autoclash.web.shop.PYTHON') as runtime:
            runtime.is_file.return_value = True
            for ids in ([], [1, 1], [1, 2], [999]):
                with self.assertRaises(Conflict):
                    self.shop.start(ids)
        self.assertEqual(self.shop.history(None, 1)['total'], 0)
        with self.assertRaises(ValueError):
            self.shop.save_accounts([])
        self.assertEqual(len(self.shop.accounts()), 1)
