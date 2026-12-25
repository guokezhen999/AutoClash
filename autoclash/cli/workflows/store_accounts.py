"""通过 Playwright 扩展在独立 Chrome 窗口列出 Supercell 商城可选账号（不切换账号）。
.venv/bin/python -m autoclash.cli.workflows.store_accounts [--manual] [--show-email] [--json]
"""

import argparse
import json
import sys

from playwright.sync_api import Error

from autoclash.workflows.store_accounts import (
    ACCOUNTS_URL,
    EMAIL,
    MANUAL_HINT,
    connection_page,
    extension_token,
    list_accounts,
    read_accounts,
    store_window,
)


def main():
    parser = argparse.ArgumentParser(description='在独立 Chrome 窗口中列出 Supercell 商城可选的账号，不切换账号')
    parser.add_argument('--manual', action='store_true', help='直接打开扩展授权页，跳过令牌提示')
    parser.add_argument('--json', action='store_true', help='输出 JSON 数组')
    parser.add_argument('--show-email', action='store_true', help='同时输出账号页显示的邮箱')
    args = parser.parse_args()
    try:
        accounts = list_accounts(extension_token(args.manual, prompt=True))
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
