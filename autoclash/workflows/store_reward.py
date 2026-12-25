"""Read and claim only unlocked rewards in the Chinese Clash of Clans Store."""

import re
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect

STORE_URL = 'https://store.supercell.com/zh-cn/clashofclans'


def button(root, name):
    return root.get_by_role('button', name=name, exact=True)


def check_store(page):
    url = urlsplit(page.url)
    if (url.scheme, url.netloc, url.path.rstrip('/')) != ('https', 'store.supercell.com', '/zh-cn/clashofclans'):
        raise ValueError('当前页面不是部落冲突商城，停止操作。')


def reward_dialog(page):
    return page.get_by_role('dialog', name='奖励之路', exact=True)


def available_rewards(page):
    check_store(page)
    dialog = reward_dialog(page)
    dialog.wait_for(state='visible', timeout=10000)
    actions = button(dialog, '领取')
    names = []
    for action in actions.all():
        # A card contains exactly the item, its unlocked status and its action.
        lines = action.locator('xpath=../..').inner_text().strip().splitlines()
        if (len(lines) != 3 or lines[1:] != ['可领取', '领取'] or
                not re.fullmatch(r'[0-9][0-9 ,]*[\u4e00-\u9fffA-Za-z]+', lines[0])):
            raise ValueError('奖励卡片内容未能识别，未点击。')
        names.append(lines[0])
    if len(names) != dialog.get_by_text('可领取', exact=True).count():
        raise ValueError('可领取标记与按钮数量不一致，请检查奖励列表。')
    return names


def click_reward(page, name):
    check_store(page)
    dialog = reward_dialog(page)
    card = button(dialog, '领取').locator('xpath=../..').filter(
        has_text=re.compile(r'^' + re.escape(name) + r'\s*可领取\s*领取$'))
    action = button(card, '领取').first
    action.scroll_into_view_if_needed(timeout=5000)
    if action.locator('xpath=../..').inner_text().strip().splitlines() != [name, '可领取', '领取']:
        raise ValueError('奖励状态已改变，已停止。')
    action.click(timeout=5000)


def select_account(accounts, identifier):
    identifier = identifier.strip()
    if '@' in identifier:
        matches = [a for a in accounts if a['email'].casefold() == identifier.casefold()]
    else:
        matches = [a for a in accounts if a['name'] == identifier]
    if not matches:
        raise ValueError('未找到指定账号，请先用 store_accounts 核对完整昵称或邮箱。')
    if len(matches) > 1:
        raise ValueError('有多个账号匹配，请用唯一的完整邮箱指定账号。')
    return matches[0]


def sign_in(page, account):
    if urlsplit(page.url).hostname != 'accounts.supercell.com':
        raise ValueError('没有停留在 Supercell ID 账号列表。')
    name, email = account['name'], account['email']
    # Bind both fields to the locator so a reordering cannot switch the target.
    pattern = re.compile(r'^\s*' + re.escape(name) + r'\s*' + re.escape(email) + r'\s*$')
    row = page.get_by_role('main').get_by_role('button').filter(has_text=pattern)
    row.scroll_into_view_if_needed(timeout=8000)
    if row.inner_text().strip().splitlines() != [name, email]:
        raise ValueError('账号列表已变化，取消切换。')
    row.click(timeout=8000)
    # Wait through the OAuth callback before navigating to the Chinese store.
    try:
        page.wait_for_url(lambda url: urlsplit(url).netloc == 'store.supercell.com'
                          and not urlsplit(url).path.startswith('/oauth/'),
                          wait_until='domcontentloaded', timeout=30000)
    except PlaywrightTimeoutError:
        raise ValueError('点击账号后未完成商城跳转，请检查是否需要重新登录。') from None


def open_rewards(page, email):
    if page.url == STORE_URL:
        page.reload(wait_until='domcontentloaded', timeout=30000)
    else:
        page.goto(STORE_URL, wait_until='domcontentloaded', timeout=30000)
    check_store(page)
    try:
        button(page, '打开购物袋').wait_for(state='attached', timeout=20000)
    except PlaywrightTimeoutError:
        raise ValueError('商城未加载账号信息，请检查登录状态。') from None
    page.evaluate('window.scrollTo(0, 0)')
    button(page, '打开主菜单').click(timeout=10000)
    identity = page.get_by_role('link', name=re.compile(r'^当前登录账号为'))
    identity.wait_for(state='visible', timeout=10000)
    if identity.inner_text().strip().casefold().split() != ['当前登录账号为', email.casefold()]:
        raise ValueError('商城当前登录邮箱与指定账号不一致，已停止。')
    button(page, '关闭主菜单').click()
    identity.wait_for(state='hidden')
    page.evaluate('window.scrollBy(0, window.innerHeight * 1.3)')
    toggle = button(page, '奖励之路')
    toggle.wait_for(state='visible', timeout=15000)
    footer = toggle.locator('xpath=ancestor::aside[1]').inner_text()
    count = re.search(r'(\d+)\s*份奖励待领取', footer)
    toggle.click(timeout=10000)
    dialog = reward_dialog(page)
    dialog.get_by_text('剩余时间', exact=True).wait_for(state='visible', timeout=12000)
    pending = available_rewards(page)
    if count and int(count[1]) != len(pending):
        raise ValueError('奖励栏数量和可领取卡片不一致，已停止。')
    return pending


def redeemed(page, name):
    # One reward type can appear several times along the same track.
    return reward_dialog(page).get_by_text('已兑换', exact=True).locator('..').filter(
        has_text=re.compile(r'^\s*' + re.escape(name) + r'\s*已兑换\s*$'))


def claim_all(page, email, pending, progress, *, on_redeemed=None):
    before = {name: redeemed(page, name).count() for name in set(pending)}
    confirmed = []
    for index, name in enumerate(pending):
        if available_rewards(page) != pending[index:]:
            raise ValueError('可领取列表已变化，停止继续领取。')
        progress(f'正在领取 {name}')
        expected = before[name] + confirmed.count(name) + 1
        click_reward(page, name)
        try:
            expect(redeemed(page, name)).to_have_count(expected, timeout=15000)
        except AssertionError:
            raise ValueError(f'{name} 已提交，但未确认“已兑换”。请先用 --preview 核对，不会自动重试。') from None
        confirmed.append(name)
        if on_redeemed:
            on_redeemed(name)
        progress(f'商城显示已兑换 {name}')
    if confirmed:
        remaining = open_rewards(page, email)
        for name, count in before.items():
            if redeemed(page, name).count() < count + confirmed.count(name):
                raise ValueError(f'刷新后无法复核 {name}，请手动检查。')
        if remaining:
            raise ValueError('原有奖励已经兑换，但刷新后还有待领取项，请重新预览。')
    return confirmed


def claim_account_rewards(page, identifier, *, progress=None, preview=False, on_redeemed=None):
    from autoclash.workflows.store_accounts import read_accounts

    update = progress or (lambda _message: None)
    update('正在查找账号')
    account = select_account(read_accounts(page), identifier)
    update(f"正在切换账号：{account['name']}")
    sign_in(page, account)
    update('正在核对商城邮箱和奖励')
    pending = open_rewards(page, account['email'])
    claimed = [] if preview else claim_all(page, account['email'], pending, update, on_redeemed=on_redeemed)
    return {'account': account, 'pending': pending, 'claimed': claimed}
