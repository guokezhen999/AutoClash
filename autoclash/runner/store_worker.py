"""Browser worker for the local console. One extension session per batch."""

import json
import sys

from playwright.sync_api import Error

from autoclash.workflows.store_accounts import extension_token, read_accounts, store_window
from autoclash.workflows.store_reward import claim_account_rewards


def send(event, **data):
    print(json.dumps(dict(event=event, **data), ensure_ascii=False), flush=True)


def claim(page, account):
    def update(message):
        send('progress', message=message)

    outcome = claim_account_rewards(
        page, account['email'], progress=update,
        on_redeemed=lambda item: send('item', item=item),
    )
    send('finish', status='claimed' if outcome['pending'] else 'empty', message='')


def _format_error(exc):
    if isinstance(exc, ValueError):
        return str(exc)
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return f'页面未就绪或连接中断（{lines[0][:160]}）' if lines else '页面未就绪或连接中断，请核对商城状态。'


def run(job):
    token = extension_token(manual=False, prompt=False)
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
                send('finish', status='failed', message=_format_error(exc))
                if page.is_closed():
                    break


if __name__ == '__main__':
    try:
        run(json.loads(sys.stdin.readline()))
    except (Error, ValueError) as exc:
        send('error', message=str(exc) if isinstance(exc, ValueError) else '未能读取账号，请检查网络与 Chrome 登录状态。')
        sys.exit(1)
