"""Versioned search schema and transactional migration from the original per-group schema."""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from autoclash.search.catalog import DEFAULT_PLAYER_GROUPS

SCHEMA_VERSION = 7

_SYNC_LOGS = '''CREATE TABLE sync_logs (
    id INTEGER PRIMARY KEY,
    result TEXT NOT NULL,
    details TEXT NOT NULL
)'''

_CWL_WARS = '''CREATE TABLE IF NOT EXISTS cwl_wars (
    clan_tag TEXT NOT NULL,
    war_tag TEXT NOT NULL,
    season TEXT NOT NULL DEFAULT '',
    round_num INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    team_size INTEGER NOT NULL DEFAULT 0,
    start_time TEXT NOT NULL DEFAULT '',
    end_time TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    clan_name TEXT NOT NULL DEFAULT '',
    clan_level INTEGER NOT NULL DEFAULT 0,
    clan_badge_url TEXT,
    attacks INTEGER NOT NULL DEFAULT 0,
    stars INTEGER NOT NULL DEFAULT 0,
    destruction REAL NOT NULL DEFAULT 0,
    opponent_tag TEXT NOT NULL DEFAULT '',
    opponent_name TEXT NOT NULL DEFAULT '',
    opponent_level INTEGER NOT NULL DEFAULT 0,
    opponent_badge_url TEXT,
    opponent_attacks INTEGER NOT NULL DEFAULT 0,
    opponent_stars INTEGER NOT NULL DEFAULT 0,
    opponent_destruction REAL NOT NULL DEFAULT 0,
    PRIMARY KEY(clan_tag, war_tag)
)'''

_CWL_WARS_INDEX = (
    'CREATE INDEX IF NOT EXISTS idx_cwl_wars_clan_season '
    'ON cwl_wars(clan_tag, season DESC, round_num DESC)'
)

# Only these identifiers are interpolated into write and trend queries.
SNAPSHOT_METRICS = (
    'exp_level', 'town_hall', 'town_hall_weapon', 'builder_hall', 'war_stars', 'trophies',
    'best_trophies', 'legend_trophies', 'builder_base_trophies', 'best_builder_base_trophies',
    'donations', 'received', 'attack_wins', 'defense_wins', 'capital_gold',
    'home_heroes_sum', 'builder_heroes_sum',
)
SNAPSHOT_FIELDS = ('name', 'clan_name', 'clan_tag', *SNAPSHOT_METRICS)
PROFILE_FIELDS = (*SNAPSHOT_FIELDS, 'clan_badge_url', 'role', 'league_name', 'league_icon_url')

_TABLES = (
    _SYNC_LOGS,
    '''CREATE TABLE IF NOT EXISTS player_groups (
        key TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        is_system INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )''',
    '''CREATE TABLE IF NOT EXISTS clans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tag TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL DEFAULT '',
        level INTEGER NOT NULL DEFAULT 0,
        member_count INTEGER NOT NULL DEFAULT 0,
        war_league TEXT NOT NULL DEFAULT '',
        points INTEGER NOT NULL DEFAULT 0,
        builder_base_points INTEGER NOT NULL DEFAULT 0,
        capital_peak_level INTEGER NOT NULL DEFAULT 0,
        capital_points INTEGER NOT NULL DEFAULT 0,
        war_frequency TEXT NOT NULL DEFAULT '',
        war_win_streak INTEGER NOT NULL DEFAULT 0,
        war_wins INTEGER NOT NULL DEFAULT 0,
        war_losses INTEGER NOT NULL DEFAULT 0,
        war_ties INTEGER NOT NULL DEFAULT 0,
        location TEXT NOT NULL DEFAULT '',
        clan_type TEXT NOT NULL DEFAULT '',
        required_trophies INTEGER NOT NULL DEFAULT 0,
        required_builder_base_trophies INTEGER NOT NULL DEFAULT 0,
        required_townhall INTEGER NOT NULL DEFAULT 0,
        public_war_log INTEGER NOT NULL DEFAULT 0,
        description TEXT NOT NULL DEFAULT '',
        badge_url TEXT,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT
    )''',
    '''CREATE TABLE IF NOT EXISTS clan_snapshots (
        tag TEXT NOT NULL,
        snapshot_date TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        level INTEGER NOT NULL DEFAULT 0,
        member_count INTEGER NOT NULL DEFAULT 0,
        points INTEGER NOT NULL DEFAULT 0,
        builder_base_points INTEGER NOT NULL DEFAULT 0,
        capital_peak_level INTEGER NOT NULL DEFAULT 0,
        capital_points INTEGER NOT NULL DEFAULT 0,
        war_win_streak INTEGER NOT NULL DEFAULT 0,
        war_wins INTEGER NOT NULL DEFAULT 0,
        war_losses INTEGER NOT NULL DEFAULT 0,
        war_ties INTEGER NOT NULL DEFAULT 0,
        payload_json TEXT NOT NULL DEFAULT '{}',
        recorded_at TEXT NOT NULL,
        PRIMARY KEY(tag, snapshot_date)
    )''',
    '''CREATE TABLE IF NOT EXISTS war_logs (
        clan_tag TEXT NOT NULL,
        end_time TEXT NOT NULL,
        end_date TEXT NOT NULL DEFAULT '',
        clan_name TEXT NOT NULL DEFAULT '',
        clan_level INTEGER NOT NULL DEFAULT 0,
        clan_badge_url TEXT,
        opponent_name TEXT NOT NULL DEFAULT '',
        opponent_tag TEXT NOT NULL DEFAULT '',
        opponent_level INTEGER NOT NULL DEFAULT 0,
        opponent_badge_url TEXT,
        result TEXT NOT NULL DEFAULT '',
        team_size INTEGER NOT NULL DEFAULT 0,
        attacks_per_member INTEGER NOT NULL DEFAULT 2,
        attacks INTEGER NOT NULL DEFAULT 0,
        stars INTEGER NOT NULL DEFAULT 0,
        destruction REAL NOT NULL DEFAULT 0,
        opponent_stars INTEGER NOT NULL DEFAULT 0,
        opponent_destruction REAL NOT NULL DEFAULT 0,
        exp_earned INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(clan_tag, end_time)
    )''',
    _CWL_WARS,
    '''CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )''',
    '''CREATE TABLE player_payloads (
        id INTEGER PRIMARY KEY,
        digest BLOB NOT NULL,
        payload_json TEXT NOT NULL
    )''',
    '''CREATE TABLE players (
        tag TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        exp_level INTEGER NOT NULL DEFAULT 0,
        town_hall INTEGER NOT NULL DEFAULT 0,
        town_hall_weapon INTEGER NOT NULL DEFAULT 0,
        builder_hall INTEGER NOT NULL DEFAULT 0,
        clan_name TEXT,
        clan_tag TEXT,
        clan_badge_url TEXT,
        role TEXT,
        war_stars INTEGER NOT NULL DEFAULT 0,
        trophies INTEGER NOT NULL DEFAULT 0,
        best_trophies INTEGER NOT NULL DEFAULT 0,
        legend_trophies INTEGER NOT NULL DEFAULT 0,
        league_name TEXT NOT NULL DEFAULT '',
        league_icon_url TEXT,
        builder_base_trophies INTEGER NOT NULL DEFAULT 0,
        best_builder_base_trophies INTEGER NOT NULL DEFAULT 0,
        donations INTEGER NOT NULL DEFAULT 0,
        received INTEGER NOT NULL DEFAULT 0,
        attack_wins INTEGER NOT NULL DEFAULT 0,
        defense_wins INTEGER NOT NULL DEFAULT 0,
        capital_gold INTEGER NOT NULL DEFAULT 0,
        home_heroes_sum INTEGER NOT NULL DEFAULT 0,
        builder_heroes_sum INTEGER NOT NULL DEFAULT 0,
        payload_id INTEGER REFERENCES player_payloads(id),
        updated_at TEXT
    )''',
    '''CREATE TABLE player_group_members (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tag TEXT NOT NULL REFERENCES players(tag),
        group_type TEXT NOT NULL REFERENCES player_groups(key) ON DELETE CASCADE,
        email TEXT,
        bind_date TEXT,
        note TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(tag, group_type)
    )''',
    '''CREATE TABLE clan_members (
        clan_tag TEXT NOT NULL REFERENCES clans(tag) ON DELETE CASCADE,
        tag TEXT NOT NULL REFERENCES players(tag),
        PRIMARY KEY(clan_tag, tag)
    )''',
    '''CREATE TABLE player_snapshots (
        tag TEXT NOT NULL,
        group_type TEXT NOT NULL REFERENCES player_groups(key) ON DELETE CASCADE,
        snapshot_date TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        exp_level INTEGER NOT NULL DEFAULT 0,
        town_hall INTEGER NOT NULL DEFAULT 0,
        town_hall_weapon INTEGER NOT NULL DEFAULT 0,
        builder_hall INTEGER NOT NULL DEFAULT 0,
        clan_name TEXT,
        clan_tag TEXT,
        war_stars INTEGER NOT NULL DEFAULT 0,
        trophies INTEGER NOT NULL DEFAULT 0,
        best_trophies INTEGER NOT NULL DEFAULT 0,
        legend_trophies INTEGER NOT NULL DEFAULT 0,
        builder_base_trophies INTEGER NOT NULL DEFAULT 0,
        best_builder_base_trophies INTEGER NOT NULL DEFAULT 0,
        donations INTEGER NOT NULL DEFAULT 0,
        received INTEGER NOT NULL DEFAULT 0,
        attack_wins INTEGER NOT NULL DEFAULT 0,
        defense_wins INTEGER NOT NULL DEFAULT 0,
        capital_gold INTEGER NOT NULL DEFAULT 0,
        home_heroes_sum INTEGER NOT NULL DEFAULT 0,
        builder_heroes_sum INTEGER NOT NULL DEFAULT 0,
        payload_id INTEGER REFERENCES player_payloads(id),
        recorded_at TEXT NOT NULL,
        PRIMARY KEY(group_type, tag, snapshot_date)
    ) WITHOUT ROWID''',
)

_INDEXES = (
    'CREATE INDEX IF NOT EXISTS idx_war_logs_clan_end ON war_logs(clan_tag, end_time DESC)',
    _CWL_WARS_INDEX,
    'CREATE INDEX idx_group_members_order ON player_group_members(group_type, id)',
    'CREATE INDEX idx_clan_members_tag ON clan_members(tag)',
    'CREATE INDEX idx_payload_digest ON player_payloads(digest)',
    'CREATE INDEX idx_player_payload ON players(payload_id)',
    'CREATE INDEX idx_snapshot_payload ON player_snapshots(payload_id)',
    'CREATE INDEX idx_snapshot_group_date ON player_snapshots(group_type, snapshot_date)',
    'CREATE INDEX idx_snapshot_date ON player_snapshots(snapshot_date)',
)


def payload_id(db: sqlite3.Connection, text: str) -> int:
    """Share immutable player detail JSON. Always compare the full text on a digest hit."""
    digest = hashlib.sha256(text.encode('utf-8')).digest()
    row = db.execute(
        'SELECT id FROM player_payloads WHERE digest=? AND payload_json=?', (digest, text),
    ).fetchone()
    if row:
        return row[0]
    return db.execute('INSERT INTO player_payloads(digest, payload_json) VALUES (?, ?)', (digest, text)).lastrowid


def _create_membership_triggers(db: sqlite3.Connection) -> None:
    # Only discard never-fetched placeholders. History uses the same profile as groups.
    for table in ('player_group_members', 'clan_members'):
        db.execute(f'DROP TRIGGER IF EXISTS cleanup_{table}')
        db.execute(f'''CREATE TRIGGER cleanup_{table} AFTER DELETE ON {table}
            BEGIN
                DELETE FROM players WHERE tag=OLD.tag AND updated_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM player_group_members WHERE tag=OLD.tag)
                  AND NOT EXISTS (SELECT 1 FROM clan_members WHERE tag=OLD.tag);
            END''')


def _create_cleanup_triggers(db: sqlite3.Connection) -> None:
    _create_membership_triggers(db)
    for table in ('players', 'player_snapshots'):
        for event, action in (('remove', 'DELETE'), ('change', 'UPDATE OF payload_id')):
            db.execute(f'''CREATE TRIGGER cleanup_{table}_{event} AFTER {action} ON {table}
                WHEN OLD.payload_id IS NOT NULL
                BEGIN
                    DELETE FROM player_payloads WHERE id=OLD.payload_id
                      AND NOT EXISTS (SELECT 1 FROM players WHERE payload_id=OLD.payload_id)
                      AND NOT EXISTS (SELECT 1 FROM player_snapshots WHERE payload_id=OLD.payload_id);
                END''')


def _backup(path: Path) -> None:
    # A separate reader can take an online backup while the upgrade holds a reserved write lock.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + '.v0-', suffix='.bak', delete=False) as f:
        target = Path(f.name)
    try:
        with (
            closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as source,
            closing(sqlite3.connect(target)) as backup,
        ):
            source.backup(backup)
            if backup.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('查询数据库备份校验失败')
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _copy_legacy(db: sqlite3.Connection, now: str) -> None:
    # Pre-custom-group installations can still have a robot group or historical-only tags.
    for key, in db.execute('''SELECT group_type FROM old_players UNION SELECT group_type FROM old_player_snapshots
                              EXCEPT SELECT key FROM player_groups'''):
        db.execute('INSERT INTO player_groups(key, name, position, created_at) VALUES (?, ?, 100, ?)',
                   (key, f'恢复分组 {key}', now))

    # Rank small identifiers only; do not sort or duplicate the JSON blobs.
    winners = db.execute('''
        SELECT source, rid FROM (
            SELECT source, rid, ROW_NUMBER() OVER (
                PARTITION BY tag ORDER BY updated_at DESC, source DESC, rid DESC
            ) AS rank FROM (
                SELECT tag, updated_at, 1 AS source, id AS rid FROM old_players
                UNION ALL
                SELECT tag, updated_at, 0, rowid FROM old_clan_members
            )
        ) WHERE rank=1''')
    fields = ('tag', *PROFILE_FIELDS, 'payload_id', 'updated_at')
    insert = f"INSERT INTO players({', '.join(fields)}) VALUES ({', '.join(':' + f for f in fields)})"
    for source, rid in winners:
        table = 'old_players' if source else 'old_clan_members'
        row = dict(db.execute(f'SELECT * FROM {table} WHERE rowid=?', (rid,)).fetchone())
        row['payload_id'] = payload_id(db, row.pop('payload_json'))
        db.execute(insert, row)

    db.execute('''INSERT INTO player_group_members(id, tag, group_type, email, bind_date, note, created_at)
                  SELECT id, tag, group_type, email, bind_date, note, created_at FROM old_players''')
    db.execute('INSERT INTO clan_members(clan_tag, tag) SELECT clan_tag, tag FROM old_clan_members')

    # Two groups may have observed different values on the same day. Preserve both.
    fields = ('tag', 'group_type', 'snapshot_date', *SNAPSHOT_FIELDS, 'payload_id', 'recorded_at')
    insert = f"INSERT INTO player_snapshots({', '.join(fields)}) VALUES ({', '.join(':' + f for f in fields)})"
    for record in db.execute('SELECT * FROM old_player_snapshots'):
        row = dict(record)
        row['payload_id'] = payload_id(db, row.pop('payload_json'))
        db.execute(insert, row)

    for old, new in (('players', 'player_group_members'), ('clan_members', 'clan_members'),
                     ('player_snapshots', 'player_snapshots')):
        if db.execute(f'SELECT (SELECT COUNT(*) FROM old_{old}) != (SELECT COUNT(*) FROM {new})').fetchone()[0]:
            raise RuntimeError(f'查询数据库迁移记录数不一致：{old}')
        db.execute(f'DROP TABLE old_{old}')


def _create_player_history(db: sqlite3.Connection) -> None:
    # Legacy browser entries can have a name and tag without a matching profile.
    db.execute('''CREATE TABLE IF NOT EXISTS player_history (
        tag TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL,
        clan_name TEXT,
        clan_tag TEXT,
        town_hall INTEGER,
        trophies INTEGER,
        created_at TEXT,
        updated_at TEXT
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_history_time ON player_history(updated_at DESC, tag)')
    # Include former members whose only remaining record is a daily snapshot.
    db.execute('''INSERT OR IGNORE INTO player_history(tag, name, clan_name, clan_tag, town_hall, trophies, updated_at)
                  SELECT tag, name, clan_name, clan_tag, town_hall, trophies, updated_at FROM (
                      SELECT tag, name, clan_name, clan_tag, town_hall, trophies, updated_at
                      FROM players WHERE updated_at IS NOT NULL
                      UNION ALL
                      SELECT tag, name, clan_name, clan_tag, town_hall, trophies, recorded_at
                      FROM player_snapshots
                  ) ORDER BY updated_at DESC''')


def _add_history_first_seen(db: sqlite3.Connection) -> None:
    """Track when each historical player or clan was first recorded."""
    if 'created_at' not in {row[1] for row in db.execute('PRAGMA table_info(player_history)')}:
        db.execute('ALTER TABLE player_history ADD COLUMN created_at TEXT')
    if 'created_at' not in {row[1] for row in db.execute('PRAGMA table_info(clans)')}:
        db.execute("ALTER TABLE clans ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
    db.execute('''
        UPDATE player_history
        SET created_at = (
            SELECT MIN(ts) FROM (
                SELECT created_at AS ts FROM player_group_members
                WHERE tag = player_history.tag AND created_at IS NOT NULL
                UNION ALL
                SELECT recorded_at AS ts FROM player_snapshots
                WHERE tag = player_history.tag AND recorded_at IS NOT NULL
                UNION ALL
                SELECT updated_at AS ts FROM players
                WHERE tag = player_history.tag AND updated_at IS NOT NULL
                UNION ALL
                SELECT player_history.updated_at AS ts WHERE player_history.updated_at IS NOT NULL
            )
        )
        WHERE created_at IS NULL
    ''')
    db.execute('''
        UPDATE clans
        SET created_at = COALESCE((
            SELECT MIN(ts) FROM (
                SELECT clans.created_at AS ts WHERE clans.created_at IS NOT NULL AND clans.created_at != ''
                UNION ALL
                SELECT recorded_at AS ts FROM clan_snapshots
                WHERE tag = clans.tag AND recorded_at IS NOT NULL
                UNION ALL
                SELECT clans.updated_at AS ts WHERE clans.updated_at IS NOT NULL
            )
        ), clans.created_at)
        WHERE EXISTS (SELECT 1 FROM clan_snapshots WHERE tag = clans.tag AND recorded_at IS NOT NULL)
           OR (updated_at IS NOT NULL AND (created_at IS NULL OR created_at = '' OR updated_at < created_at))
    ''')


def _restore_history_profiles(db: sqlite3.Connection) -> None:
    # Recover former members from their latest snapshot without duplicating the payload.
    fields = ', '.join((*SNAPSHOT_FIELDS, 'payload_id'))
    db.execute(f'''INSERT INTO players(tag, {fields}, updated_at)
                   SELECT tag, {fields}, recorded_at FROM (
                       SELECT s.*, ROW_NUMBER() OVER (
                           PARTITION BY s.tag ORDER BY s.recorded_at DESC, s.group_type, s.snapshot_date DESC
                       ) AS rank
                       FROM player_snapshots s LEFT JOIN players p ON p.tag=s.tag
                       WHERE p.updated_at IS NULL
                   ) WHERE rank=1
                   ON CONFLICT(tag) DO UPDATE SET
                       ({fields}, updated_at) = ({', '.join('excluded.' + f for f in SNAPSHOT_FIELDS)},
                                                 excluded.payload_id, excluded.updated_at)''')


def _create_clan_follows(db: sqlite3.Connection) -> None:
    # Keep one shared profile per tag. A new follow gets a fresh ID so that
    # responses from an earlier subscription cannot overwrite it.
    db.execute('''CREATE TABLE IF NOT EXISTS clan_follows (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tag TEXT NOT NULL UNIQUE REFERENCES clans(tag) ON DELETE CASCADE
    )''')
    db.execute('INSERT OR IGNORE INTO clan_follows(id, tag) SELECT id, tag FROM clans')
    if 'updated_at' not in {row[1] for row in db.execute('PRAGMA table_info(clans)')}:
        db.execute('ALTER TABLE clans ADD COLUMN updated_at TEXT')
    if db.execute('SELECT 1 FROM clan_snapshots LIMIT 1').fetchone():
        fields = '''tag, name, level, member_count, points, builder_base_points, capital_peak_level,
                    capital_points, war_win_streak, war_wins, war_losses, war_ties, payload_json'''
        db.execute(f'''INSERT OR IGNORE INTO clans({fields}, created_at, updated_at)
                       SELECT {fields}, recorded_at, recorded_at FROM clan_snapshots
                       ORDER BY recorded_at DESC''')


def initialize(db: sqlite3.Connection, path: Path | None) -> None:
    """Create or migrate the whole schema atomically, including DDL and version changes."""
    db.execute('PRAGMA foreign_keys = ON')
    with db:
        db.execute('BEGIN IMMEDIATE')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version in (1, 2, 3, 4, 5, 6):
            if version == 1:
                db.execute(_SYNC_LOGS)
            if version < 3:
                _create_player_history(db)
            if version < 4:
                _restore_history_profiles(db)
                _create_membership_triggers(db)
            if version < 5:
                _create_clan_follows(db)
            if version < 6:
                _add_history_first_seen(db)
            if version < 7:
                db.execute(_CWL_WARS)
                db.execute(_CWL_WARS_INDEX)
            db.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')
            return
        if version != 0:
            raise RuntimeError(f'不支持的查询数据库版本：{version}')
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        legacy = bool(tables - {'sqlite_sequence'})
        if legacy:
            if not {'players', 'player_snapshots', 'clan_members', 'clans'} <= tables or 'player_group_members' in tables:
                raise RuntimeError('无法识别旧查询数据库结构，未执行迁移。')
            if path is not None:
                _backup(path)
            for name in ('players', 'clan_members', 'player_snapshots'):
                db.execute(f'ALTER TABLE {name} RENAME TO old_{name}')
        for statement in (*_TABLES, *_INDEXES):
            db.execute(statement)
        now = datetime.now(timezone.utc).isoformat()
        db.executemany(
            'INSERT OR IGNORE INTO player_groups(key, name, is_system, position, created_at) VALUES (?, ?, 1, ?, ?)',
            [(key, name, i, now) for i, (key, name) in enumerate(DEFAULT_PLAYER_GROUPS)],
        )
        if legacy:
            _copy_legacy(db, now)
            _restore_history_profiles(db)
        _create_player_history(db)
        _create_clan_follows(db)
        _add_history_first_seen(db)
        _create_cleanup_triggers(db)
        if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise RuntimeError('查询数据库迁移后存在无效关联，已取消迁移。')
        db.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')

    if legacy and path is not None:
        # VACUUM cannot run in the migration transaction. A failure here only
        # leaves reusable pages, not an incomplete migration.
        try:
            db.execute('VACUUM')
        except sqlite3.OperationalError:
            logging.warning('查询数据库已迁移，未能压缩空闲页。', exc_info=True)
