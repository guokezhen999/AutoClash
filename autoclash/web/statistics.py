import json
from datetime import datetime, timedelta, timezone

from autoclash.runner.capture import read_manifest


def _save_medals(db, name, timestamp, balance):
    if type(balance) is int and 0 <= balance <= 2**63 - 1:
        db.execute('''INSERT INTO account_medals(name, raid_medals, medals_updated_at) VALUES (?, ?, ?)
                      ON CONFLICT(name) DO UPDATE SET raid_medals=excluded.raid_medals,
                          medals_updated_at=excluded.medals_updated_at
                      WHERE excluded.medals_updated_at >= account_medals.medals_updated_at''',
                   (name, balance, timestamp))


def _save_gems(db, name, timestamp, gems):
    if type(gems) is int and 0 <= gems <= 2**63 - 1:
        db.execute('''INSERT INTO account_gems(name, gems, gems_updated_at) VALUES (?, ?, ?)
                      ON CONFLICT(name) DO UPDATE SET gems=excluded.gems,
                          gems_updated_at=excluded.gems_updated_at
                      WHERE excluded.gems_updated_at >= account_gems.gems_updated_at''',
                   (name, gems, timestamp))


def _extract_gems(values):
    if 'gems' in values:
        return values.get('gems')
    resources = values.get('resources')
    if isinstance(resources, dict):
        entry = resources.get('gems')
        return entry.get('amount') if isinstance(entry, dict) else entry
    return None


def _initialize_medals(db, captures_dir):
    if db.execute('PRAGMA table_info(account_medals)').fetchone():
        return
    db.execute('''CREATE TABLE account_medals (
        name TEXT PRIMARY KEY, raid_medals INTEGER NOT NULL, medals_updated_at TEXT NOT NULL)''')
    if not captures_dir:
        return
    root = captures_dir.resolve()
    for run in db.execute("SELECT capture_dir FROM runs WHERE kind='run' AND capture_dir IS NOT NULL"):
        folder = (root / run['capture_dir']).resolve()
        if folder.parent != root:
            continue
        for entry in read_manifest(folder):
            if entry.get('task') != 'buy' or entry.get('state') != 'SHOP':
                continue
            name = entry.get('account')
            details = entry.get('details')
            if not isinstance(name, str) or not name or not isinstance(details, dict):
                continue
            try:
                timestamp = datetime.fromisoformat(entry.get('time')).astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError):
                continue
            _save_medals(db, name, timestamp, details.get('balance'))


def _append(db, name, timestamp, started, home, capital):
    if started or home or capital:
        db.execute('''INSERT INTO account_activity(name, timestamp, executions, home, capital)
                      VALUES (?, ?, ?, ?, ?)''', (name, timestamp, started, home, capital))


def initialize(db, captures_dir=None):
    db.execute('''CREATE TABLE IF NOT EXISTS account_activity (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, timestamp TEXT NOT NULL,
        executions INTEGER NOT NULL, home INTEGER NOT NULL, capital INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS statistics_state (
        id INTEGER PRIMARY KEY, reset_at TEXT, reset_after INTEGER NOT NULL DEFAULT 0)''')
    first_import = db.execute('INSERT OR IGNORE INTO statistics_state(id) VALUES (1)').rowcount
    db.execute('''CREATE TABLE IF NOT EXISTS account_cwl_medals (
        name TEXT PRIMARY KEY, cwl_medals INTEGER NOT NULL, cwl_medals_updated_at TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS account_gems (
        name TEXT PRIMARY KEY, gems INTEGER NOT NULL, gems_updated_at TEXT NOT NULL)''')
    _initialize_medals(db, captures_dir)
    if not first_import:
        return

    for account in db.execute('''SELECT a.*, COALESCE(r.ended_at, r.started_at) AS recorded_at
                                 FROM run_accounts a JOIN runs r USING(run_id) WHERE r.kind='run' '''):
        home = capital = 0
        events = db.execute('''SELECT timestamp, task, state, details FROM run_events
                               WHERE run_id=? AND ordinal=? AND ((task IS NULL AND state='running')
                               OR details LIKE '%_attacks%') ORDER BY seq''',
                            (account['run_id'], account['ordinal']))
        for event in events:
            values = json.loads(event['details'] or 'null') or {}
            new_home = max(home, values.get('home_attacks', 0))
            new_capital = max(capital, values.get('capital_attacks', 0))
            started = event['task'] is None and event['state'] == 'running'
            _append(db, account['target_name'], event['timestamp'], started, new_home - home, new_capital - capital)
            home, capital = new_home, new_capital
        _append(db, account['target_name'], account['recorded_at'], False,
                max(0, (account['home_attacks'] or 0) - home), max(0, (account['capital_attacks'] or 0) - capital))


def record(db, run_id, ordinal, timestamp, started, values):
    gems = _extract_gems(values)
    if not ordinal or not (started or gems is not None
                           or values.keys() & {'home_attacks', 'capital_attacks', 'raid_medals', 'cwl_medals'}):
        return
    previous = db.execute('''SELECT target_name, home_attacks, capital_attacks, kind
                             FROM run_accounts JOIN runs USING(run_id)
                             WHERE run_id=? AND ordinal=?''', (run_id, ordinal)).fetchone()
    if not previous:
        return
    _save_gems(db, previous['target_name'], timestamp, gems)
    if previous['kind'] == 'cwl_medals':
        balance = values.get('cwl_medals')
        if type(balance) is int and 0 <= balance <= 2500:
            db.execute('''INSERT INTO account_cwl_medals(name, cwl_medals, cwl_medals_updated_at)
                          VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE SET cwl_medals=excluded.cwl_medals,
                              cwl_medals_updated_at=excluded.cwl_medals_updated_at
                          WHERE excluded.cwl_medals_updated_at >= account_cwl_medals.cwl_medals_updated_at''',
                       (previous['target_name'], balance, timestamp))
        return
    _save_medals(db, previous['target_name'], timestamp, values.get('raid_medals'))
    _append(db, previous['target_name'], timestamp, started,
            max(0, values.get('home_attacks', 0) - previous['home_attacks']),
            max(0, values.get('capital_attacks', 0) - previous['capital_attacks']))


def reset_capital(db, timestamp):
    with db:
        db.execute('''UPDATE statistics_state SET reset_at=?,
                      reset_after=COALESCE((SELECT MAX(id) FROM account_activity), 0) WHERE id=1''',
                   (timestamp,))


def summary(db, timestamp):
    local = datetime.fromisoformat(timestamp).astimezone().replace(tzinfo=None)
    friday = local - timedelta(days=(local.weekday() - 4) % 7)
    start = friday.replace(hour=15, minute=0, second=0, microsecond=0)
    if local < start:
        start -= timedelta(weeks=1)
    end = start + timedelta(weeks=1)
    state = db.execute('SELECT reset_at, reset_after FROM statistics_state WHERE id=1').fetchone()
    rows = db.execute('''WITH totals AS (
            SELECT name, SUM(executions) AS executions, SUM(home) AS home_attacks,
                   SUM(capital) AS capital_attacks,
                   SUM(CASE WHEN timestamp>=? AND timestamp<? AND id>? THEN capital ELSE 0 END) AS weekly_capital,
                   MAX(CASE WHEN executions=1 THEN timestamp END) AS last_execution
            FROM account_activity GROUP BY name
        ), villages AS (
            SELECT display_name AS name, MAX(NULLIF(TRIM(village), '')) AS village
            FROM accounts JOIN devices USING(serial, scan_id) GROUP BY display_name
        ), names AS (
            SELECT name FROM villages
            UNION SELECT name FROM totals
            UNION SELECT name FROM account_medals
            UNION SELECT name FROM account_cwl_medals
            UNION SELECT name FROM account_gems
        )
        SELECT name, village, COALESCE(executions, 0) AS executions, COALESCE(home_attacks, 0) AS home_attacks,
               COALESCE(capital_attacks, 0) AS capital_attacks, COALESCE(weekly_capital, 0) AS weekly_capital,
               last_execution, raid_medals, medals_updated_at, cwl_medals, cwl_medals_updated_at,
               gems, gems_updated_at FROM names
        LEFT JOIN villages USING(name) LEFT JOIN totals USING(name)
        LEFT JOIN account_medals USING(name) LEFT JOIN account_cwl_medals USING(name)
        LEFT JOIN account_gems USING(name)
        ORDER BY name COLLATE NOCASE''',
                      (start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat(),
                       state['reset_after']))
    return dict(week_start=start.isoformat(timespec='minutes'), week_end=end.isoformat(timespec='minutes'),
                reset_at=state['reset_at'], accounts=[dict(row) for row in rows])
