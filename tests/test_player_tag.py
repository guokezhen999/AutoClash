import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from autoclash.device.adb_device import AdbDevice
from autoclash.vision import account as vision
from autoclash.web.schemas import AccountsReplace
from autoclash.web.store import Store
from autoclash.workflows import account as workflow


class PlayerTagTests(unittest.TestCase):
    def test_device_only_accepts_player_tags(self):
        with AdbDevice('test-device') as device, patch.object(device._touch, 'send') as send:
            for reply in ('CLIP 12 #Q2L9Y', 'CLIP 12 Q2L9Y'):
                send.return_value = reply
                self.assertEqual(device.clipboard_tag(), (12, '#Q2L9Y'))
                send.assert_called_with('clipboard-tag')
            send.return_value = 'CLIP 13 -'
            self.assertEqual(device.clipboard_tag(), (13, None))
            send.return_value = 'CLIP 14 invalid'
            with self.assertRaisesRegex(ValueError, '剪贴板'):
                device.clipboard_tag()

    @staticmethod
    def _panel(name, x, y):
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        for icon, cx, cy in [('close', 1399, 72), (name, x, y)]:
            image = vision._template(icon)
            h, w = image.shape[:2]
            left, top = cx - w // 2, cy - h // 2
            frame[top:top + h, left:left + w] = image
        return frame

    def _copy(self, device):
        device.screenshot.side_effect = [
            self._panel('share', 636, 249), self._panel('copy', 791, 257),
        ]
        screens = [(None, dict(state='HOME', target=(84, 100))), (None, dict(state='SETTINGS'))]
        with patch.object(workflow, '_wait', side_effect=screens), patch.object(workflow, '_close') as close, \
                patch.object(workflow, 'sleep_jitter'):
            tag = workflow.read_player_tag(device)
            close.assert_called_once()
            return tag

    def test_copy_from_settings_waits_for_new_clip_even_if_same_tag(self):
        device = Mock()
        device.clipboard_tag.side_effect = [(5, '#Q2L9Y'), (5, '#Q2L9Y'), (6, '#Q2L9Y')]
        self.assertEqual(self._copy(device), '#Q2L9Y')
        self.assertEqual(device.clipboard_tag.call_count, 3)
        self.assertEqual([c.args for c in device.tap.call_args_list],
                         [(84, 100), (269, 78), (636, 249), (791, 257)])

    def test_stale_clipboard_is_not_attributed_to_next_player(self):
        device = Mock()
        device.clipboard_tag.return_value = (5, '#Q2L9Y')
        with self.assertRaisesRegex(ValueError, '未读到新的玩家标签'):
            self._copy(device)

    def test_failed_and_duplicate_tags_do_not_replace_other_results(self):
        cards = [dict(name=n, village=n) for n in 'ABCD']
        device = Mock()
        with patch.object(workflow, '_run', return_value=dict(state='DONE', accounts=cards)), \
                patch.object(workflow, 'home_village', side_effect=['A', 'B', 'C', 'D', 'A']), \
                patch.object(workflow, 'switch_account', return_value=dict(state='SUBMITTED', frame=None)) as switch, \
                patch.object(workflow, 'read_player_tag', side_effect=['#Q2L9Y', ValueError(), '#Q2L9Y', '#PG8YR']), \
                patch.object(workflow, 'recover_home', return_value=True) as recover, \
                self.assertLogs(workflow.logger, level='WARNING'):
            result = workflow.detect_accounts(device)
        self.assertEqual(result['state'], 'PARTIAL')
        self.assertNotIn('list_incomplete', result)
        self.assertEqual([c.args[1] for c in switch.call_args_list], list('BCDA'))
        self.assertEqual(recover.call_count, 2)
        self.assertEqual([(a['name'], a.get('tag')) for a in result['accounts']],
                         [('A', '#PG8YR'), ('B', '#Q2L9Y'), ('C', None), ('D', None)])

    def test_unconfirmed_home_stops_switching_and_keeps_account_list(self):
        cards = [dict(name='A', village='A'), dict(name='B', village='B')]
        with patch.object(workflow, '_run', return_value=dict(state='PARTIAL', accounts=cards)), \
                patch.object(workflow, 'home_village', return_value='A'), \
                patch.object(workflow, 'switch_account', return_value=dict(state='SUBMITTED', frame=None)) as switch, \
                patch.object(workflow, 'read_player_tag') as read, \
                patch.object(workflow, 'recover_home', return_value=False), \
                self.assertLogs(workflow.logger, level='WARNING'):
            result = workflow.detect_accounts(Mock())
        switch.assert_called_once()
        read.assert_not_called()
        self.assertTrue(result['list_incomplete'])
        self.assertFalse(result['home_recovered'])
        self.assertEqual(result['accounts'], cards)


class PlayerTagStoreTests(unittest.TestCase):
    def test_scan_migration_rescan_edit_and_device_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.sqlite3'
            old = Store(path)
            old.devices({s: dict(model='test', state='device') for s in ('src', 'dst')})
            old.db.execute('ALTER TABLE accounts DROP COLUMN tag')
            old.db.close()
            store = Store(path)
            self.addCleanup(store.db.close)
            for state, card, expected in [
                ('DONE', dict(name='A', tag='#PG8YR'), '#PG8YR'),
                ('PARTIAL', dict(name='A'), '#PG8YR'),
                ('DONE', dict(name='A', tag='#Q2L9Y'), '#Q2L9Y'),
            ]:
                job = store.create('src', None)
                store.finish(job['run_id'], state.lower(), 'scan', dict(state=state, accounts=[card]))
                data = store.accounts('src')
                self.assertEqual(data['accounts'][0]['tag'], expected)
            edited = store.replace_accounts('src', AccountsReplace(
                config_version=data['config_version'],
                accounts=[dict(id=data['accounts'][0]['id'], name='A', village='new')],
            ))
            self.assertEqual(edited['accounts'][0]['tag'], '#Q2L9Y')
            store.migrate('src', 'dst')
            self.assertEqual(store.accounts('dst')['accounts'][0]['tag'], '#Q2L9Y')
