"""切换到指定 Supercell 商城账号，并预览或领取「奖励之路」全部待领奖励。
.venv/bin/python -m autoclash.cli.workflows.store_reward <昵称或邮箱> [--preview] [--manual] [--json]
"""

import argparse
import json
import sys

from playwright.sync_api import Error

from autoclash.cli.workflows.store_accounts import extension_token, read_accounts, store_window
from autoclash.workflows.store_reward import claim_all, open_rewards, select_account, sign_in


def run(args):
    def progress(message):
        if not args.json:
            print(message, file=sys.stderr, flush=True)

    with store_window(extension_token(args.manual)) as page:
        page.set_default_timeout(10000)
        progress('正在读取 Supercell ID 账号列表…')
        account = select_account(read_accounts(page), args.account)
        progress(f"已找到 {account['name']}，正在切换并核对商城邮箱…")
        sign_in(page, account)
        pending = open_rewards(page, account['email'])
        progress(f"邮箱核对成功，奖励之路有 {len(pending)} 项待领取。")
        claimed = [] if args.preview else claim_all(page, account['email'], pending, progress)
        return {'account': account['name'], 'state': 'PREVIEW' if args.preview else
                ('CLAIMED' if claimed else 'NOTHING_TO_CLAIM'),
                'claimed': claimed, 'pending': pending if args.preview else []}


def main():
    parser = argparse.ArgumentParser(description='切换到指定商城账号，领取「奖励之路」全部可领取奖励')
    parser.add_argument('account', help='完整 Supercell ID 昵称或邮箱，同名时使用邮箱')
    parser.add_argument('--preview', action='store_true', help='切换账号并核对奖励，不点击领取')
    parser.add_argument('--manual', action='store_true', help='跳过令牌提示，直接打开扩展授权页')
    parser.add_argument('--json', action='store_true', help='以 JSON 输出结果')
    args = parser.parse_args()
    try:
        result = run(args)
    except (Error, ValueError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            '页面未就绪或浏览器连接中断，请用 --preview 检查账号及剩余奖励。')
        if args.json:
            print(json.dumps({'state': 'FAILED', 'reason': reason}, ensure_ascii=False))
        else:
            print(reason, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result['claimed']:
        print('刷新复核成功，已领取 ' + '、'.join(result['claimed']) + '，剩余 0 项。')
    elif result['pending']:
        print('仅预览，未领取。可领取 ' + '、'.join(result['pending']))
    else:
        print('当前没有可领取的奖励。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
