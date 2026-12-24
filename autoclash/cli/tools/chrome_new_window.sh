#!/bin/sh
# 在独立 Chrome 窗口中启动 Playwright 扩展连接页（请勿记录含扩展令牌的参数）。
# 由 workflows/store_accounts.py 作为浏览器启动器自动调用。
exec "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --new-window "$@"
