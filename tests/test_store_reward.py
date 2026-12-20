import unittest
from unittest.mock import Mock, patch

from autoclash.workflows import store_reward as reward


class StoreRewardTest(unittest.TestCase):
    def test_select_exact_account(self):
        rows = [{'name': 'One', 'email': 'one@example.org'},
                {'name': 'One', 'email': 'two@example.org'}]
        self.assertEqual(reward.select_account(rows, 'TWO@example.org'), rows[1])
        for query in ['One', 'On', 'one@exam']:
            with self.assertRaises(ValueError):
                reward.select_account(rows, query)

    def test_does_not_click_another_store(self):
        with self.assertRaises(ValueError):
            reward.click_reward(Mock(url='https://store.supercell.com/zh-cn/brawlstars'), '1瓶资源药水')

    @patch.object(reward, 'click_reward')
    def test_empty(self, click):
        self.assertEqual(reward.claim_all(Mock(), 'a@example.org', [], Mock()), [])
        click.assert_not_called()

    @patch.object(reward, 'open_rewards', return_value=[])
    @patch.object(reward, 'expect')
    @patch.object(reward, 'redeemed')
    @patch.object(reward, 'click_reward')
    @patch.object(reward, 'available_rewards')
    def test_confirm_each_and_verify_after_refresh(self, available, click, redeemed, expect, refresh):
        items = ['100颗宝石', '1瓶资源药水']
        available.side_effect = [items, items[1:]]
        redeemed.return_value.count.side_effect = [0, 0, 1, 1]
        page = Mock()
        self.assertEqual(reward.claim_all(page, 'a@example.org', items, Mock()), items)
        self.assertEqual([call.args[1] for call in click.call_args_list], items)
        self.assertEqual(expect.return_value.to_have_count.call_count, 2)
        refresh.assert_called_once_with(page, 'a@example.org')

    @patch.object(reward, 'expect')
    @patch.object(reward, 'redeemed')
    @patch.object(reward, 'click_reward')
    @patch.object(reward, 'available_rewards')
    def test_uncertain_result_stops_without_retry(self, available, click, redeemed, expect):
        items = ['100颗宝石', '1瓶资源药水']
        available.return_value = items
        redeemed.return_value.count.return_value = 0
        expect.return_value.to_have_count.side_effect = AssertionError()
        with self.assertRaisesRegex(ValueError, '未确认'):
            reward.claim_all(Mock(), 'a@example.org', items, Mock())
        self.assertEqual(click.call_count, 1)
