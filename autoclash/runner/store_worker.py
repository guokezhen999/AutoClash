"""Browser worker for the local console. One extension session per batch."""

import json
import sys

from playwright.sync_api import Error

from autoclash.cli.workflows.store_accounts import extension_token, read_accounts, store_window
from autoclash.workflows.store_reward import claim_all, open_rewards, select_account, sign_in


def send(event, **data):
    print(json.dumps(dict(event=event, **data), ensure_ascii=False), flush=True)


def claim(page, account):
    def update(message):
        send('progress', message=message)

    update('正在查找账号')
    current = select_account(read_accounts(page), account['email'])
    update('正在切换账号')
    sign_in(page, current)
    update('正在核对商城邮箱和奖励')
    pending = open_rewards(page, current['email'])
    claim_all(page, current['email'], pending, update,
              on_redeemed=lambda item: send('item', item=item))
    send('finish', status='claimed' if pending else 'empty', message='')


def run(job):
    token = extension_token(False)
    with store_window(token) as page:
        page.set_default_timeout(10000)
        if job['kind'] == 'scan':
            send('progress', message='正在读取 Chrome 中的商城账号')
            send('accounts', accounts=read_accounts(page))
            return
        for account in job['accounts']:
            send('start', id=account['id'])
            try:
                claim(page, account)
            except (Error, ValueError) as exc:
                message = str(exc) if isinstance(exc, ValueError) else '页面未就绪或连接中断，请核对商城状态。'
                send('finish', status='failed', message=message)
                if page.is_closed():
                    break


if __name__ == '__main__':
    try:
        run(json.loads(sys.stdin.readline()))
    except (Error, ValueError) as exc:
        send('error', message=str(exc) if isinstance(exc, ValueError) else '未能读取账号，请检查网络与 Chrome 登录状态。')
        sys.exit(1)
