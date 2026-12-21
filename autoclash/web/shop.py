"""Local Supercell Store queue and durable, per-account redemption history."""

import asyncio
import importlib.util
import json
import logging
import os
import signal
import sys
from datetime import datetime, timezone
from pathlib import Path

from autoclash.web.store import Conflict


ROOT = Path(__file__).resolve().parents[2]
PAGE_SIZE = 20


def _store_ready():
    return importlib.util.find_spec('playwright') is not None


def now():
    return datetime.now(timezone.utc).isoformat()


class Shop:
    def __init__(self, db):
        self.db = db
        self.task = None
        self.job = None
        self.current = None
        self.ids = {}
        db.executescript('''
            CREATE TABLE IF NOT EXISTS shop_accounts (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                position INTEGER, scanned_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS shop_history (
                id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, name TEXT NOT NULL,
                status TEXT NOT NULL, items TEXT NOT NULL DEFAULT '[]', message TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS shop_recent ON shop_history(account_id, id DESC);
        ''')
        with db:
            db.execute("""UPDATE shop_history SET status='interrupted', message='服务已重启，请核对商城状态。'
                       WHERE status IN ('running', 'queued')""")

    def accounts(self):
        rows = self.db.execute('''
            SELECT a.id, a.name, a.email, a.scanned_at, h.status, h.message, h.updated_at, h.items
            FROM shop_accounts a LEFT JOIN shop_history h ON h.id = (
                SELECT id FROM shop_history WHERE account_id=a.id ORDER BY id DESC LIMIT 1)
            WHERE a.position IS NOT NULL ORDER BY a.position''')
        return [dict(dict(r), items=json.loads(r['items'] or '[]')) for r in rows]

    def state(self):
        return dict(accounts=self.accounts(), job=self.job, busy=self.task is not None,
                    manual=not bool(os.environ.get('PLAYWRIGHT_MCP_EXTENSION_TOKEN', '').strip()))

    def history(self, account_id, page):
        where = 'WHERE h.account_id=?' if account_id else ''
        params = (account_id,) if account_id else ()
        total = self.db.execute(f'SELECT COUNT(*) FROM shop_history h {where}', params).fetchone()[0]
        rows = self.db.execute(f'''
            SELECT h.*, a.email FROM shop_history h JOIN shop_accounts a ON h.account_id=a.id
            {where} ORDER BY h.id DESC LIMIT ? OFFSET ?''', (*params, PAGE_SIZE, (page - 1) * PAGE_SIZE))
        return dict(total=total, page_size=PAGE_SIZE,
                    rows=[dict(dict(r), items=json.loads(r['items'])) for r in rows])

    def save_accounts(self, accounts):
        if not accounts or len({a['email'].casefold() for a in accounts}) != len(accounts):
            raise ValueError('账号列表为空或邮箱重复，已保留原列表。')
        stamp = now()
        with self.db:
            self.db.execute('UPDATE shop_accounts SET position=NULL')
            self.db.executemany('''INSERT INTO shop_accounts(name,email,position,scanned_at) VALUES(?,?,?,?)
                ON CONFLICT(email) DO UPDATE SET name=excluded.name, email=excluded.email,
                position=excluded.position, scanned_at=excluded.scanned_at''',
                [(a['name'], a['email'], i, stamp) for i, a in enumerate(accounts)])

    def start(self, selected=None):
        if self.task is not None:
            raise Conflict('商城任务正在运行，请等待结束。')
        if not _store_ready():
            raise Conflict('未安装 Playwright，请按 README 安装 requirements.txt。')
        kind = 'scan' if selected is None else 'claim'
        accounts = []
        if kind == 'claim':
            current = {a['id']: a for a in self.accounts()}
            if not selected or len(set(selected)) != len(selected) or not set(selected) <= current.keys():
                raise Conflict('请选择当前列表中的账号，不要重复选择。')
            accounts = [dict(id=i, email=current[i]['email'], name=current[i]['name']) for i in selected]
        self.ids = {}
        with self.db:
            for a in accounts:
                cursor = self.db.execute("""INSERT INTO shop_history(account_id,name,status,updated_at)
                                         VALUES(?,?,'queued',?)""", (a['id'], a['name'], now()))
                self.ids[a['id']] = cursor.lastrowid
        self.job = dict(kind=kind, total=len(accounts), done=0, failed=0, claimed=0, empty=0,
                        message='正在连接 Chrome', error=False, current=None)
        self.task = asyncio.create_task(self._run(dict(kind=kind, accounts=accounts)))
        return self.state()

    def _update(self, status, message=''):
        with self.db:
            self.db.execute('UPDATE shop_history SET status=?,message=?,updated_at=? WHERE id=?',
                            (status, message, now(), self.ids[self.current]))

    def _event(self, event):
        job = self.job
        kind = event['event']
        if kind == 'error':
            raise ValueError(event['message'])
        if kind == 'accounts':
            self.save_accounts(event['accounts'])
            job.update(done=1, message=f"已检测到 {len(event['accounts'])} 个商城账号")
        elif kind == 'progress':
            job['message'] = event['message']
        elif kind == 'start':
            self.current = event['id']
            job['current'] = self.current
            self._update('running')
        elif kind == 'item':
            # Commit every observed “已兑换” before waiting for the next item or refresh.
            with self.db:
                self.db.execute("""UPDATE shop_history SET items=json_insert(items,'$[#]',?), updated_at=?
                                WHERE id=?""", (event['item'], now(), self.ids[self.current]))
            job['claimed'] += 1
        elif kind == 'finish':
            status = event['status']
            if status == 'failed':
                job['failed'] += 1
                row = self.db.execute('SELECT items FROM shop_history WHERE id=?',
                                      (self.ids[self.current],)).fetchone()
                if json.loads(row[0]):
                    status = 'partial'
            elif status == 'empty':
                job['empty'] += 1
            self._update(status, event['message'])
            job['done'] += 1
            self.current = job['current'] = None

    async def _run(self, request):
        process = None
        error = '服务已停止，请核对商城状态。'
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable, '-m', 'autoclash.runner.store_worker', cwd=ROOT,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, start_new_session=True, limit=1024 * 1024)
            process.stdin.write(json.dumps(request).encode() + b'\n')
            await process.stdin.drain()
            process.stdin.close()
            while True:
                line = await asyncio.wait_for(process.stdout.readline(), timeout=165)
                if not line:
                    break
                self._event(json.loads(line))
            if await process.wait() or self.job['done'] != (len(self.ids) or 1):
                raise ValueError('商城进程提前结束，请检查 Playwright 环境和 Chrome 连接。')
            if self.ids:
                job = self.job
                job['message'] = (f"完成 {job['done']} 个账号，已兑换 {job['claimed']} 项，"
                                  f"{job['empty']} 个无奖励，{job['failed']} 个需检查。")
            error = ''
        except asyncio.TimeoutError:
            error = '等待商城响应超时，请检查授权窗口和网络。'
        except ValueError as exc:
            error = str(exc)
        except Exception:
            logging.exception('商城进程异常')
            error = '商城进程异常，请检查本机环境。'
        finally:
            if process and process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
            if error:
                self.job.update(error=True, message=error, current=None)
                with self.db:
                    self.db.execute("""UPDATE shop_history SET status='interrupted',message=?,updated_at=?
                                    WHERE status IN ('running','queued')""", (error, now()))
            self.task = self.current = None

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
