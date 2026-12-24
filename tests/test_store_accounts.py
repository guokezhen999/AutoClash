import unittest
from unittest.mock import Mock

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from autoclash.cli.workflows.store_accounts import connection_page


class ConnectionPageTest(unittest.TestCase):
    def test_blank_tab(self):
        page = Mock(url='about:blank')
        self.assertIs(connection_page(Mock(pages=[page])), page)

    def test_delayed_page(self):
        page = Mock(url='about:blank')
        context = Mock(pages=[])
        context.wait_for_event.side_effect = lambda *a, **kw: context.pages.append(page)
        self.assertIs(connection_page(context), page)
        context.wait_for_event.assert_called_once_with('page', timeout=5000)

    def test_no_page(self):
        context = Mock(pages=[])
        context.wait_for_event.side_effect = PlaywrightTimeoutError('test')
        with self.assertRaisesRegex(ValueError, '没有返回页面'):
            connection_page(context)

    def test_wait_for_extension(self):
        page = Mock(url='chrome-extension://mmlmfjhmonkocbjadbfplnigmagldckm/connect.html?test=1')
        page.wait_for_url.side_effect = lambda *a, **kw: setattr(page, 'url', 'about:blank')
        self.assertIs(connection_page(Mock(pages=[page])), page)

    def test_existing_or_multiple_tabs_are_left_alone(self):
        existing = Mock(url='https://accounts.supercell.com/')
        for pages in ([existing], [Mock(url='about:blank'), existing]):
            with self.subTest(count=len(pages)), self.assertRaisesRegex(ValueError, 'Nothing selected'):
                connection_page(Mock(pages=pages))
            for page in pages:
                self.assertEqual(page.method_calls, [])


if __name__ == '__main__':
    unittest.main()
