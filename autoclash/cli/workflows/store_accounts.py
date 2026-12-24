"""通过 Playwright 扩展在独立 Chrome 窗口列出 Supercell 商城可选账号（不切换账号）。
.venv/bin/python -m autoclash.cli.workflows.store_accounts [--manual] [--show-email] [--json]
"""

import argparse
import getpass
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import Error, TimeoutError as PlaywrightTimeoutError, sync_playwright


ACCOUNTS_URL = 'https://accounts.supercell.com/'
EMAIL = re.compile(r'\S+@\S+\s*$')
MANUAL_HINT = ('请在新窗口中保持所有标签页和标签组未勾选，'
               '确认底部显示 “Nothing selected”，直接点 Allow。')


def connection_page(context):
    # The extension reuses its own connection tab only when nothing is selected.
    # Never use new_page() here: it can open in the user's last focused window.
    if not context.pages:
        try:
            context.wait_for_event('page', timeout=5000)
        except PlaywrightTimeoutError:
            raise ValueError('扩展已连接，但 5 秒内没有返回页面。' + MANUAL_HINT) from None
    pages = context.pages
    if len(pages) != 1:
        raise ValueError(f'扩展返回了 {len(pages)} 个页面，未操作任何页面。' + MANUAL_HINT)
    page = pages[0]
    if not page.url or page.url.startswith('chrome-extension://mmlmfjhmonkocbjadbfplnigmagldckm/connect.html'):
        try:
            page.wait_for_url('about:blank', timeout=5000)
        except PlaywrightTimeoutError:
            raise ValueError('扩展连接页未切换到空白页。' + MANUAL_HINT) from None
    if page.url != 'about:blank' or len(context.pages) != 1:
        raise ValueError('扩展返回的不是单独的空白页，未操作已有标签页。' + MANUAL_HINT)
    return page


def read_accounts(page):
    page.goto(ACCOUNTS_URL, wait_until='domcontentloaded', timeout=30000)
    # Each saved account is a button with a display name and an email. The other
    # buttons (add, cancel, log out) have no email, regardless of UI language.
    buttons = page.get_by_role('main').get_by_role('button')
    rows = buttons.filter(has_text='@')
    rows.first.wait_for(state='visible', timeout=15000)
    if urlsplit(page.url).hostname != 'accounts.supercell.com':
        raise ValueError('账号页已跳转，停止读取。')
    # Include rows below the fold and check for additional rows loaded on scroll.
    for _ in range(30):
        before = rows.all_inner_texts()
        rows.last.scroll_into_view_if_needed(timeout=5000)
        page.wait_for_timeout(500)
        if not before or before != rows.all_inner_texts():
            continue
        accounts = []
        for text in before:
            match = EMAIL.search(text)
            if not match or not text[:match.start()].strip():
                raise ValueError('账号行格式无法识别，已停止以免遗漏。')
            accounts.append({'name': text[:match.start()].strip(), 'email': match.group().strip()})
        return accounts
    raise ValueError('账号列表未稳定，无法确认完整结果。')


@contextmanager
def store_window(token):
    launcher = Path(__file__).resolve().parents[1] / 'tools' / 'chrome_new_window.sh'
    if not os.access(launcher, os.X_OK):
        raise ValueError('无法执行 Chrome 新窗口启动脚本，请检查文件权限。')
    endpoint = 'extension://chrome?' + urlencode({'executablePath': str(launcher)})
    headers = {
        'x-playwright-extension-background': 'true',
        'x-playwright-extension-tab-group': 'false',
        'x-playwright-extension-client-name': 'AutoClash CLI',
        'x-playwright-extension-close-tabs-on-disconnect': 'false',
    }
    if token:
        headers['x-playwright-extension-token'] = token
    else:
        print(MANUAL_HINT, file=sys.stderr, flush=True)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(
                endpoint, headers=headers, no_defaults=True,
                timeout=30000 if token else 120000,
            )
        except Error:
            raise ValueError('连接失败，请检查 Chrome 默认个人资料中的 Playwright 扩展和令牌。') from None
        page = connection_page(browser.contexts[0])
        try:
            yield page
        finally:
            if not page.is_closed() and (page.url == 'about:blank' or urlsplit(page.url).hostname in
                                         {'accounts.supercell.com', 'store.supercell.com'}):
                page.close()


def list_accounts(token):
    with store_window(token) as page:
        return read_accounts(page)


def extension_token(manual):
    token = os.environ.pop('PLAYWRIGHT_MCP_EXTENSION_TOKEN', '').strip()
    if manual:
        return ''
    if not token and sys.stdin.isatty():
        token = getpass.getpass('Playwright 扩展令牌（回车改用浏览器手动授权）: ').strip()
    return token


def main():
    parser = argparse.ArgumentParser(description='在独立 Chrome 窗口中列出 Supercell 商城可选的账号，不切换账号')
    parser.add_argument('--manual', action='store_true', help='直接打开扩展授权页，跳过令牌提示')
    parser.add_argument('--json', action='store_true', help='输出 JSON 数组')
    parser.add_argument('--show-email', action='store_true', help='同时输出账号页显示的邮箱')
    args = parser.parse_args()
    try:
        accounts = list_accounts(extension_token(args.manual))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Error:
        print('未能读取账号列表，请检查网络和账号选择页是否可用。', file=sys.stderr)
        return 1
    if not args.show_email:
        accounts = [{'name': row['name']} for row in accounts]
    if args.json:
        print(json.dumps(accounts, ensure_ascii=False))
    else:
        print(f'当前 Chrome 中有 {len(accounts)} 个可选账号')
        for i, row in enumerate(accounts, 1):
            print(f"{i}. {row['name']}" + (f"  {row['email']}" if args.show_email else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
