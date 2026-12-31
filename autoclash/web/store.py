import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from autoclash.device.adb_device import validate_resolution
from autoclash.runner.queue import TASKS, build_queue, normalize_advanced_search
from autoclash.vision.army_catalog import (
    army_catalog_payload,
    default_army_units,
    limited_troop_units,
    normalize_army_units,
)
from autoclash.vision.clan_games_catalog import (
    clan_games_catalog_payload,
    default_clan_games_tasks,
    normalize_clan_games_config,
)
from autoclash.vision.magic_item_catalog import (
    BUY_ITEMS, DEFAULT_BUY_ITEMS, DEFAULT_SELL_ITEMS, SELL_ITEMS, magic_item_catalog_payload,
)
from autoclash.web import statistics
from autoclash.web.schemas import ClanWarStart, CwlMedalsStart, DonateStart


RUN_LABELS = {'run': '任务运行', 'scan': '账号检测', 'cwl_medals': '查看联赛奖章', 'donate': '捐兵专用', 'clan_war': '部落战'}
# devices.save_screenshots 旧值 0 / 1 分别表示关闭和保留关键画面。
_ERRORS_ONLY = 2
_ACCOUNT_CONFIG_COLUMNS = (
    'sell', 'buy', 'sell_items', 'buy_items', 'capital',
    'home_enabled', 'regular_enabled', 'ranked_enabled', 'ranked_battles',
    'battles', 'max_skips', 'gold', 'elixir', 'dark_elixir',
    'advanced_search', 'clan_games', 'deploy_units', 'siege_priority', 'army_styles', 'event_rewards',
    'donate_reinforcements', 'request_reinforcements', 'restart_after_deploy',
    'wall_threshold', 'wall_spend_percent',
    'skip_storage_ratio', 'capital_donate_threshold',
)


_ACCOUNT_MIGRATE_COLUMNS = ('selected',) + _ACCOUNT_CONFIG_COLUMNS
_TABLE_MIGRATIONS = {
    'devices': (
        ('resolution_width', 'INTEGER'),
        ('resolution_height', 'INTEGER'),
        ('save_screenshots', 'INTEGER DEFAULT 0'),
    ),
    'accounts': (
        ('tag', 'TEXT'),
        ('restart_after_deploy', 'INTEGER DEFAULT 0'),
        ('request_reinforcements', 'INTEGER NOT NULL DEFAULT 1'),
        ('donate_reinforcements', 'INTEGER NOT NULL DEFAULT 0'),
        ('wall_threshold', 'INTEGER'),
        ('wall_spend_percent', 'INTEGER NOT NULL DEFAULT 20'),
        ('sell_items', 'TEXT'),
        ('buy_items', 'TEXT'),
        ('advanced_search', 'TEXT'),
        ('clan_games', 'TEXT'),
        ('deploy_units', 'TEXT'),
        ('siege_priority', 'TEXT'),
        ('army_styles', 'TEXT'),
        ('regular_enabled', 'INTEGER NOT NULL DEFAULT 1'),
        ('ranked_enabled', 'INTEGER NOT NULL DEFAULT 0'),
        ('ranked_battles', 'INTEGER NOT NULL DEFAULT 1'),
    ),
    'runs': (
        ('capture_dir', 'TEXT'),
        ('skip_storage_ratio', 'INTEGER'),
        ('capital_donate_threshold', 'INTEGER'),
    ),
    'run_accounts': (
        ('resources', 'TEXT'),
        ('home_attacks', 'INTEGER DEFAULT 0'),
        ('capital_attacks', 'INTEGER DEFAULT 0'),
    ),
}


def _screenshot_settings(value):
    return dict(save_screenshots=bool(value), errors_only=value == _ERRORS_ONLY)


class Conflict(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _local_time(iso_text):
    if not iso_text:
        return ''
    try:
        return datetime.fromisoformat(iso_text).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    except ValueError:
        return iso_text


def _format_log_line(timestamp, account_name, task, state, message):
    parts = [f'[{_local_time(timestamp)}]']
    if account_name:
        parts.append(f'[{account_name}]')
    if task:
        parts.append(f'[{TASKS.get(task, RUN_LABELS.get(task, task))}]')
    if state:
        parts.append(f'[{state}]')
    parts.append(message or '')
    return ' '.join(parts)


def _parse_items(raw, default, allowed):
    if raw is None:
        return list(default)
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return list(default)
    if not isinstance(parsed, list):
        return list(default)
    seen = {item for item in parsed if isinstance(item, str) and item in allowed}
    return [name for name in allowed if name in seen]


def _parse_json(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None
    return raw


def _parse_advanced_search(raw):
    return normalize_advanced_search(_parse_json(raw))


def _merge_advanced_search(existing, patch_dict):
    base = normalize_advanced_search(existing)
    if not isinstance(patch_dict, dict):
        return base
    if 'enabled' in patch_dict:
        base['enabled'] = bool(patch_dict['enabled'])
    for rule_key in ('weighted', 'combo'):
        rule_patch = patch_dict.get(rule_key)
        if isinstance(rule_patch, dict):
            base[rule_key].update(rule_patch)
    return normalize_advanced_search(base)


def _parse_clan_games(raw):
    return normalize_clan_games_config(_parse_json(raw), strict=False)


def _merge_clan_games(existing, patch_dict):
    base = normalize_clan_games_config(existing, strict=False)
    if not isinstance(patch_dict, dict):
        return base
    for key in ('enabled', 'mode', 'max_score', 'after_max_score', 'tasks'):
        if key in patch_dict:
            base[key] = patch_dict[key]
    return normalize_clan_games_config(base, strict=False)


def _dump_clan_games(cfg):
    normalized = normalize_clan_games_config(cfg, strict=False)
    defaults = list(default_clan_games_tasks())
    if defaults and normalized['tasks'] == defaults:
        normalized['tasks'] = None
    return json.dumps(normalized, ensure_ascii=False)


def _merge_default_limited(units, excluded):
    limited = limited_troop_units()
    if not limited:
        return list(units)
    excluded_set = set(excluded)
    extra = [unit_id for unit_id in limited if unit_id not in excluded_set]
    if not extra:
        return list(units)
    return list(normalize_army_units([*units, *extra], strict=False))


def _parse_deploy_units(raw):
    parsed = _parse_json(raw)
    if parsed is None:
        return list(default_army_units())
    if isinstance(parsed, dict):
        units = normalize_army_units(parsed.get('units'), strict=False)
        return _merge_default_limited(units, parsed.get('excluded_limited') or ())
    units = normalize_army_units(parsed, strict=False)
    return _merge_default_limited(units, ())


def _dump_deploy_units(units):
    normalized = list(normalize_army_units(units, strict=False))
    defaults = list(default_army_units())
    if defaults and normalized == defaults:
        return None
    excluded = [unit_id for unit_id in limited_troop_units() if unit_id not in normalized]
    return json.dumps({'units': normalized, 'excluded_limited': excluded}, ensure_ascii=False)


def _parse_army_styles(raw):
    parsed = _parse_json(raw) or []
    limited = limited_troop_units()
    result = []
    for style in parsed:
        if not isinstance(style, dict):
            continue
        item = {key: value for key, value in style.items() if key != '_excluded_limited'}
        if limited and isinstance(item.get('deploy_units'), list):
            excluded = set(style.get('_excluded_limited') or ())
            missing = [unit_id for unit_id in limited if unit_id not in excluded and unit_id not in item['deploy_units']]
            if missing:
                item['deploy_units'] = [*item['deploy_units'], *missing]
        result.append(item)
    return result


def _dump_army_styles(styles):
    limited = limited_troop_units()
    dumped = []
    for style in styles or ():
        item = dict(style)
        deploy = set(item.get('deploy_units') or ())
        item['_excluded_limited'] = [unit_id for unit_id in limited if unit_id not in deploy]
        dumped.append(item)
    return json.dumps(dumped, ensure_ascii=False)


def _account(row):
    return dict(id=row['id'], name=row['display_name'], village=row['village'], tag=row['tag'],
                town_hall=row['town_hall'],
                selected=bool(row['selected']), sell=bool(row['sell']), buy=bool(row['buy']),
                sell_items=_parse_items(row['sell_items'], DEFAULT_SELL_ITEMS, SELL_ITEMS),
                buy_items=_parse_items(row['buy_items'], DEFAULT_BUY_ITEMS, BUY_ITEMS),
                capital=bool(row['capital']), skip_storage_ratio=row['skip_storage_ratio'],
                capital_donate_threshold=row['capital_donate_threshold'],
                home=dict(enabled=bool(row['home_enabled']),
                regular_enabled=bool(row['regular_enabled']),
                ranked_enabled=bool(row['ranked_enabled']),
                ranked_battles=row['ranked_battles'],
                battles=row['battles'], max_skips=row['max_skips'], gold=row['gold'], elixir=row['elixir'],
                dark_elixir=row['dark_elixir'],
                advanced_search=_parse_advanced_search(row['advanced_search']),
                clan_games=_parse_clan_games(row['clan_games']),
                deploy_units=_parse_deploy_units(row['deploy_units']),
                siege_priority=_parse_json(row['siege_priority']) or [],
                army_styles=_parse_army_styles(row['army_styles']),
                event_rewards=bool(row['event_rewards']),
                wall_threshold=row['wall_threshold'], wall_spend_percent=row['wall_spend_percent'],
                donate_reinforcements=bool(row['donate_reinforcements']),
                request_reinforcements=bool(row['request_reinforcements']),
                restart_after_deploy=bool(row['restart_after_deploy'])))


class Store:
    def __init__(self, path, captures_dir=None):
        self.captures_dir = Path(captures_dir) if captures_dir else None
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS devices (
                serial TEXT PRIMARY KEY, model TEXT, last_seen_at TEXT, scan_id TEXT,
                scan_state TEXT DEFAULT 'required', config_version INTEGER DEFAULT 0,
                resolution_width INTEGER, resolution_height INTEGER,
                save_screenshots INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY, serial TEXT, display_name TEXT, village TEXT, tag TEXT, town_hall INTEGER,
                scan_id TEXT, position INTEGER, selected INTEGER DEFAULT 0, sell INTEGER DEFAULT 0,
                buy INTEGER DEFAULT 0, sell_items TEXT, buy_items TEXT,
                capital INTEGER DEFAULT 0, home_enabled INTEGER DEFAULT 0,
                regular_enabled INTEGER NOT NULL DEFAULT 1,
                ranked_enabled INTEGER NOT NULL DEFAULT 0,
                ranked_battles INTEGER NOT NULL DEFAULT 1,
                skip_storage_ratio INTEGER, capital_donate_threshold INTEGER DEFAULT 25000,
                battles INTEGER DEFAULT 1, max_skips INTEGER DEFAULT 0, gold INTEGER, elixir INTEGER,
                dark_elixir INTEGER, advanced_search TEXT, clan_games TEXT, deploy_units TEXT,
                siege_priority TEXT, army_styles TEXT, event_rewards INTEGER DEFAULT 0,
                wall_threshold INTEGER, wall_spend_percent INTEGER NOT NULL DEFAULT 20,
                donate_reinforcements INTEGER NOT NULL DEFAULT 0,
                request_reinforcements INTEGER NOT NULL DEFAULT 1,
                restart_after_deploy INTEGER DEFAULT 0, UNIQUE(serial, display_name));
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, serial TEXT, kind TEXT, status TEXT, config_version INTEGER,
                started_at TEXT, ended_at TEXT, reason TEXT, capture_dir TEXT,
                skip_storage_ratio INTEGER, capital_donate_threshold INTEGER);
            CREATE INDEX IF NOT EXISTS recent_runs ON runs(serial, started_at);
            CREATE TABLE IF NOT EXISTS run_accounts (
                run_id TEXT, ordinal INTEGER, account_id INTEGER, target_name TEXT, config_snapshot TEXT,
                status TEXT, reason TEXT, resources TEXT, home_attacks INTEGER DEFAULT 0,
                capital_attacks INTEGER DEFAULT 0, PRIMARY KEY(run_id, ordinal));
            CREATE TABLE IF NOT EXISTS run_tasks (
                run_id TEXT, ordinal INTEGER, task TEXT, status TEXT, completed_battles INTEGER DEFAULT 0,
                skip_count INTEGER DEFAULT 0, result TEXT, reason TEXT, PRIMARY KEY(run_id, ordinal, task));
            CREATE TABLE IF NOT EXISTS run_events (
                run_id TEXT, seq INTEGER, timestamp TEXT, ordinal INTEGER, task TEXT,
                state TEXT, message TEXT, details TEXT, PRIMARY KEY(run_id, seq));
        ''')
        with self.db:
            for table, specs in _TABLE_MIGRATIONS.items():
                existing = {row['name'] for row in self.db.execute(f'PRAGMA table_info({table})')}
                for column, definition in specs:
                    if column not in existing:
                        self.db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
            account_columns = {row['name'] for row in self.db.execute('PRAGMA table_info(accounts)')}
            # 旧版按设备保存运行阈值。沿用最近一次普通任务的设置，NULL 表示已关闭。
            for field, default in (('skip_storage_ratio', 'NULL'), ('capital_donate_threshold', '25000')):
                if field in account_columns:
                    continue
                self.db.execute(f'ALTER TABLE accounts ADD COLUMN {field} INTEGER DEFAULT {default}')
                self.db.execute(f'''UPDATE accounts SET {field}=(
                    SELECT {field} FROM runs WHERE serial=accounts.serial AND kind='run'
                    ORDER BY started_at DESC LIMIT 1)
                    WHERE EXISTS (SELECT 1 FROM runs WHERE serial=accounts.serial AND kind='run')''')
            statistics.initialize(self.db, self.captures_dir)
        for row in self.db.execute("SELECT run_id FROM runs WHERE status='running'").fetchall():
            self.finish(row['run_id'], 'interrupted', '服务异常退出，未恢复执行')

    def devices(self, detected):
        with self.db:
            for serial, device in detected.items():
                self.db.execute('''INSERT INTO devices(serial,model,last_seen_at) VALUES (?,?,?)
                    ON CONFLICT(serial) DO UPDATE SET model=COALESCE(NULLIF(excluded.model,''),model),
                    last_seen_at=excluded.last_seen_at''', (serial, device['model'], _now()))
            devices = []
            for row in self.db.execute('''SELECT devices.*,
                    (SELECT count(*) FROM accounts WHERE serial=devices.serial AND scan_id=devices.scan_id) AS count,
                    latest.run_id, latest.status AS last_status
                    FROM devices LEFT JOIN runs AS latest ON latest.run_id=(
                        SELECT run_id FROM runs WHERE serial=devices.serial ORDER BY started_at DESC LIMIT 1
                    ) ORDER BY devices.serial'''):
                serial = row['serial']
                state = detected.get(serial, {}).get('state', 'disconnected')
                device = dict(row, state=state, **_screenshot_settings(row['save_screenshots']))
                devices.append(device)
            return devices

    def run_summary(self, run_id):
        """Small sidebar snapshot, without loading task details or logs."""
        row = self.db.execute("""
            SELECT r.kind, COUNT(a.ordinal) AS total,
                   COUNT(CASE WHEN a.status NOT IN ('running','queued','cancelled') THEN 1 END) AS finished,
                   COUNT(CASE WHEN a.status IN ('failed','interrupted','partial','unverified') THEN 1 END) AS issues
            FROM runs r LEFT JOIN run_accounts a ON a.run_id = r.run_id
            WHERE r.run_id = ? GROUP BY r.run_id
        """, (run_id,)).fetchone()
        return dict(row) if row else None

    def current_scan_devices(self):
        """Read device and account summaries for the latest scan, including empty devices."""
        rows = self.db.execute('''
            SELECT d.serial, d.model, d.last_seen_at, a.id, a.display_name, a.village, a.tag, a.town_hall
            FROM devices AS d
            LEFT JOIN accounts AS a
              ON a.serial=d.serial AND a.scan_id=d.scan_id AND d.scan_id != ''
            ORDER BY d.serial, a.position
        ''')
        devices = []
        for row in rows:
            if not devices or devices[-1]['serial'] != row['serial']:
                devices.append({
                    'serial': row['serial'], 'model': row['model'] or row['serial'],
                    'last_seen_at': row['last_seen_at'], 'accounts': [],
                })
            if row['id'] is not None:
                devices[-1]['accounts'].append({
                    'id': row['id'], 'name': row['display_name'] or '', 'village': row['village'] or '',
                    'tag': row['tag'] or '', 'town_hall': row['town_hall'],
                })
        return devices

    def accounts(self, serial):
        device = self.db.execute('SELECT scan_id,scan_state,config_version FROM devices WHERE serial=?',
                                 (serial,)).fetchone()
        if not device:
            raise KeyError('设备不存在')
        rows = self.db.execute('SELECT * FROM accounts WHERE serial=? AND scan_id=? ORDER BY position',
                               (serial, device['scan_id']))
        return dict(device, accounts=[_account(row) for row in rows],
                    magic_items=magic_item_catalog_payload(),
                    clan_games_tasks=clan_games_catalog_payload(),
                    army_units=army_catalog_payload())

    def has_device(self, serial):
        return bool(self.db.execute('SELECT 1 FROM devices WHERE serial=?', (serial,)).fetchone())

    def _require_device(self, serial):
        if not self.has_device(serial):
            raise KeyError('设备不存在')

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
        self._require_device(serial)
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

    def _screenshot_mode(self, serial):
        row = self.db.execute(
            'SELECT save_screenshots FROM devices WHERE serial=?', (serial,)
        ).fetchone()
        if not row:
            raise KeyError('设备不存在')
        return row['save_screenshots']

    def set_save_screenshots(self, serial, enabled, *, errors_only=False):
        self._require_device(serial)
        value = _ERRORS_ONLY if enabled and errors_only else int(enabled)
        with self.db:
            self.db.execute(
                'UPDATE devices SET save_screenshots=? WHERE serial=?', (value, serial)
            )
        return dict(serial=serial, **_screenshot_settings(value))

    def delete_device(self, serial):
        capture_dirs = []
        with self.db:
            self._require_device(serial)
            rows = self.db.execute('SELECT run_id, capture_dir FROM runs WHERE serial=?', (serial,)).fetchall()
            for row in rows:
                run_id = row['run_id']
                if row['capture_dir']:
                    capture_dirs.append(row['capture_dir'])
                self.db.execute('DELETE FROM run_events WHERE run_id=?', (run_id,))
                self.db.execute('DELETE FROM run_tasks WHERE run_id=?', (run_id,))
                self.db.execute('DELETE FROM run_accounts WHERE run_id=?', (run_id,))
            self.db.execute('DELETE FROM runs WHERE serial=?', (serial,))
            self.db.execute('DELETE FROM accounts WHERE serial=?', (serial,))
            self.db.execute('DELETE FROM devices WHERE serial=?', (serial,))
        if self.captures_dir:
            root = self.captures_dir.resolve()
            for name in capture_dirs:
                target = (root / name).resolve()
                if target.parent == root and target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)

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
                self.db.execute('''UPDATE devices SET scan_id=?,scan_state='done',config_version=config_version+1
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
            insert_cols = ('serial', 'display_name', 'village', 'tag', 'town_hall', 'scan_id', 'position',
                           *_ACCOUNT_MIGRATE_COLUMNS)
            placeholders = ','.join('?' for _ in insert_cols)
            update_sql = ','.join(f'{col}=excluded.{col}' for col in _ACCOUNT_MIGRATE_COLUMNS)
            migrate_sql = (
                f"INSERT INTO accounts({','.join(insert_cols)}) VALUES ({placeholders}) "
                f"ON CONFLICT(serial,display_name) DO UPDATE SET tag=COALESCE(accounts.tag,excluded.tag),{update_sql}"
            )
            for row in rows:
                scan_id = target_scan_id if (create_preview and row['display_name'] in visible) else None
                values = (
                    target_serial, row['display_name'], row['village'], row['tag'], row['town_hall'], scan_id, row['position'],
                    *(row[col] for col in _ACCOUNT_MIGRATE_COLUMNS),
                )
                self.db.execute(migrate_sql, values)
            return dict(source_serial=source_serial, target_serial=target_serial, total=len(rows), matched=matched,
                        needs_scan=False)

    def _upsert_account_row(self, serial, name, village, town_hall, scan_id, position, *, tag=None):
        self.db.execute(
            '''INSERT INTO accounts(serial,display_name,village,town_hall,scan_id,position,tag)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT(serial,display_name) DO UPDATE SET
               tag=COALESCE(excluded.tag,accounts.tag),
               village=excluded.village,town_hall=excluded.town_hall,
               scan_id=excluded.scan_id,position=excluded.position''',
            (serial, name, village, town_hall, scan_id, position, tag),
        )

    def _save_scan(self, serial, run_id, scan):
        for position, card in enumerate(scan['accounts']):
            self._upsert_account_row(
                serial, card['name'], card.get('village'), card.get('town_hall'), run_id, position,
                tag=card.get('tag') or None,
            )
        self.db.execute('''UPDATE devices SET scan_id=?,scan_state=?,config_version=config_version+1
                           WHERE serial=?''', (run_id, scan['state'].lower(), serial))

    def _current(self, serial, version):
        data = self.accounts(serial)
        if not data['accounts']:
            raise Conflict('当前设备暂无账号记录，请先检测账号或迁移配置')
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
        adv_patch = fields.pop('advanced_search', None)
        cg_patch = fields.pop('clan_games', None)
        for key in ('sell_items', 'buy_items', 'siege_priority'):
            if key in fields:
                fields[key] = json.dumps(fields[key], ensure_ascii=False)
        if 'army_styles' in fields:
            fields['army_styles'] = _dump_army_styles(fields['army_styles'])
        if 'deploy_units' in fields:
            fields['deploy_units'] = _dump_deploy_units(fields['deploy_units'])
        with self.db:
            if adv_patch is None and cg_patch is None:
                assignments = ','.join(f'{key}=?' for key in fields)
                self.db.executemany(f'UPDATE accounts SET {assignments} WHERE id=? AND serial=?',
                                    [(*fields.values(), account_id, serial) for account_id in ids])
            else:
                existing_by_id = {account['id']: account['home'] for account in data['accounts']}
                update_keys = list(fields.keys())
                if adv_patch is not None:
                    update_keys.append('advanced_search')
                if cg_patch is not None:
                    update_keys.append('clan_games')
                assignments = ','.join(f'{key}=?' for key in update_keys)
                params = []
                for account_id in ids:
                    row_values = list(fields.values())
                    if adv_patch is not None:
                        row_values.append(json.dumps(
                            _merge_advanced_search(existing_by_id[account_id]['advanced_search'], adv_patch),
                            ensure_ascii=False,
                        ))
                    if cg_patch is not None:
                        row_values.append(_dump_clan_games(
                            _merge_clan_games(existing_by_id[account_id]['clan_games'], cg_patch),
                        ))
                    row_values.extend((account_id, serial))
                    params.append(tuple(row_values))
                self.db.executemany(f'UPDATE accounts SET {assignments} WHERE id=? AND serial=?', params)
            self.db.execute('UPDATE devices SET config_version=config_version+1 WHERE serial=?', (serial,))
        return {'config_version': patch.config_version + 1}

    def import_account_config(self, target_serial, body):
        if body.source_serial == target_serial:
            raise ValueError('来源设备不能与当前设备相同')
        target_data = self._current(target_serial, body.config_version)
        source_device = self.db.execute(
            'SELECT scan_id FROM devices WHERE serial=?', (body.source_serial,)
        ).fetchone()
        if not source_device:
            raise KeyError('来源设备不存在')
        source_rows = (
            self.db.execute(
                'SELECT * FROM accounts WHERE serial=? AND scan_id=? ORDER BY position',
                (body.source_serial, source_device['scan_id']),
            ).fetchall()
            if source_device['scan_id'] is not None else []
        )
        if not source_rows:
            raise ValueError('来源设备没有可导入的账号配置')

        target_by_id = {account['id']: account for account in target_data['accounts']}
        if not set(body.target_account_ids).issubset(target_by_id):
            raise Conflict('所选目标账号不在当前设备的账号列表中')

        columns = (('selected',) if body.include_selected else ()) + _ACCOUNT_CONFIG_COLUMNS
        assignments = ','.join(f'{column}=?' for column in columns)

        if body.mode == 'template':
            source_row = next((row for row in source_rows if row['id'] == body.source_account_id), None)
            if source_row is None:
                raise KeyError('来源账号不存在')
            values = tuple(source_row[column] for column in columns)
            updates = [(*values, account_id, target_serial) for account_id in body.target_account_ids]
            source_account_name = source_row['display_name']
        else:
            source_by_name = {row['display_name']: row for row in source_rows}
            updates = []
            for account_id in body.target_account_ids:
                source_row = source_by_name.get(target_by_id[account_id]['name'])
                if source_row is not None:
                    values = tuple(source_row[column] for column in columns)
                    updates.append((*values, account_id, target_serial))
            if not updates:
                raise ValueError('所选账号在来源设备中没有找到同名配置')
            source_account_name = None

        with self.db:
            self.db.executemany(
                f'UPDATE accounts SET {assignments} WHERE id=? AND serial=?', updates
            )
            self.db.execute(
                'UPDATE devices SET config_version=config_version+1 WHERE serial=?',
                (target_serial,),
            )

        return dict(
            self.accounts(target_serial),
            source_serial=body.source_serial,
            mode=body.mode,
            source_account_name=source_account_name,
            updated=len(updates),
            skipped=len(body.target_account_ids) - len(updates),
        )

    def replace_accounts(self, serial, body):
        device = self.db.execute(
            'SELECT scan_id,scan_state,config_version FROM devices WHERE serial=?', (serial,)
        ).fetchone()
        if not device:
            raise KeyError('设备不存在')
        if device['config_version'] != body.config_version:
            raise Conflict('配置已更新，请刷新页面后再操作')
        entries = []
        seen_names = set()
        seen_ids = set()
        for item in body.accounts:
            name = item.name.strip()
            if not name:
                raise ValueError('账号名称不能为空')
            if name in seen_names:
                raise ValueError(f'账号名称重复：{name}')
            seen_names.add(name)
            if item.id is not None:
                if item.id in seen_ids:
                    raise ValueError('提交了重复的账号 ID')
                seen_ids.add(item.id)
            village = item.village.strip() if item.village is not None else None
            entries.append((item.id, name, village or None, item.town_hall))

        old_scan_id = device['scan_id']
        existing_rows = {}
        if old_scan_id is not None:
            for row in self.db.execute(
                'SELECT id,display_name FROM accounts WHERE serial=? AND scan_id=?',
                (serial, old_scan_id),
            ):
                existing_rows[row['id']] = row['display_name']
        if not seen_ids.issubset(existing_rows.keys()):
            raise Conflict('所选账号不在当前设备的账号列表中，请刷新页面')

        new_scan_id = old_scan_id or (f'manual:{uuid4().hex}' if entries else None)
        new_scan_state = 'done' if entries else 'required'
        with self.db:
            if old_scan_id is not None:
                removed = [row_id for row_id in existing_rows if row_id not in seen_ids]
                if removed:
                    self.db.executemany(
                        'DELETE FROM accounts WHERE id=? AND serial=?',
                        [(row_id, serial) for row_id in removed],
                    )
            renamed = [
                (row_id, name) for row_id, name, _, _ in entries
                if row_id is not None and existing_rows.get(row_id) != name
            ]
            if renamed:
                # Clear any non-visible rows whose display_name collides with a renamed account.
                for _, target_name in renamed:
                    self.db.execute(
                        'DELETE FROM accounts WHERE serial=? AND display_name=? AND (scan_id IS NULL OR scan_id!=?)',
                        (serial, target_name, old_scan_id or ''),
                    )
                temp_tag = uuid4().hex
                for row_id, _ in renamed:
                    self.db.execute(
                        'UPDATE accounts SET display_name=? WHERE id=? AND serial=?',
                        (f'__rename_{temp_tag}_{row_id}', row_id, serial),
                    )
            for position, (row_id, name, village, town_hall) in enumerate(entries):
                if row_id is not None:
                    self.db.execute(
                        '''UPDATE accounts SET display_name=?,village=?,town_hall=?,scan_id=?,position=?
                           WHERE id=? AND serial=?''',
                        (name, village, town_hall, new_scan_id, position, row_id, serial),
                    )
                else:
                    self._upsert_account_row(serial, name, village, town_hall, new_scan_id, position)
            self.db.execute(
                '''UPDATE devices SET scan_id=?,scan_state=?,config_version=config_version+1
                   WHERE serial=?''',
                (new_scan_id, new_scan_state, serial),
            )
        return self.accounts(serial)

    def create(self, serial, start):
        run_id = uuid4().hex
        data = self._current(serial, start.config_version) if start else self.accounts(serial)
        if start and start.scan_id != data['scan_id']:
            raise Conflict('账号列表已变化，请刷新页面')
        kind = 'scan'
        queue = []
        loop_count = 1
        def _select_queue(target_ids, build_entry):
            selected = [
                build_entry(account, ordinal)
                for ordinal, account in enumerate(
                    (acc for acc in data['accounts'] if acc['id'] in target_ids),
                    start=1,
                )
            ]
            if len(selected) != len(target_ids):
                raise Conflict('所选账号不在当前设备的账号列表中，请刷新页面')
            return selected

        if isinstance(start, CwlMedalsStart):
            kind = 'cwl_medals'
            queue = _select_queue(
                set(start.account_ids),
                lambda account, ordinal: dict(
                    id=account['id'], name=account['name'], village=account['village'],
                    ordinal=ordinal, tasks=[kind],
                ),
            )
        elif isinstance(start, ClanWarStart):
            kind = 'clan_war'
            targets = [entry.model_dump() for entry in start.targets]
            by_id = {account['id']: account for account in data['accounts']}
            if any(account_id not in by_id for account_id in start.account_ids):
                raise Conflict('所选账号不在当前设备的账号列表中，请刷新页面')
            ordered_accounts = (
                [by_id[account_id] for account_id in start.account_ids]
                if start.custom_order
                else [acc for acc in data['accounts'] if acc['id'] in set(start.account_ids)]
            )
            queue = [
                dict(
                    id=account['id'], name=account['name'], village=account['village'],
                    ordinal=ordinal, tasks=[kind], targets=targets,
                    auto_start_index=start.auto_start_index,
                    restart_after_deploy=start.restart_after_deploy,
                    deploy_units=account['home']['deploy_units'],
                    siege_priority=account['home']['siege_priority'],
                    army_styles=account['home']['army_styles'],
                )
                for ordinal, account in enumerate(ordered_accounts, start=1)
            ]
        elif isinstance(start, DonateStart):
            kind = 'donate'
            loop_count = start.loop_count
            by_id = {entry.account_id: entry for entry in start.accounts}
            queue = _select_queue(
                by_id,
                lambda account, ordinal: dict(
                    account,
                    ordinal=ordinal,
                    tasks=[kind],
                    duration_minutes=by_id[account['id']].duration_minutes,
                    resource_threshold=start.resource_threshold,
                ),
            )
        elif start:
            kind = 'run'
            loop_count = start.loop_count
            queue = [
                dict(account, home=dict(account['home'], battles=1, ranked_battles=1))
                if account['home'].get('restart_after_deploy') else account
                for account in build_queue(data['accounts'])
            ]
        capture_dir = None
        capture_path = None
        screenshot_mode = self._screenshot_mode(serial)
        if self.captures_dir and screenshot_mode:
            capture_dir = f"{datetime.now():%Y%m%d_%H%M%S}_{kind}_{run_id[:8]}"
            capture_path = self.captures_dir / capture_dir
            capture_path.mkdir(parents=True, exist_ok=True)
        with self.db:
            self.db.execute(
                '''INSERT INTO runs(run_id,serial,kind,status,config_version,started_at,capture_dir)
                   VALUES (?,?,?,?,?,?,?)''',
                (run_id, serial, kind, 'running', data['config_version'], _now(), capture_dir),
            )
            for account in queue:
                ordinal = account['ordinal']
                self.db.execute(
                    '''INSERT INTO run_accounts(run_id,ordinal,account_id,target_name,config_snapshot,status,reason)
                       VALUES (?,?,?,?,?,?,NULL)''',
                    (run_id, ordinal, account['id'], account['name'], json.dumps(account), 'queued'),
                )
                self.db.executemany('INSERT INTO run_tasks(run_id,ordinal,task,status) VALUES (?,?,?,?)',
                                    [(run_id, ordinal, task, 'queued') for task in account['tasks']])
            if kind == 'cwl_medals':
                start_message = f'查看 {len(queue)} 个账号的联赛奖章，仅执行一轮'
            elif kind == 'clan_war':
                target_desc = '、'.join(f"{item['index']}号({item['direction']})" for item in targets)
                mode = f'从 {start.auto_start_index} 号自动补星，满星后' if start.auto_start_index else ''
                restart_tag = '，进攻后重进' if start.restart_after_deploy else ''
                start_message = f'部落战 · {len(queue)} 个账号（{mode}固定目标：{target_desc}{restart_tag}）'
            elif kind == 'donate':
                tags = ['无限循环' if loop_count is None else f'共 {loop_count} 轮']
                if start.resource_threshold is not None:
                    tags.append(f'资源低于 {start.resource_threshold}% 时进攻')
                else:
                    tags.append('不自动进攻')
                start_message = f'捐兵模式 · {len(queue)} 个账号（{"，".join(tags)}）'
            elif start:
                tags = []
                if loop_count is None:
                    tags.append('无限循环')
                elif loop_count > 1:
                    tags.append(f'共 {loop_count} 轮')
                suffix = f'（{"，".join(tags)}）' if tags else ''
                start_message = f'准备执行 {len(queue)} 个账号{suffix}'
            else:
                start_message = '开始检测账号'
            self._event(run_id, 'running', start_message)
        resolution = self.get_resolution(serial)
        # Match the current village against all saved names, including unselected lookalikes.
        directory = ([dict(name=a['name'], village=a['village']) for a in data['accounts']]
                     if kind in ('cwl_medals', 'donate', 'clan_war') else None)
        return dict(run_id=run_id, kind=kind, serial=serial, queue=queue, account_directory=directory,
                    loop_count=loop_count,
                    preserve_order=bool(isinstance(start, ClanWarStart) and start.custom_order),
                    resolution=list(resolution) if resolution else None,
                    capture_dir=capture_dir, errors_only=screenshot_mode == _ERRORS_ONLY,
                    capture_path=str(capture_path) if capture_path else None)

    def _append_log_file(self, run_id, timestamp, ordinal, task, state, message):
        if not self.captures_dir:
            return
        row = self.db.execute('SELECT capture_dir FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if not row or not row['capture_dir']:
            return
        folder = self.captures_dir / row['capture_dir']
        if not folder.is_dir():
            return
        account_name = None
        if ordinal is not None:
            acc = self.db.execute(
                'SELECT target_name FROM run_accounts WHERE run_id=? AND ordinal=?',
                (run_id, ordinal),
            ).fetchone()
            if acc:
                account_name = acc['target_name']
        line = _format_log_line(timestamp, account_name, task, state, message)
        try:
            with (folder / 'run.log').open('a', encoding='utf-8') as handle:
                handle.write(line + '\n')
        except OSError:
            pass

    def _event(self, run_id, state, message, ordinal=None, task=None, details=None):
        timestamp = _now()
        self.db.execute('''INSERT INTO run_events SELECT ?,COALESCE(MAX(seq),0)+1,?,?,?,?,?,?
                           FROM run_events WHERE run_id=?''',
                        (run_id, timestamp, ordinal, task, state, message, json.dumps(details), run_id))
        self._append_log_file(run_id, timestamp, ordinal, task, state, message)
        return timestamp

    def statistics(self):
        return statistics.summary(self.db, _now())

    def reset_weekly_capital(self):
        statistics.reset_capital(self.db, _now())
        return self.statistics()

    def record(self, run_id, state, message, ordinal=None, task=None, details=None):
        reason = message if state in ('failed', 'skipped', 'unverified', 'limit', 'partial', 'full') else None
        with self.db:
            timestamp = self._event(run_id, state, message, ordinal, task, details)
            values = details or {}
            statistics.record(self.db, run_id, ordinal, timestamp, task is None and state == 'running', values)
            if ordinal and any(key in values for key in ('resources', 'home_attacks', 'capital_attacks')):
                self.db.execute(
                    '''UPDATE run_accounts SET
                       resources=COALESCE(?, resources),
                       home_attacks=MAX(home_attacks, COALESCE(?, 0)),
                       capital_attacks=MAX(capital_attacks, COALESCE(?, 0))
                       WHERE run_id=? AND ordinal=?''',
                    (
                        json.dumps(values['resources']) if values.get('resources') is not None else None,
                        values.get('home_attacks'),
                        values.get('capital_attacks'),
                        run_id,
                        ordinal,
                    ),
                )
            if task and state != 'log':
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
        rows = self.db.execute(
            '''SELECT ordinal,account_id,target_name,config_snapshot,status,reason,resources,home_attacks,capital_attacks
               FROM run_accounts WHERE run_id=? ORDER BY ordinal''',
            (run_id,),
        )
        run['accounts'] = []
        for row in rows:
            item = dict(row, tasks=[])
            snapshot = json.loads(item.pop('config_snapshot') or '{}')
            item['village'] = snapshot.get('village')
            for field in ('skip_storage_ratio', 'capital_donate_threshold'):
                item[field] = snapshot.get(field, run[field])
            item['duration_minutes'] = snapshot.get('duration_minutes')
            item['resource_threshold'] = snapshot.get('resource_threshold')
            item['targets'] = snapshot.get('targets')
            if run['kind'] == 'clan_war':
                item['auto_start_index'] = snapshot.get('auto_start_index')
                item['restart_after_deploy'] = bool(snapshot.get('restart_after_deploy'))
            item['resources'] = json.loads(item['resources']) if item['resources'] else None
            item['home_attacks'] = item['home_attacks'] or 0
            item['capital_attacks'] = item['capital_attacks'] or 0
            run['accounts'].append(item)
        if run['kind'] == 'donate' and run['accounts']:
            run['resource_threshold'] = run['accounts'][0].get('resource_threshold')
        if run['kind'] == 'clan_war' and run['accounts']:
            run['targets'] = run['accounts'][0].get('targets')
            run['auto_start_index'] = run['accounts'][0].get('auto_start_index')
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

    def runs_for_device(self, serial, limit=50):
        if not self.has_device(serial):
            raise KeyError('设备不存在')
        rows = self.db.execute('''SELECT runs.*,
                (SELECT count(*) FROM run_events WHERE run_id=runs.run_id) AS event_count,
                (SELECT count(*) FROM run_accounts WHERE run_id=runs.run_id) AS account_count
                FROM runs WHERE serial=? ORDER BY started_at DESC LIMIT ?''', (serial, limit))
        return [dict(row) for row in rows]

    def run_by_capture_dir(self, dir_name):
        row = self.db.execute('SELECT * FROM runs WHERE capture_dir=?', (dir_name,)).fetchone()
        return dict(row) if row else None

    def clear_capture_dir(self, dir_name):
        with self.db:
            self.db.execute('UPDATE runs SET capture_dir=NULL WHERE capture_dir=?', (dir_name,))

    def format_run_log(self, run_id):
        run = self.info(run_id)
        names = {
            row['ordinal']: row['target_name']
            for row in self.db.execute(
                'SELECT ordinal, target_name FROM run_accounts WHERE run_id=?', (run_id,)
            )
        }
        kind_label = RUN_LABELS[run['kind']]
        lines = [
            f"# AutoClash {kind_label}日志 · {run['run_id']}",
            f"# 设备: {run['serial']} | 状态: {run['status']} | 开始: {_local_time(run['started_at'])}"
            + (f" | 结束: {_local_time(run['ended_at'])}" if run['ended_at'] else ''),
        ]
        if run.get('capture_dir'):
            lines.append(f"# 截图目录: {run['capture_dir']}")
        if run.get('reason'):
            lines.append(f"# 说明: {run['reason']}")
        lines.append('')
        rows = self.db.execute(
            'SELECT timestamp, ordinal, task, state, message FROM run_events WHERE run_id=? ORDER BY seq',
            (run_id,),
        )
        for row in rows:
            lines.append(_format_log_line(
                row['timestamp'],
                names.get(row['ordinal']),
                row['task'],
                row['state'],
                row['message'],
            ))
        return '\n'.join(lines) + '\n'
