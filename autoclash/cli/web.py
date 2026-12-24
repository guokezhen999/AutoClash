"""启动 AutoClash 本机网页控制台服务（默认监听 http://127.0.0.1:8000）。
.venv/bin/python -m autoclash.cli.web
"""

import argparse


def main():
    parser = argparse.ArgumentParser(description='AutoClash 本机网页启动台 · http://127.0.0.1:8000')
    parser.parse_args()
    try:
        import uvicorn
        from autoclash.web.app import app
    except ImportError as error:
        parser.error(f'{error}，请先运行 uv pip install --python .venv/bin/python -r requirements.txt')
    uvicorn.run(
        app,
        host='127.0.0.1',
        port=8000,
        workers=1,
        proxy_headers=False,
        timeout_graceful_shutdown=1,
        access_log=False,
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
