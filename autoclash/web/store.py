import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from autoclash.device.adb_device import validate_resolution
from autoclash.runner.queue import build_queue


class Conflict(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _account(row):
    return dict(id=row['id'], name=row['display_name'], village=row['village'], town_hall=row['town_hall'],
                selected=bool(row['selected']), sell=bool(row['sell']), buy=bool(row['buy']),
                capital=bool(row['capital']), home=dict(enabled=bool(row['home_enabled']),
                battles=row['battles'], max_skips=row['max_skips'], gold=row['gold'], elixir=row['elixir'],
                dark_elixir=row['dark_elixir'], event_rewards=bool(row['event_rewards'])))


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS devices (
                serial TEXT PRIMARY KEY, model TEXT, last_seen_at TEXT, scan_id TEXT,
                scan_state TEXT DEFAULT 'required', config_version INTEGER DEFAULT 0,
                resolution_width INTEGER, resolution_height INTEGER);
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY, serial TEXT, display_name TEXT, village TEXT, town_hall INTEGER,
                scan_id TEXT, position INTEGER, selected INTEGER DEFAULT 0, sell INTEGER DEFAULT 0,
                buy INTEGER DEFAULT 0, capital INTEGER DEFAULT 0, home_enabled INTEGER DEFAULT 0,
                battles INTEGER DEFAULT 1, max_skips INTEGER DEFAULT 0, gold INTEGER, elixir INTEGER,
                dark_elixir INTEGER, event_rewards INTEGER DEFAULT 0, UNIQUE(serial, display_name));
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, serial TEXT, kind TEXT, status TEXT, config_version INTEGER,
                started_at TEXT, ended_at TEXT, reason TEXT);
            CREATE INDEX IF NOT EXISTS recent_runs ON runs(serial, started_at);
            CREATE TABLE IF NOT EXISTS run_accounts (
                run_id TEXT, ordinal INTEGER, account_id INTEGER, target_name TEXT, config_snapshot TEXT,
                status TEXT, reason TEXT, PRIMARY KEY(run_id, ordinal));
            CREATE TABLE IF NOT EXISTS run_tasks (
                run_id TEXT, ordinal INTEGER, task TEXT, status TEXT, completed_battles INTEGER DEFAULT 0,
                skip_count INTEGER DEFAULT 0, result TEXT, reason TEXT, PRIMARY KEY(run_id, ordinal, task));
            CREATE TABLE IF NOT EXISTS run_events (
                run_id TEXT, seq INTEGER, timestamp TEXT, ordinal INTEGER, task TEXT,
                state TEXT, message TEXT, details TEXT, PRIMARY KEY(run_id, seq));
        ''')
        columns = {row['name'] for row in self.db.execute('PRAGMA table_info(devices)')}
        with self.db:
            if 'resolution_width' not in columns:
                self.db.execute('ALTER TABLE devices ADD COLUMN resolution_width INTEGER')
            if 'resolution_height' not in columns:
                self.db.execute('ALTER TABLE devices ADD COLUMN resolution_height INTEGER')
        for row in self.db.execute("SELECT run_id FROM runs WHERE status='running'").fetchall():
            self.finish(row['run_id'], 'interrupted', '服务异常退出，未恢复执行')
        with self.db:
            self.db.execute("UPDATE devices SET scan_state='required'")

    def devices(self, detected):
        with self.db:
            for serial, device in detected.items():
                self.db.execute('''INSERT INTO devices(serial,model,last_seen_at) VALUES (?,?,?)
                    ON CONFLICT(serial) DO UPDATE SET model=COALESCE(NULLIF(excluded.model,''),model),
                    last_seen_at=excluded.last_seen_at''', (serial, device['model'], _now()))
            devices = []
            for row in self.db.execute('''SELECT devices.*,
                    (SELECT count(*) FROM accounts WHERE serial=devices.serial AND scan_id=devices.scan_id) AS count,
                    (SELECT run_id FROM runs WHERE serial=devices.serial ORDER BY started_at DESC LIMIT 1) AS run_id
                    FROM devices ORDER BY serial'''):
                serial = row['serial']
                state = detected.get(serial, {}).get('state', 'disconnected')
                device = dict(row, state=state)
                if state != 'device' and row['scan_state'] != 'required':
                    self.db.execute("UPDATE devices SET scan_state='required' WHERE serial=?", (serial,))
                    device['scan_state'] = 'required'
                devices.append(device)
            return devices

    def accounts(self, serial):
        device = self.db.execute('SELECT scan_id,scan_state,config_version FROM devices WHERE serial=?',
                                 (serial,)).fetchone()
        if not device:
            raise KeyError('设备不存在')
        rows = self.db.execute('SELECT * FROM accounts WHERE serial=? AND scan_id=? ORDER BY position',
                               (serial, device['scan_id']))
        return dict(device, accounts=[_account(row) for row in rows])

    def has_device(self, serial):
        return bool(self.db.execute('SELECT 1 FROM devices WHERE serial=?', (serial,)).fetchone())

    def get_resolution(self, serial):
        row = self.db.execute(
            'SELECT resolution_width, resolution_height FROM devices WHERE serial=?', (serial,)
        ).fetchone()
        if not row:
            raise KeyError('设备不存在')
        if row['resolution_width'] and row['resolution_height']:
            return row['resolution_width'], row['resolution_height']
        return None

    def set_resolution(self, serial, width, height):
        if not self.has_device(serial):
            raise KeyError('设备不存在')
        if width is None and height is None:
            pair = (None, None)
        elif width is None or height is None:
            raise ValueError('请同时填写宽度和高度，或全部留空以自动识别')
        else:
            pair = validate_resolution(width, height)
        with self.db:
            self.db.execute(
                'UPDATE devices SET resolution_width=?, resolution_height=? WHERE serial=?',
                (*pair, serial),
            )
        return {'serial': serial, 'resolution_width': pair[0], 'resolution_height': pair[1]}

    def delete_device(self, serial):
        with self.db:
            if not self.has_device(serial):
                raise KeyError('设备不存在')
            run_ids = [row['run_id'] for row in self.db.execute('SELECT run_id FROM runs WHERE serial=?', (serial,))]
            for run_id in run_ids:
                self.db.execute('DELETE FROM run_events WHERE run_id=?', (run_id,))
                self.db.execute('DELETE FROM run_tasks WHERE run_id=?', (run_id,))
                self.db.execute('DELETE FROM run_accounts WHERE run_id=?', (run_id,))
            self.db.execute('DELETE FROM runs WHERE serial=?', (serial,))
            self.db.execute('DELETE FROM accounts WHERE serial=?', (serial,))
            self.db.execute('DELETE FROM devices WHERE serial=?', (serial,))

    def migrate(self, source_serial, target_serial):
        if source_serial == target_serial:
            raise ValueError('源设备和目标设备不能相同')
        with self.db:
            source = self.db.execute('SELECT * FROM devices WHERE serial=?', (source_serial,)).fetchone()
            target = self.db.execute('SELECT * FROM devices WHERE serial=?', (target_serial,)).fetchone()
            if not source:
                raise KeyError('源设备不存在')
            if not target:
                raise KeyError('目标设备不存在')
            rows = self.db.execute('SELECT * FROM accounts WHERE serial=? ORDER BY position, id',
                                   (source_serial,)).fetchall()
            if not rows:
                raise ValueError('源设备没有可迁移的账号配置')
            target_scan_id = target['scan_id']
            create_preview = target_scan_id is None
            if create_preview:
                target_scan_id = f'migrated:{uuid4().hex}'
                self.db.execute('''UPDATE devices SET scan_id=?,scan_state='required',config_version=config_version+1
                                   WHERE serial=?''', (target_scan_id, target_serial))
                visible = {row['display_name'] for row in rows if source['scan_id'] and row['scan_id'] == source['scan_id']}
                if not visible:
                    visible = {row['display_name'] for row in rows}
                matched = len(visible)
            else:
                self.db.execute('UPDATE devices SET config_version=config_version+1 WHERE serial=?', (target_serial,))
                existing = {row['display_name'] for row in self.db.execute(
                    'SELECT display_name FROM accounts WHERE serial=? AND scan_id=?', (target_serial, target_scan_id))}
                visible = set()
                matched = sum(1 for row in rows if row['display_name'] in existing)
            for row in rows:
                scan_id = target_scan_id if (create_preview and row['display_name'] in visible) else None
                self.db.execute('''INSERT INTO accounts(
                        serial,display_name,village,town_hall,scan_id,position,selected,sell,buy,capital,
                        home_enabled,battles,max_skips,gold,elixir,dark_elixir,event_rewards)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(serial,display_name) DO UPDATE SET
                        selected=excluded.selected,sell=excluded.sell,buy=excluded.buy,capital=excluded.capital,
                        home_enabled=excluded.home_enabled,battles=excluded.battles,max_skips=excluded.max_skips,
                        gold=excluded.gold,elixir=excluded.elixir,dark_elixir=excluded.dark_elixir,
                        event_rewards=excluded.event_rewards''', (
                    target_serial, row['display_name'], row['village'], row['town_hall'], scan_id, row['position'],
                    row['selected'], row['sell'], row['buy'], row['capital'], row['home_enabled'], row['battles'],
                    row['max_skips'], row['gold'], row['elixir'], row['dark_elixir'], row['event_rewards']))
            return dict(source_serial=source_serial, target_serial=target_serial, total=len(rows), matched=matched,
                        needs_scan=create_preview or target['scan_state'] not in ('done', 'partial'))

    def _save_scan(self, serial, run_id, scan):
        for position, card in enumerate(scan['accounts']):
            self.db.execute('''INSERT INTO accounts(serial,display_name,village,town_hall,scan_id,position)
                VALUES (?,?,?,?,?,?) ON CONFLICT(serial,display_name) DO UPDATE SET
                village=excluded.village,town_hall=excluded.town_hall,scan_id=excluded.scan_id,
                position=excluded.position''', (serial, card['name'], card.get('village'),
                                                card.get('town_hall'), run_id, position))
        self.db.execute('''UPDATE devices SET scan_id=?,scan_state=?,config_version=config_version+1
                           WHERE serial=?''', (run_id, scan['state'].lower(), serial))

    def _current(self, serial, version):
        data = self.accounts(serial)
        if data['scan_state'] not in ('done', 'partial'):
            raise Conflict('请先重新检测账号')
        if data['config_version'] != version:
            raise Conflict('配置已更新，请刷新页面后再操作')
        return data

    def patch(self, serial, patch):
        data = self._current(serial, patch.config_version)
        ids = set(patch.account_ids)
        if not ids.issubset({account['id'] for account in data['accounts']}):
            raise Conflict('所选账号不在当前设备的检测结果中')
        fields = patch.changes.model_dump(exclude_unset=True)
        for key, value in fields.pop('home', {}).items():
            fields['home_enabled' if key == 'enabled' else key] = value
        assignments = ','.join(f'{key}=?' for key in fields)
        with self.db:
            self.db.executemany(f'UPDATE accounts SET {assignments} WHERE id=? AND serial=?',
                                [(*fields.values(), account_id, serial) for account_id in ids])
            self.db.execute('UPDATE devices SET config_version=config_version+1 WHERE serial=?', (serial,))
        return {'config_version': patch.config_version + 1}

    def create(self, serial, start):
        run_id = uuid4().hex
        kind = 'run' if start else 'scan'
        data = self._current(serial, start.config_version) if start else self.accounts(serial)
        if start and start.scan_id != data['scan_id']:
            raise Conflict('账号列表已变化，请刷新页面')
        queue = build_queue(data['accounts']) if start else []
        with self.db:
            if not start:
                self.db.execute("UPDATE devices SET scan_state='required' WHERE serial=?", (serial,))
            self.db.execute('INSERT INTO runs VALUES (?,?,?,?,?,?,NULL,NULL)',
                            (run_id, serial, kind, 'running', data['config_version'], _now()))
            for account in queue:
                ordinal = account['ordinal']
                self.db.execute('INSERT INTO run_accounts VALUES (?,?,?,?,?,?,NULL)',
                                (run_id, ordinal, account['id'], account['name'], json.dumps(account), 'queued'))
                self.db.executemany('INSERT INTO run_tasks(run_id,ordinal,task,status) VALUES (?,?,?,?)',
                                    [(run_id, ordinal, task, 'queued') for task in account['tasks']])
            self._event(run_id, 'running', f'准备执行 {len(queue)} 个账号' if start else '开始检测账号')
        resolution = self.get_resolution(serial)
        return dict(run_id=run_id, kind=kind, serial=serial, queue=queue,
                    resolution=list(resolution) if resolution else None)

    def _event(self, run_id, state, message, ordinal=None, task=None, details=None):
        self.db.execute('''INSERT INTO run_events SELECT ?,COALESCE(MAX(seq),0)+1,?,?,?,?,?,?
                           FROM run_events WHERE run_id=?''',
                        (run_id, _now(), ordinal, task, state, message, json.dumps(details), run_id))

    def record(self, run_id, state, message, ordinal=None, task=None, details=None):
        reason = message if state in ('failed', 'skipped', 'unverified', 'limit') else None
        with self.db:
            self._event(run_id, state, message, ordinal, task, details)
            if task and state != 'log':
                values = details or {}
                self.db.execute('''UPDATE run_tasks SET status=?,reason=?,result=?,
                    completed_battles=COALESCE(?,completed_battles),skip_count=COALESCE(?,skip_count)
                    WHERE run_id=? AND ordinal=? AND task=?''',
                    (state, reason, json.dumps(details), values.get('completed_battles'),
                     values.get('skip_count'), run_id, ordinal, task))
            elif ordinal and state != 'log':
                self.db.execute('UPDATE run_accounts SET status=?,reason=? WHERE run_id=? AND ordinal=?',
                                (state, reason, run_id, ordinal))
                if state == 'skipped':
                    self.db.execute("""UPDATE run_tasks SET status='skipped',reason=?
                        WHERE run_id=? AND ordinal=? AND status='queued'""", (reason, run_id, ordinal))

    def finish(self, run_id, status, message, scan=None):
        with self.db:
            row = self.info(run_id)
            if row['status'] != 'running':
                return
            if scan:
                self._save_scan(row['serial'], run_id, scan)
            self.db.execute('UPDATE runs SET status=?,ended_at=?,reason=? WHERE run_id=?',
                            (status, _now(), message, run_id))
            for table in ('run_accounts', 'run_tasks'):
                self.db.execute(f'''UPDATE {table} SET reason=?,status=CASE status
                    WHEN 'queued' THEN 'cancelled' ELSE 'interrupted' END
                    WHERE run_id=? AND status IN ('queued','running')''', (message, run_id))
            self._event(run_id, status, message)

    def info(self, run_id):
        row = self.db.execute('SELECT * FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if not row:
            raise KeyError('运行记录不存在')
        return dict(row)

    def progress(self, run_id):
        run = self.info(run_id)
        run['latest_seq'] = self.db.execute('SELECT MAX(seq) FROM run_events WHERE run_id=?', (run_id,)).fetchone()[0]
        rows = self.db.execute('''SELECT ordinal,account_id,target_name,status,reason FROM run_accounts
                                  WHERE run_id=? ORDER BY ordinal''', (run_id,))
        run['accounts'] = [dict(row, tasks=[]) for row in rows]
        for row in self.db.execute('SELECT * FROM run_tasks WHERE run_id=? ORDER BY rowid', (run_id,)):
            task = dict(row)
            if task['result']:
                task['result'] = json.loads(task['result'])
            run['accounts'][row['ordinal'] - 1]['tasks'].append(task)
        return run

    def events(self, run_id, cursor):
        rows = self.db.execute('''SELECT * FROM run_events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 100''',
                               (run_id, cursor))
        return [dict(row, details=json.loads(row['details'])) for row in rows]
