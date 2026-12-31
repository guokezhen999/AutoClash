"""SQLite storage for shared player profiles, group memberships, snapshots and clan history."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from autoclash.search.normalize import extract_metric_value, normalize_tag
from autoclash.search.schema import PROFILE_FIELDS, SNAPSHOT_FIELDS, SNAPSHOT_METRICS, initialize, payload_id

SYNC_LOG_LIMIT = 100
DEFAULT_MIN_UPDATE_MINUTES = 15

_GROUP_PLAYERS = f"""
    SELECT m.*, p.updated_at, d.payload_json,
           EXISTS(SELECT 1 FROM clans c WHERE c.tag=p.clan_tag AND c.updated_at IS NOT NULL) AS clan_in_db,
           {', '.join('p.' + field for field in PROFILE_FIELDS)}
    FROM player_group_members m JOIN players p ON p.tag=m.tag
    LEFT JOIN player_payloads d ON d.id=p.payload_id
"""
_CLANS = 'SELECT c.*, f.id AS follow_id FROM clans c LEFT JOIN clan_follows f ON f.tag=c.tag'
_CLAN_HISTORY = "c.updated_at IS NOT NULL OR c.name != ''"
_CLAN_PLAYERS = f"""
    SELECT m.clan_tag, m.tag, p.updated_at, d.payload_json,
           EXISTS(SELECT 1 FROM clans c WHERE c.tag=m.clan_tag AND c.updated_at IS NOT NULL) AS clan_in_db,
           {', '.join('p.' + field for field in PROFILE_FIELDS if field != 'clan_tag')}
    FROM clan_members m JOIN players p ON p.tag=m.tag
    LEFT JOIN player_payloads d ON d.id=p.payload_id
"""


def _upsert_sql(table: str, keys: tuple[str, ...], fields: tuple[str, ...]) -> str:
    """Build write statements once from the schema's fixed column lists."""
    columns = (*keys, *fields)
    return (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET "
        + ', '.join(f'{field}=excluded.{field}' for field in fields)
    )


_SAVE_PROFILE = _upsert_sql('players', ('tag',), (*PROFILE_FIELDS, 'payload_id', 'updated_at'))
_HISTORY_FIELDS = ('name', 'clan_name', 'clan_tag', 'town_hall', 'trophies', 'created_at', 'updated_at')
_SAVE_HISTORY = (
    'INSERT INTO player_history (tag, name, clan_name, clan_tag, town_hall, trophies, created_at, updated_at) '
    'VALUES (:tag, :name, :clan_name, :clan_tag, :town_hall, :trophies, :updated_at, :updated_at) '
    'ON CONFLICT (tag) DO UPDATE SET '
    'name=excluded.name, clan_name=excluded.clan_name, clan_tag=excluded.clan_tag, '
    'town_hall=excluded.town_hall, trophies=excluded.trophies, '
    'created_at=COALESCE(player_history.created_at, excluded.created_at), '
    'updated_at=excluded.updated_at'
)
_HISTORY_PLAYERS = f"""
    SELECT h.*, d.payload_json,
           EXISTS(SELECT 1 FROM clans c WHERE c.tag=h.clan_tag AND c.updated_at IS NOT NULL) AS clan_in_db,
           {', '.join('p.' + f for f in PROFILE_FIELDS if f not in _HISTORY_FIELDS)}
    FROM player_history h
    LEFT JOIN players p ON p.tag=h.tag AND p.updated_at IS NOT NULL
    LEFT JOIN player_payloads d ON d.id=p.payload_id
    ORDER BY h.updated_at DESC, h.tag
"""
_SAVE_SNAPSHOT = _upsert_sql(
    'player_snapshots', ('group_type', 'tag', 'snapshot_date'), (*SNAPSHOT_FIELDS, 'payload_id', 'recorded_at'),
)
_SAVE_CLAN_SNAPSHOT = _upsert_sql(
    'clan_snapshots', ('tag', 'snapshot_date'),
    ('name', 'level', 'member_count', 'points', 'builder_base_points', 'capital_peak_level',
     'capital_points', 'war_win_streak', 'war_wins', 'war_losses', 'war_ties', 'payload_json', 'recorded_at'),
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _within_interval(updated_at: str | None, now: datetime, minutes: int) -> bool:
    if not updated_at:
        return False
    try:
        age = now - datetime.fromisoformat(updated_at)
    except (ValueError, TypeError):
        return False
    return 0 <= age.total_seconds() < minutes * 60


def _today_local() -> str:
    return datetime.now().astimezone().strftime('%Y-%m-%d')


def _row_to_player(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_payload = data.pop('payload_json', '{}')
    try:
        data['payload'] = json.loads(raw_payload or '{}')
    except ValueError:
        data['payload'] = {}
    if 'clan_in_db' in data:
        data['clan_in_db'] = bool(data['clan_in_db'])
    return data


def _row_to_clan(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_payload = data.pop('payload_json', '{}')
    try:
        data['payload'] = json.loads(raw_payload or '{}')
    except ValueError:
        data['payload'] = {}
    data['public_war_log'] = bool(data.get('public_war_log'))
    follow_id = data.pop('follow_id')
    data['followed'] = follow_id is not None
    if follow_id is not None:
        data['id'] = follow_id
    return data


class SearchStore:
    """Dedicated SQLite store for Clash of Clans players, clans, daily snapshots, and war logs."""

    def __init__(self, path: Path | str):
        self.path = Path(path) if path != ':memory:' else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        try:
            initialize(self.db, self.path)
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    # ---------- Groups ----------
    def _validate_group(self, group_type: str) -> str:
        row = self.db.execute('SELECT key FROM player_groups WHERE key=?', (group_type,)).fetchone()
        if not row:
            raise KeyError(f'玩家分组不存在：{group_type}')
        return group_type

    def list_groups(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            '''SELECT g.key, g.name, g.is_system, g.position, g.created_at,
                      COUNT(p.id) AS player_count
               FROM player_groups g
               LEFT JOIN player_group_members p ON p.group_type = g.key
               GROUP BY g.key
               ORDER BY g.position ASC, g.created_at ASC'''
        ).fetchall()
        return [
            {
                'key': r['key'],
                'name': r['name'],
                'is_system': bool(r['is_system']),
                'position': r['position'],
                'count': r['player_count'],
            }
            for r in rows
        ]

    def get_group(self, key: str) -> dict[str, Any] | None:
        row = self.db.execute(
            '''SELECT g.key, g.name, g.is_system, g.position, COUNT(p.id) AS player_count
               FROM player_groups g
               LEFT JOIN player_group_members p ON p.group_type = g.key
               WHERE g.key=?
               GROUP BY g.key''',
            (key,),
        ).fetchone()
        if not row:
            return None
        return {
            'key': row['key'],
            'name': row['name'],
            'is_system': bool(row['is_system']),
            'position': row['position'],
            'count': row['player_count'],
        }

    def create_group(self, name: str) -> dict[str, Any]:
        clean = (name or '').strip()
        if not clean:
            raise ValueError('分组名称不能为空')
        if len(clean) > 32:
            raise ValueError('分组名称不能超过 32 个字符')
        existing = self.db.execute('SELECT 1 FROM player_groups WHERE name=?', (clean,)).fetchone()
        if existing:
            raise ValueError(f'分组「{clean}」已存在')
        max_pos = self.db.execute('SELECT COALESCE(MAX(position), 0) FROM player_groups').fetchone()[0]
        key = f'g_{uuid4().hex[:8]}'
        with self.db:
            self.db.execute(
                '''INSERT INTO player_groups(key, name, is_system, position, created_at)
                   VALUES (?, ?, 0, ?, ?)''',
                (key, clean, max_pos + 1, _now_iso()),
            )
        return self.get_group(key)  # type: ignore[return-value]

    def rename_group(self, key: str, new_name: str) -> dict[str, Any]:
        group = self.get_group(key)
        if not group:
            raise KeyError(f'玩家分组不存在：{key}')
        if group['is_system']:
            raise ValueError('系统内置分组不允许重命名')
        clean = (new_name or '').strip()
        if not clean:
            raise ValueError('分组名称不能为空')
        if len(clean) > 32:
            raise ValueError('分组名称不能超过 32 个字符')
        conflict = self.db.execute(
            'SELECT 1 FROM player_groups WHERE name=? AND key!=?',
            (clean, key),
        ).fetchone()
        if conflict:
            raise ValueError(f'分组「{clean}」已存在')
        with self.db:
            self.db.execute('UPDATE player_groups SET name=? WHERE key=?', (clean, key))
        return self.get_group(key)  # type: ignore[return-value]

    def delete_group(self, key: str) -> None:
        group = self.get_group(key)
        if not group:
            raise KeyError(f'玩家分组不存在：{key}')
        if group['is_system']:
            raise ValueError('系统内置分组不允许删除')
        with self.db:
            self.db.execute('DELETE FROM player_groups WHERE key=?', (key,))

    # ---------- Meta ----------
    def get_meta(self, key: str, default: str = '') -> str:
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return row['value'] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.set_meta_values({key: value})

    def set_meta_values(self, values: dict[str, str]) -> None:
        with self.db:
            self.db.executemany(
                'INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                values.items(),
            )

    @property
    def min_update_minutes(self) -> int:
        return int(self.get_meta('min_update_minutes', str(DEFAULT_MIN_UPDATE_MINUTES)))

    def is_recent(self, updated_at: str | None) -> bool:
        return _within_interval(updated_at, datetime.fromisoformat(_now_iso()), self.min_update_minutes)

    def recent_players(self, tags: list[str], *, with_payload: bool = False) -> dict[str, dict[str, Any]]:
        """Only full profiles count. Batch snapshots can reuse payload IDs without decoding JSON."""
        minutes = self.min_update_minutes
        if not tags or not minutes:
            return {}
        now = datetime.fromisoformat(_now_iso())
        fields = 'p.*, d.payload_json' if with_payload else 'p.*'
        rows = self.db.execute(
            f"""SELECT {fields} FROM players p JOIN player_payloads d ON d.id=p.payload_id
                WHERE p.tag IN ({','.join('?' for _ in tags)}) AND p.updated_at IS NOT NULL""", tags,
        )
        return {
            row['tag']: _row_to_player(row) if with_payload else dict(row)
            for row in rows if _within_interval(row['updated_at'], now, minutes)
        }

    # ---------- Completed refreshes ----------
    def record_sync(self, job: dict[str, Any]) -> int:
        # Keep large failed batches bounded without losing the total failure count.
        record = {**job, 'error_count': len(job['errors']), 'errors': job['errors'][:50]}
        with self.db:
            row = self.db.execute(
                'INSERT INTO sync_logs(result, details) VALUES (?, ?)',
                (job['result'], json.dumps(record, ensure_ascii=False)),
            )
            self.db.execute('DELETE FROM sync_logs WHERE id <= ?', (row.lastrowid - SYNC_LOG_LIMIT,))
        return row.lastrowid

    def sync_logs(self, *, issues_only: bool = False, page: int = 1) -> dict[str, Any]:
        where = "WHERE result != 'success'" if issues_only else ''
        total = self.db.execute(f'SELECT COUNT(*) FROM sync_logs {where}').fetchone()[0]
        size = 6
        pages = max(1, (total + size - 1) // size)
        page = min(page, pages)
        rows = self.db.execute(
            f'SELECT id, details FROM sync_logs {where} ORDER BY id DESC LIMIT ? OFFSET ?',
            (size, (page - 1) * size),
        )
        return {'logs': [dict(json.loads(r['details']), id=r['id']) for r in rows],
                'total': total, 'page': page, 'pages': pages}

    # ---------- Summary counts ----------
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for g in self.list_groups():
            counts[g['key']] = g['count']
        counts['clans'] = self.db.execute('SELECT COUNT(*) FROM clan_follows').fetchone()[0]
        counts['clan_history'] = self.db.execute(f'SELECT COUNT(*) FROM clans c WHERE {_CLAN_HISTORY}').fetchone()[0]
        counts['history'] = self.db.execute('SELECT COUNT(*) FROM player_history').fetchone()[0]
        counts['snapshots'] = self.db.execute('SELECT COUNT(*) FROM player_snapshots').fetchone()[0]
        counts['war_logs'] = self.db.execute('SELECT COUNT(*) FROM war_logs').fetchone()[0]
        counts['cwl_wars'] = self.db.execute('SELECT COUNT(*) FROM cwl_wars').fetchone()[0]
        return counts

    # ---------- Player history ----------
    def record_player_lookup(self, player: dict[str, Any]) -> None:
        with self.db:
            self._save_profile(player, _now_iso())

    def import_recent_players(self, players: list[dict[str, str]]) -> None:
        # Old browser entries have neither a timestamp nor detailed stats.
        with self.db:
            self.db.executemany(
                'INSERT OR IGNORE INTO player_history(tag, name) VALUES (?, ?)',
                ((normalize_tag(p['tag']), p['name']) for p in players),
            )

    def player_history(self) -> list[dict[str, Any]]:
        groups: dict[str, list[str]] = {}
        for tag, group in self.db.execute('SELECT tag, group_type FROM player_group_members'):
            groups.setdefault(tag, []).append(group)
        players = []
        for row in self.db.execute(_HISTORY_PLAYERS):
            player = _row_to_player(row)
            player['in_groups'] = groups.get(player['tag'], [])
            player['partial'] = row['payload_json'] is None
            players.append(player)
        return players

    def find_players_by_name(self, name: str) -> list[dict[str, Any]]:
        """Search the latest local name per tag, including roster-only players."""
        # A clan lookup saves its roster without fetching individual profiles.
        # Choose the newest record before matching so old names cannot resurface.
        rows = self.db.execute("""
            SELECT h.tag AS tag, h.name, h.clan_name, h.town_hall, h.trophies, h.updated_at AS updated_at,
                   p.exp_level, p.league_name, p.league_icon_url
            FROM player_history h LEFT JOIN players p ON p.tag=h.tag AND p.updated_at IS NOT NULL
            UNION ALL
            SELECT upper(json_extract(m.value, '$.tag')), json_extract(m.value, '$.name'),
                   c.name, coalesce(nullif(json_extract(m.value, '$.town_hall'), 0), p.town_hall),
                   json_extract(m.value, '$.trophies'), c.updated_at,
                   coalesce(nullif(json_extract(m.value, '$.exp_level'), 0), p.exp_level),
                   coalesce(nullif(json_extract(m.value, '$.league_name'), ''), p.league_name),
                   coalesce(json_extract(m.value, '$.league_icon_url'), p.league_icon_url)
            FROM clans c JOIN json_each(
                CASE WHEN json_valid(c.payload_json) THEN c.payload_json END, '$.member_summary'
            ) m ON m.type = 'object'
            LEFT JOIN players p ON p.tag=upper(json_extract(m.value, '$.tag')) AND p.updated_at IS NOT NULL
            ORDER BY updated_at DESC, tag
        """)
        needle = name.casefold()
        seen = set()
        matches = []
        for row in rows:
            tag = row['tag']
            if not tag or tag in seen or not row['name']:
                continue
            seen.add(tag)
            if needle in row['name'].casefold():
                matches.append(dict(row))
        matches.sort(key=lambda item: item['name'].casefold() != needle)
        return matches

    # ---------- Players ----------
    def list_players(self, group_type: str) -> list[dict[str, Any]]:
        self._validate_group(group_type)
        rows = self.db.execute(
            _GROUP_PLAYERS + ' WHERE m.group_type=? ORDER BY m.id',
            (group_type,),
        ).fetchall()
        return [_row_to_player(row) for row in rows]

    def get_player(self, group_type: str, tag: str) -> dict[str, Any] | None:
        self._validate_group(group_type)
        clean = normalize_tag(tag)
        row = self.db.execute(
            _GROUP_PLAYERS + ' WHERE m.group_type=? AND m.tag=?',
            (group_type, clean),
        ).fetchone()
        return _row_to_player(row) if row else None

    def player_tags(self, group_type: str) -> set[str]:
        self._validate_group(group_type)
        rows = self.db.execute('SELECT tag FROM player_group_members WHERE group_type=?', (group_type,))
        return {row['tag'] for row in rows}

    def player_groups_for_tag(self, tag: str) -> list[str]:
        clean = normalize_tag(tag)
        rows = self.db.execute(
            'SELECT group_type FROM player_group_members WHERE tag=? ORDER BY group_type', (clean,),
        )
        return [r['group_type'] for r in rows]

    def add_player(
        self,
        group_type: str,
        tag: str,
        *,
        email: str | None = None,
        bind_date: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        self._validate_group(group_type)
        clean = normalize_tag(tag)
        clean_email = (email or '').strip() or None
        clean_date = (bind_date or '').strip() or None
        clean_note = (note or '').strip() or None
        try:
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO players(tag) VALUES (?)', (clean,))
                self.db.execute(
                    '''INSERT INTO player_group_members(tag, group_type, email, bind_date, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)''',
                    (clean, group_type, clean_email, clean_date, clean_note, _now_iso()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'玩家 {clean} 已存在于当前分组中') from exc
        return self.get_player(group_type, clean)  # type: ignore[return-value]

    def add_players_bulk(self, group_type: str, tags: list[str]) -> dict[str, int]:
        return self.add_players_bulk_items(group_type, [{'tag': tag} for tag in tags])

    def add_players_bulk_items(self, group_type: str, items: list[dict[str, Any]]) -> dict[str, int]:
        self._validate_group(group_type)
        now = _now_iso()
        added = 0
        skipped = 0
        seen: set[str] = set()
        with self.db:
            for item in items:
                raw_tag = str(item.get('tag') or '')
                try:
                    clean = normalize_tag(raw_tag)
                except ValueError:
                    skipped += 1
                    continue
                if clean in seen:
                    skipped += 1
                    continue
                seen.add(clean)
                clean_note = str(item.get('note') or '').strip() or None
                self.db.execute('INSERT OR IGNORE INTO players(tag) VALUES (?)', (clean,))
                cur = self.db.execute(
                    '''INSERT OR IGNORE INTO player_group_members(tag, group_type, note, created_at)
                       VALUES (?, ?, ?, ?)''',
                    (clean, group_type, clean_note, now),
                )
                if cur.rowcount:
                    added += 1
                else:
                    skipped += 1
        return {'added': added, 'skipped': skipped}

    def edit_player(
        self,
        group_type: str,
        old_tag: str,
        *,
        new_tag: str | None = None,
        email: str | None = None,
        bind_date: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        self._validate_group(group_type)
        clean_old = normalize_tag(old_tag)
        existing = self.get_player(group_type, clean_old)
        if not existing:
            raise KeyError(f'未找到玩家 {clean_old}')
        clean_new = normalize_tag(new_tag) if new_tag else clean_old
        clean_email = (email or '').strip() or None
        clean_date = (bind_date or '').strip() or None
        clean_note = (note or '').strip() or None
        try:
            with self.db:
                if clean_new == clean_old:
                    self.db.execute(
                        'UPDATE player_group_members SET email=?, bind_date=?, note=? WHERE id=?',
                        (clean_email, clean_date, clean_note, existing['id']),
                    )
                else:
                    # A tag identifies a different account. Keep history under
                    # the old tag and invalidate any pending refresh by row ID.
                    self.db.execute('INSERT OR IGNORE INTO players(tag) VALUES (?)', (clean_new,))
                    self.db.execute(
                        '''INSERT INTO player_group_members(tag, group_type, email, bind_date, note, created_at)
                           VALUES (?, ?, ?, ?, ?, ?)''',
                        (clean_new, group_type, clean_email, clean_date, clean_note, _now_iso()),
                    )
                    self.db.execute('DELETE FROM player_group_members WHERE id=?', (existing['id'],))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'标签 {clean_new} 已存在于当前分组中') from exc
        return self.get_player(group_type, clean_new)  # type: ignore[return-value]

    def delete_player(self, group_type: str, tag: str) -> None:
        self._validate_group(group_type)
        clean = normalize_tag(tag)
        with self.db:
            cur = self.db.execute('DELETE FROM player_group_members WHERE group_type=? AND tag=?', (group_type, clean))
            if cur.rowcount == 0:
                raise KeyError(f'未找到玩家 {clean}')

    def has_sync_targets(self) -> bool:
        row = self.db.execute(
            'SELECT EXISTS(SELECT 1 FROM player_group_members) OR EXISTS(SELECT 1 FROM clan_follows)'
        ).fetchone()
        return bool(row[0])

    def player_targets(self, group: str | None = None) -> list[sqlite3.Row]:
        if group is None:
            return self.db.execute('SELECT id, tag, group_type FROM player_group_members ORDER BY id').fetchall()
        return self.db.execute(
            'SELECT id, tag, group_type FROM player_group_members WHERE group_type=? ORDER BY id', (group,),
        ).fetchall()

    def clan_targets(self) -> list[sqlite3.Row]:
        return self.db.execute('SELECT id, tag FROM clan_follows ORDER BY id').fetchall()

    def follows_clan(self, tag: str, expected_id: int) -> bool:
        return self.db.execute(
            'SELECT 1 FROM clan_follows WHERE tag=? AND id=?', (tag, expected_id),
        ).fetchone() is not None

    def _record_player_clan_observation(
        self,
        player_tag: str,
        clan_tag: str | None,
        clan_name: str | None,
        clan_badge_url: str | None,
        role: str | None,
        observed_at: str,
    ) -> None:
        try:
            p_tag = normalize_tag(player_tag)
        except ValueError:
            return
        c_tag: str | None = None
        if clan_tag:
            try:
                c_tag = normalize_tag(clan_tag)
            except ValueError:
                c_tag = None
        c_name = (clan_name or '').strip()
        c_badge = (clan_badge_url or '').strip() or None
        c_role = (role or '').strip() or None

        open_row = self.db.execute(
            '''SELECT id, clan_tag, clan_name, clan_badge_url, role, last_seen_at
               FROM player_clan_history
               WHERE player_tag=? AND left_at IS NULL
               ORDER BY id DESC LIMIT 1''',
            (p_tag,),
        ).fetchone()

        if c_tag is None:
            if open_row is not None:
                self.db.execute(
                    'UPDATE player_clan_history SET left_at=? WHERE player_tag=? AND left_at IS NULL',
                    (observed_at, p_tag),
                )
            return

        if open_row is not None and open_row['clan_tag'] == c_tag:
            next_name = c_name or open_row['clan_name']
            next_badge = c_badge or open_row['clan_badge_url']
            next_role = c_role or open_row['role']
            next_last = max(open_row['last_seen_at'], observed_at) if open_row['last_seen_at'] else observed_at
            self.db.execute(
                '''UPDATE player_clan_history
                   SET clan_name=?, clan_badge_url=?, role=?, last_seen_at=?
                   WHERE id=?''',
                (next_name, next_badge, next_role, next_last, open_row['id']),
            )
            return

        if open_row is not None:
            self.db.execute(
                'UPDATE player_clan_history SET left_at=? WHERE player_tag=? AND left_at IS NULL',
                (observed_at, p_tag),
            )
        self.db.execute(
            '''INSERT INTO player_clan_history(
                   player_tag, clan_tag, clan_name, clan_badge_url, role,
                   first_seen_at, last_seen_at, left_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)''',
            (p_tag, c_tag, c_name, c_badge, c_role, observed_at, observed_at),
        )

    def _close_departed_clan_members(self, clan_tag: str, roster: list[str], observed_at: str) -> None:
        clean_clan = normalize_tag(clan_tag)
        valid_tags: list[str] = []
        for raw in roster:
            try:
                valid_tags.append(normalize_tag(raw))
            except ValueError:
                continue
        if valid_tags:
            placeholders = ','.join('?' for _ in valid_tags)
            self.db.execute(
                f'''UPDATE player_clan_history SET left_at=?
                    WHERE clan_tag=? AND left_at IS NULL AND player_tag NOT IN ({placeholders})''',
                (observed_at, clean_clan, *valid_tags),
            )
        else:
            self.db.execute(
                'UPDATE player_clan_history SET left_at=? WHERE clan_tag=? AND left_at IS NULL',
                (observed_at, clean_clan),
            )

    def player_clan_history(self, tag: str) -> list[dict[str, Any]]:
        clean = normalize_tag(tag)
        rows = self.db.execute(
            '''SELECT h.id, h.player_tag, h.clan_tag,
                      COALESCE(NULLIF(h.clan_name, ''), c.name, '') AS clan_name,
                      COALESCE(NULLIF(h.clan_badge_url, ''), c.badge_url) AS clan_badge_url,
                      h.role, h.first_seen_at, h.last_seen_at, h.left_at,
                      CASE WHEN c.updated_at IS NOT NULL THEN 1 ELSE 0 END AS clan_in_db,
                      CASE WHEN c.updated_at IS NOT NULL THEN c.level ELSE NULL END AS clan_level,
                      CASE WHEN f.id IS NOT NULL THEN 1 ELSE 0 END AS clan_followed
               FROM player_clan_history h
               LEFT JOIN clans c ON c.tag = h.clan_tag
               LEFT JOIN clan_follows f ON f.tag = h.clan_tag
               WHERE h.player_tag = ?
               ORDER BY (h.left_at IS NULL) DESC, h.last_seen_at DESC, h.id DESC''',
            (clean,),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item['is_current'] = item['left_at'] is None
            item['clan_in_db'] = bool(item['clan_in_db'])
            item['clan_followed'] = bool(item['clan_followed'])
            result.append(item)
        return result

    def _save_profile(self, player: dict[str, Any], now: str) -> dict[str, Any]:
        text = json.dumps(player.get('payload') or {}, ensure_ascii=False)
        values = {**player, 'updated_at': now, 'payload_id': payload_id(self.db, text)}
        self.db.execute(_SAVE_PROFILE, values)
        self.db.execute(_SAVE_HISTORY, values)
        self._record_player_clan_observation(
            player['tag'],
            player.get('clan_tag'),
            player.get('clan_name'),
            player.get('clan_badge_url'),
            player.get('role'),
            now,
        )
        return values

    def refresh_player_groups(
        self, player: dict[str, Any], targets: list[tuple[str, int]], snapshot_date: str,
        *, cached: bool = False,
    ) -> int:
        """Snapshot a fetched or cached profile for all still-current subscriptions."""
        with self.db:
            current = {(r['group_type'], r['id']) for r in self.db.execute(
                'SELECT group_type, id FROM player_group_members WHERE tag=?', (player['tag'],),
            )}
            groups = [group for group, row_id in targets if (group, row_id) in current]
            if not groups:
                return 0
            now = _now_iso()
            values = player if cached else self._save_profile(player, now)
            self.db.executemany(_SAVE_SNAPSHOT, (
                {**values, 'group_type': group, 'snapshot_date': snapshot_date, 'recorded_at': now}
                for group in groups
            ))
            return len(groups)

    def upsert_player_data(
        self,
        group_type: str,
        normalized: dict[str, Any],
        *,
        record_snapshot: bool = True,
        snapshot_date: str | None = None,
        expected_id: int | None = None,
    ) -> dict[str, Any] | None:
        """Guard a refresh by membership ID, independently of the shared profile."""
        now = _now_iso()
        tag = normalized['tag']
        with self.db:
            if expected_id is None:
                self._validate_group(group_type)
                self.db.execute('INSERT OR IGNORE INTO players(tag) VALUES (?)', (tag,))
                self.db.execute(
                    'INSERT OR IGNORE INTO player_group_members(tag, group_type, created_at) VALUES (?, ?, ?)',
                    (tag, group_type, now),
                )
            elif not self.db.execute(
                'SELECT 1 FROM player_group_members WHERE id=? AND group_type=? AND tag=?',
                (expected_id, group_type, tag),
            ).fetchone():
                return None
            values = self._save_profile(normalized, now)
            if record_snapshot:
                self.db.execute(_SAVE_SNAPSHOT, {
                    **values, 'group_type': group_type, 'snapshot_date': snapshot_date or _today_local(),
                    'recorded_at': now,
                })
        return self.get_player(group_type, tag)

    # ---------- Clans & Clan Members ----------
    def list_clans(self) -> list[dict[str, Any]]:
        rows = self.db.execute(_CLANS + ' WHERE f.id IS NOT NULL ORDER BY f.id')
        return [_row_to_clan(row) for row in rows]

    def clan_history(self) -> list[dict[str, Any]]:
        rows = self.db.execute(_CLANS + f' WHERE {_CLAN_HISTORY} ORDER BY c.updated_at DESC, c.tag')
        return [_row_to_clan(row) for row in rows]

    def import_recent_clans(self, clans: list[dict[str, str]]) -> None:
        with self.db:
            self.db.executemany(
                '''INSERT INTO clans(tag, name, created_at) VALUES (?, ?, ?)
                   ON CONFLICT(tag) DO UPDATE SET name=excluded.name
                   WHERE clans.updated_at IS NULL AND clans.name='' ''',
                ((normalize_tag(c['tag']), c['name'], _now_iso()) for c in clans),
            )

    def get_clan(self, tag: str, *, history: bool = False) -> dict[str, Any] | None:
        clean = normalize_tag(tag)
        where = _CLAN_HISTORY if history else 'f.id IS NOT NULL'
        row = self.db.execute(_CLANS + f' WHERE c.tag=? AND ({where})', (clean,)).fetchone()
        return _row_to_clan(row) if row else None

    def has_saved_clan(self, tag: str) -> bool:
        clean = normalize_tag(tag)
        return self.db.execute(
            'SELECT 1 FROM clans WHERE tag=? AND updated_at IS NOT NULL',
            (clean,),
        ).fetchone() is not None

    def add_clan(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        try:
            with self.db:
                self.db.execute(
                    'INSERT OR IGNORE INTO clans(tag, created_at) VALUES (?, ?)',
                    (clean, _now_iso()),
                )
                self.db.execute('INSERT INTO clan_follows(tag) VALUES (?)', (clean,))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'部落 {clean} 已在关注列表中') from exc
        return self.get_clan(clean)  # type: ignore[return-value]

    def delete_clan(self, tag: str) -> None:
        clean = normalize_tag(tag)
        with self.db:
            cur = self.db.execute('DELETE FROM clan_follows WHERE tag=?', (clean,))
            if cur.rowcount == 0:
                raise KeyError(f'未找到部落 {clean}')
            self.db.execute('DELETE FROM clan_members WHERE clan_tag=?', (clean,))
            self.db.execute("DELETE FROM clans WHERE tag=? AND updated_at IS NULL AND name=''", (clean,))

    def upsert_clan_data(
        self,
        normalized: dict[str, Any],
        *,
        record_snapshot: bool = True,
        snapshot_date: str | None = None,
        expected_id: int | None = None,
        lookup_only: bool = False,
    ) -> dict[str, Any] | None:
        """A refresh with an expected ID must never insert a deleted or replaced row."""
        now = _now_iso()
        snap_date = snapshot_date or _today_local()
        payload_str = json.dumps(normalized.get('payload') or {}, ensure_ascii=False)
        tag = normalized['tag']
        with self.db:
            if expected_id is None:
                self.db.execute(
                    'INSERT OR IGNORE INTO clans(tag, created_at) VALUES (?, ?)',
                    (tag, now),
                )
                if not lookup_only:
                    self.db.execute('INSERT OR IGNORE INTO clan_follows(tag) VALUES (?)', (tag,))
            changed = self.db.execute(
                '''UPDATE clans SET
                       name=:name, level=:level, member_count=:member_count, war_league=:war_league,
                       points=:points, builder_base_points=:builder_base_points,
                       capital_peak_level=:capital_peak_level, capital_points=:capital_points,
                       war_frequency=:war_frequency, war_win_streak=:war_win_streak, war_wins=:war_wins,
                       war_losses=:war_losses, war_ties=:war_ties, location=:location,
                       clan_type=:clan_type, required_trophies=:required_trophies,
                       required_builder_base_trophies=:required_builder_base_trophies,
                       required_townhall=:required_townhall, public_war_log=:public_war_log,
                       description=:description, badge_url=:badge_url, payload_json=:payload_json,
                       updated_at=:updated_at
                   WHERE tag=:tag AND (:expected_id IS NULL OR EXISTS (
                       SELECT 1 FROM clan_follows WHERE tag=:tag AND id=:expected_id
                   ))''',
                {
                    **normalized, 'public_war_log': int(bool(normalized['public_war_log'])),
                    'payload_json': payload_str, 'updated_at': now, 'expected_id': expected_id,
                },
            )
            if not changed.rowcount:
                return None
            member_summary = (normalized.get('payload') or {}).get('member_summary')
            if isinstance(member_summary, list):
                roster_tags: list[str] = []
                for member in member_summary:
                    if not isinstance(member, dict) or not member.get('tag'):
                        continue
                    try:
                        m_tag = normalize_tag(member['tag'])
                    except ValueError:
                        continue
                    roster_tags.append(m_tag)
                    self._record_player_clan_observation(
                        m_tag,
                        tag,
                        normalized.get('name'),
                        normalized.get('badge_url'),
                        member.get('role'),
                        now,
                    )
                if len(set(roster_tags)) == len(roster_tags) and len(roster_tags) == int(normalized.get('member_count') or 0):
                    self._close_departed_clan_members(tag, roster_tags, now)
            if record_snapshot and not lookup_only:
                self.db.execute(_SAVE_CLAN_SNAPSHOT, {
                    **normalized, 'snapshot_date': snap_date, 'payload_json': payload_str, 'recorded_at': now,
                })
        return self.get_clan(tag, history=lookup_only)

    def snapshot_cached_clan(self, clan: dict[str, Any], snapshot_date: str) -> None:
        """Record today's snapshot without advancing the last successful API fetch."""
        with self.db:
            self.db.execute(_SAVE_CLAN_SNAPSHOT, {
                **clan, 'snapshot_date': snapshot_date, 'recorded_at': _now_iso(),
                'payload_json': json.dumps(clan['payload'], ensure_ascii=False),
            })

    def replace_clan_members(
        self, clan_tag: str, members: list[dict[str, Any]], *, roster: list[str] | None = None,
        saved_tags: set[str] | None = None,
    ) -> None:
        """Remove only confirmed departures. Failed lookups retain their previous details."""
        clean_clan = normalize_tag(clan_tag)
        now = _now_iso()
        tags = roster if roster is not None else [m['tag'] for m in members]
        with self.db:
            if tags:
                placeholders = ','.join('?' for _ in tags)
                self.db.execute(
                    f'DELETE FROM clan_members WHERE clan_tag=? AND tag NOT IN ({placeholders})',
                    (clean_clan, *tags),
                )
            else:
                self.db.execute('DELETE FROM clan_members WHERE clan_tag=?', (clean_clan,))
            for member in members:
                # The same response can supply a group and a clan. Recheck the
                # profile in case the last membership disappeared during an await.
                tag = member['tag']
                if saved_tags and tag in saved_tags and self.db.execute(
                    'SELECT 1 FROM players WHERE tag=? AND updated_at IS NOT NULL', (tag,),
                ).fetchone():
                    continue
                self._save_profile(member, now)
            # If a detail request failed, an existing shared profile is still usable.
            self.db.executemany(
                '''INSERT OR IGNORE INTO clan_members(clan_tag, tag)
                   SELECT ?, tag FROM players WHERE tag=? AND updated_at IS NOT NULL''',
                ((clean_clan, tag) for tag in tags),
            )
            if roster is not None:
                self._close_departed_clan_members(clean_clan, tags, now)

    def clan_member_tags(self, clan_tag: str) -> list[str]:
        rows = self.db.execute('SELECT tag FROM clan_members WHERE clan_tag=?', (normalize_tag(clan_tag),))
        return [row['tag'] for row in rows]

    def list_clan_members(self, clan_tag: str) -> list[dict[str, Any]]:
        clean = normalize_tag(clan_tag)
        rows = self.db.execute(
            _CLAN_PLAYERS + ' WHERE m.clan_tag=? ORDER BY p.trophies DESC, p.town_hall DESC, m.tag',
            (clean,),
        ).fetchall()
        return [_row_to_player(row) for row in rows]

    def history_clan_members(self, clan: dict[str, Any]) -> list[dict[str, Any]]:
        """Use the saved roster even when this clan was never followed."""
        roster = {m['tag']: m for m in (clan['payload'].get('member_summary') or []) if m.get('tag')}
        if not roster:
            return self.list_clan_members(clan['tag']) if clan['member_count'] else []
        rows = self.db.execute(
            f'''SELECT p.tag, p.updated_at, d.payload_json,
                       EXISTS(SELECT 1 FROM clans c WHERE c.tag=p.clan_tag AND c.updated_at IS NOT NULL) AS clan_in_db,
                       {', '.join('p.' + f for f in PROFILE_FIELDS)}
                FROM players p JOIN player_payloads d ON d.id=p.payload_id
                WHERE p.updated_at IS NOT NULL AND p.tag IN ({','.join('?' for _ in roster)})''',
            tuple(roster),
        )
        profiles = {r['tag']: _row_to_player(r) for r in rows}
        return [
            profiles.get(tag) or {
                **member, 'partial': True, 'clan_tag': clan['tag'], 'clan_name': clan['name'],
                'clan_in_db': bool(clan.get('updated_at')),
            }
            for tag, member in roster.items()
        ]

    # ---------- War Logs ----------
    def upsert_war_logs(self, logs: list[dict[str, Any]]) -> int:
        if not logs:
            return 0
        count = 0
        with self.db:
            for item in logs:
                if not item.get('end_time'):
                    continue
                self.db.execute(
                    '''INSERT INTO war_logs(
                           clan_tag, end_time, end_date, clan_name, clan_level, clan_badge_url,
                           opponent_name, opponent_tag, opponent_level, opponent_badge_url,
                           result, team_size, attacks_per_member, attacks, stars, destruction,
                           opponent_stars, opponent_destruction, exp_earned
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(clan_tag, end_time) DO UPDATE SET
                           clan_name=excluded.clan_name, clan_level=excluded.clan_level,
                           clan_badge_url=excluded.clan_badge_url,
                           opponent_name=excluded.opponent_name, opponent_tag=excluded.opponent_tag,
                           opponent_level=excluded.opponent_level,
                           opponent_badge_url=excluded.opponent_badge_url,
                           result=excluded.result, team_size=excluded.team_size,
                           attacks_per_member=excluded.attacks_per_member,
                           attacks=excluded.attacks, stars=excluded.stars,
                           destruction=excluded.destruction,
                           opponent_stars=excluded.opponent_stars,
                           opponent_destruction=excluded.opponent_destruction,
                           exp_earned=excluded.exp_earned''',
                    (
                        item['clan_tag'], item['end_time'], item['end_date'],
                        item['clan_name'], item['clan_level'], item['clan_badge_url'],
                        item['opponent_name'], item['opponent_tag'], item['opponent_level'],
                        item['opponent_badge_url'], item['result'], item['team_size'],
                        item['attacks_per_member'], item['attacks'], item['stars'],
                        item['destruction'], item['opponent_stars'],
                        item['opponent_destruction'], item['exp_earned'],
                    ),
                )
                count += 1
        return count

    def list_war_logs(self, clan_tag: str, *, regular_only: bool = False) -> list[dict[str, Any]]:
        clean = normalize_tag(clan_tag)
        if regular_only:
            rows = self.db.execute(
                'SELECT * FROM war_logs WHERE clan_tag=? AND attacks_per_member=2 ORDER BY end_time DESC',
                (clean,),
            ).fetchall()
        else:
            rows = self.db.execute(
                'SELECT * FROM war_logs WHERE clan_tag=? ORDER BY end_time DESC',
                (clean,),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------- Individual CWL Round Wars ----------
    def finished_cwl_war_tags(self, clan_tag: str) -> set[str]:
        clean = normalize_tag(clan_tag)
        rows = self.db.execute(
            "SELECT war_tag FROM cwl_wars WHERE clan_tag=? AND state='warEnded'",
            (clean,),
        ).fetchall()
        return {row['war_tag'] for row in rows}

    def upsert_cwl_wars(self, wars: list[dict[str, Any]]) -> int:
        if not wars:
            return 0
        count = 0
        with self.db:
            for item in wars:
                if not item.get('war_tag'):
                    continue
                self.db.execute(
                    '''INSERT INTO cwl_wars(
                           clan_tag, war_tag, season, round_num, state, result, team_size,
                           start_time, end_time, end_date,
                           clan_name, clan_level, clan_badge_url, attacks, stars, destruction,
                           opponent_tag, opponent_name, opponent_level, opponent_badge_url,
                           opponent_attacks, opponent_stars, opponent_destruction
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(clan_tag, war_tag) DO UPDATE SET
                           season=excluded.season, round_num=excluded.round_num,
                           state=excluded.state, result=excluded.result,
                           team_size=excluded.team_size,
                           start_time=excluded.start_time, end_time=excluded.end_time,
                           end_date=excluded.end_date,
                           clan_name=excluded.clan_name, clan_level=excluded.clan_level,
                           clan_badge_url=excluded.clan_badge_url,
                           attacks=excluded.attacks, stars=excluded.stars,
                           destruction=excluded.destruction,
                           opponent_tag=excluded.opponent_tag, opponent_name=excluded.opponent_name,
                           opponent_level=excluded.opponent_level,
                           opponent_badge_url=excluded.opponent_badge_url,
                           opponent_attacks=excluded.opponent_attacks,
                           opponent_stars=excluded.opponent_stars,
                           opponent_destruction=excluded.opponent_destruction''',
                    (
                        item['clan_tag'], item['war_tag'], item['season'], item['round_num'],
                        item['state'], item['result'], item['team_size'],
                        item['start_time'], item['end_time'], item['end_date'],
                        item['clan_name'], item['clan_level'], item['clan_badge_url'],
                        item['attacks'], item['stars'], item['destruction'],
                        item['opponent_tag'], item['opponent_name'], item['opponent_level'],
                        item['opponent_badge_url'], item['opponent_attacks'],
                        item['opponent_stars'], item['opponent_destruction'],
                    ),
                )
                count += 1
        return count

    def list_cwl_wars(self, clan_tag: str) -> list[dict[str, Any]]:
        clean = normalize_tag(clan_tag)
        rows = self.db.execute(
            'SELECT * FROM cwl_wars WHERE clan_tag=? ORDER BY season DESC, round_num ASC, end_time ASC',
            (clean,),
        ).fetchall()
        return [dict(row) for row in rows]

    # ---------- Trends / Historical Snapshots ----------
    def player_trends(
        self,
        group_type: str,
        tags: list[str],
        metrics: list[str],
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        self._validate_group(group_type)
        clean_tags = [normalize_tag(t) for t in tags]
        if not clean_tags or not metrics:
            return {'dates': [], 'charts': []}

        # Lookup current names as fallback
        placeholders = ','.join('?' for _ in clean_tags)
        name_rows = self.db.execute(
            f'''SELECT p.tag, p.name FROM player_group_members m JOIN players p ON p.tag=m.tag
                WHERE m.group_type=? AND m.tag IN ({placeholders})''',
            (group_type, *clean_tags),
        ).fetchall()
        name_map = {r['tag']: r['name'] or r['tag'] for r in name_rows}

        clauses = ['s.group_type=?', f's.tag IN ({placeholders})']
        params: list[Any] = [group_type, *clean_tags]
        if start_date:
            clauses.append('s.snapshot_date >= ?')
            params.append(start_date)
        if end_date:
            clauses.append('s.snapshot_date <= ?')
            params.append(end_date)

        # Only schema-defined identifiers enter SQL. Keep unknown metrics as null series.
        columns = ['s.tag', 's.name', 's.snapshot_date']
        columns.extend(f's.{key}' for key in SNAPSHOT_METRICS if key in metrics)
        nested = {metric for metric in metrics if '.' in metric}
        join = ''
        if nested:
            columns.extend(('s.payload_id', 'd.payload_json'))
            join = 'LEFT JOIN player_payloads d ON d.id=s.payload_id'
        rows = self.db.execute(
            f'''SELECT {', '.join(columns)} FROM player_snapshots s {join}
                WHERE {' AND '.join(clauses)} ORDER BY s.snapshot_date''',
            params,
        )
        # Reused payloads only need decoding once per query. Cache extracted
        # numbers, not the full JSON or a copy of the deserialized history.
        dates: set[str] = set()
        values = {metric: {} for metric in metrics}
        scalar = set(values).intersection(SNAPSHOT_METRICS)
        details = {}
        for row in rows:
            key = (row['tag'], row['snapshot_date'])
            dates.add(row['snapshot_date'])
            if row['name']:
                name_map[row['tag']] = row['name']
            for metric in scalar:
                values[metric][key] = row[metric]
            if nested:
                ref = row['payload_id']
                if ref not in details:
                    record = _row_to_player(row)
                    details[ref] = {metric: extract_metric_value(record, metric) for metric in nested}
                for metric, value in details[ref].items():
                    values[metric][key] = value

        ordered_dates = sorted(dates)
        charts = []
        for metric in metrics:
            points = values[metric]
            series = [
                {'tag': tag, 'name': name_map.get(tag, tag),
                 'values': [points.get((tag, date)) for date in ordered_dates]}
                for tag in clean_tags
            ]
            charts.append({'metric': metric, 'series': series})
        return {'dates': ordered_dates, 'charts': charts}

    def list_snapshot_dates(self, group_type: str | None = None) -> list[str]:
        if group_type:
            self._validate_group(group_type)
            rows = self.db.execute(
                'SELECT DISTINCT snapshot_date FROM player_snapshots WHERE group_type=? ORDER BY snapshot_date DESC',
                (group_type,),
            ).fetchall()
        else:
            rows = self.db.execute(
                'SELECT DISTINCT snapshot_date FROM player_snapshots ORDER BY snapshot_date DESC',
            ).fetchall()
        return [r['snapshot_date'] for r in rows]
