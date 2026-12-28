"""Fresh SQLite storage for ClashSearch data, daily snapshots, clan members, and war logs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from uuid import uuid4

from autoclash.search.catalog import DEFAULT_PLAYER_GROUPS, extract_metric_value, normalize_tag


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_local() -> str:
    return datetime.now().astimezone().strftime('%Y-%m-%d')


def _row_to_player(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_payload = data.pop('payload_json', '{}')
    try:
        data['payload'] = json.loads(raw_payload or '{}')
    except ValueError:
        data['payload'] = {}
    return data


def _row_to_clan(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_payload = data.pop('payload_json', '{}')
    try:
        data['payload'] = json.loads(raw_payload or '{}')
    except ValueError:
        data['payload'] = {}
    data['public_war_log'] = bool(data.get('public_war_log'))
    return data


class SearchStore:
    """Dedicated SQLite store for Clash of Clans players, clans, daily snapshots, and war logs."""

    def __init__(self, path: Path | str):
        self.path = Path(path) if path != ':memory:' else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS player_groups (
                key TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                is_system INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS players (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag TEXT NOT NULL,
                group_type TEXT NOT NULL,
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
                email TEXT,
                bind_date TEXT,
                note TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT,
                UNIQUE(tag, group_type)
            );
            CREATE INDEX IF NOT EXISTS idx_players_group ON players(group_type, id);

            CREATE TABLE IF NOT EXISTS clans (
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
            );

            CREATE TABLE IF NOT EXISTS clan_members (
                clan_tag TEXT NOT NULL,
                tag TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                exp_level INTEGER NOT NULL DEFAULT 0,
                town_hall INTEGER NOT NULL DEFAULT 0,
                town_hall_weapon INTEGER NOT NULL DEFAULT 0,
                builder_hall INTEGER NOT NULL DEFAULT 0,
                clan_name TEXT,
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
                payload_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                PRIMARY KEY(clan_tag, tag)
            );
            CREATE INDEX IF NOT EXISTS idx_clan_members_clan ON clan_members(clan_tag);

            CREATE TABLE IF NOT EXISTS player_snapshots (
                tag TEXT NOT NULL,
                group_type TEXT NOT NULL,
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
                payload_json TEXT NOT NULL DEFAULT '{}',
                recorded_at TEXT NOT NULL,
                PRIMARY KEY(tag, group_type, snapshot_date)
            );
            CREATE INDEX IF NOT EXISTS idx_player_snapshots_lookup
                ON player_snapshots(group_type, tag, snapshot_date);

            CREATE TABLE IF NOT EXISTS clan_snapshots (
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
            );

            CREATE TABLE IF NOT EXISTS war_logs (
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
            );
            CREATE INDEX IF NOT EXISTS idx_war_logs_clan_end ON war_logs(clan_tag, end_time DESC);

            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        ''')
        now = _now_iso()
        with self.db:
            for pos, (key, name) in enumerate(DEFAULT_PLAYER_GROUPS):
                self.db.execute(
                    '''INSERT OR IGNORE INTO player_groups(key, name, is_system, position, created_at)
                       VALUES (?, ?, 1, ?, ?)''',
                    (key, name, pos, now),
                )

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
               LEFT JOIN players p ON p.group_type = g.key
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
               LEFT JOIN players p ON p.group_type = g.key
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
            self.db.execute('DELETE FROM players WHERE group_type=?', (key,))
            self.db.execute('DELETE FROM player_snapshots WHERE group_type=?', (key,))
            self.db.execute('DELETE FROM player_groups WHERE key=?', (key,))

    # ---------- Meta ----------
    def get_meta(self, key: str, default: str = '') -> str:
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return row['value'] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute(
                'INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                (key, value),
            )

    # ---------- Summary counts ----------
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for g in self.list_groups():
            counts[g['key']] = g['count']
        counts['clans'] = self.db.execute('SELECT COUNT(*) FROM clans').fetchone()[0]
        counts['snapshots'] = self.db.execute('SELECT COUNT(*) FROM player_snapshots').fetchone()[0]
        counts['war_logs'] = self.db.execute('SELECT COUNT(*) FROM war_logs').fetchone()[0]
        return counts

    # ---------- Players ----------
    def list_players(self, group_type: str) -> list[dict[str, Any]]:
        self._validate_group(group_type)
        rows = self.db.execute(
            'SELECT * FROM players WHERE group_type=? ORDER BY id ASC',
            (group_type,),
        ).fetchall()
        return [_row_to_player(row) for row in rows]

    def get_player(self, group_type: str, tag: str) -> dict[str, Any] | None:
        self._validate_group(group_type)
        clean = normalize_tag(tag)
        row = self.db.execute(
            'SELECT * FROM players WHERE group_type=? AND tag=?',
            (group_type, clean),
        ).fetchone()
        return _row_to_player(row) if row else None

    def player_groups_for_tag(self, tag: str) -> list[str]:
        clean = normalize_tag(tag)
        rows = self.db.execute('SELECT group_type FROM players WHERE tag=?', (clean,)).fetchall()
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
                self.db.execute(
                    '''INSERT INTO players(tag, group_type, email, bind_date, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)''',
                    (clean, group_type, clean_email, clean_date, clean_note, _now_iso()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'玩家 {clean} 已存在于当前分组中') from exc
        return self.get_player(group_type, clean)  # type: ignore[return-value]

    def add_players_bulk(self, group_type: str, tags: list[str]) -> dict[str, int]:
        self._validate_group(group_type)
        now = _now_iso()
        added = 0
        skipped = 0
        seen: set[str] = set()
        with self.db:
            for raw in tags:
                try:
                    clean = normalize_tag(raw)
                except ValueError:
                    skipped += 1
                    continue
                if clean in seen:
                    skipped += 1
                    continue
                seen.add(clean)
                cur = self.db.execute(
                    '''INSERT OR IGNORE INTO players(tag, group_type, created_at)
                       VALUES (?, ?, ?)''',
                    (clean, group_type, now),
                )
                if cur.rowcount:
                    added += 1
                else:
                    skipped += 1
        return {'added': added, 'skipped': skipped}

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
                cur = self.db.execute(
                    '''INSERT OR IGNORE INTO players(tag, group_type, note, created_at)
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
                self.db.execute(
                    '''UPDATE players SET tag=?, email=?, bind_date=?, note=?
                       WHERE group_type=? AND tag=?''',
                    (clean_new, clean_email, clean_date, clean_note, group_type, clean_old),
                )
                if clean_new != clean_old:
                    self.db.execute(
                        '''UPDATE OR IGNORE player_snapshots SET tag=?
                           WHERE group_type=? AND tag=?''',
                        (clean_new, group_type, clean_old),
                    )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'标签 {clean_new} 已存在于当前分组中') from exc
        return self.get_player(group_type, clean_new)  # type: ignore[return-value]

    def delete_player(self, group_type: str, tag: str) -> None:
        self._validate_group(group_type)
        clean = normalize_tag(tag)
        with self.db:
            cur = self.db.execute('DELETE FROM players WHERE group_type=? AND tag=?', (group_type, clean))
            if cur.rowcount == 0:
                raise KeyError(f'未找到玩家 {clean}')

    def upsert_player_data(
        self,
        group_type: str,
        normalized: dict[str, Any],
        *,
        record_snapshot: bool = True,
        snapshot_date: str | None = None,
    ) -> dict[str, Any]:
        self._validate_group(group_type)
        now = _now_iso()
        snap_date = snapshot_date or _today_local()
        payload_str = json.dumps(normalized.get('payload') or {}, ensure_ascii=False)
        tag = normalized['tag']

        with self.db:
            self.db.execute(
                '''INSERT INTO players(
                       tag, group_type, name, exp_level, town_hall, town_hall_weapon, builder_hall,
                       clan_name, clan_tag, clan_badge_url, role, war_stars, trophies, best_trophies,
                       legend_trophies, league_name, league_icon_url, builder_base_trophies,
                       best_builder_base_trophies, donations, received, attack_wins, defense_wins,
                       capital_gold, home_heroes_sum, builder_heroes_sum, payload_json, created_at, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(tag, group_type) DO UPDATE SET
                       name=excluded.name,
                       exp_level=excluded.exp_level,
                       town_hall=excluded.town_hall,
                       town_hall_weapon=excluded.town_hall_weapon,
                       builder_hall=excluded.builder_hall,
                       clan_name=excluded.clan_name,
                       clan_tag=excluded.clan_tag,
                       clan_badge_url=excluded.clan_badge_url,
                       role=excluded.role,
                       war_stars=excluded.war_stars,
                       trophies=excluded.trophies,
                       best_trophies=excluded.best_trophies,
                       legend_trophies=excluded.legend_trophies,
                       league_name=excluded.league_name,
                       league_icon_url=excluded.league_icon_url,
                       builder_base_trophies=excluded.builder_base_trophies,
                       best_builder_base_trophies=excluded.best_builder_base_trophies,
                       donations=excluded.donations,
                       received=excluded.received,
                       attack_wins=excluded.attack_wins,
                       defense_wins=excluded.defense_wins,
                       capital_gold=excluded.capital_gold,
                       home_heroes_sum=excluded.home_heroes_sum,
                       builder_heroes_sum=excluded.builder_heroes_sum,
                       payload_json=excluded.payload_json,
                       updated_at=excluded.updated_at''',
                (
                    tag, group_type, normalized['name'], normalized['exp_level'],
                    normalized['town_hall'], normalized['town_hall_weapon'], normalized['builder_hall'],
                    normalized['clan_name'], normalized['clan_tag'], normalized['clan_badge_url'],
                    normalized['role'], normalized['war_stars'], normalized['trophies'],
                    normalized['best_trophies'], normalized['legend_trophies'], normalized['league_name'],
                    normalized['league_icon_url'], normalized['builder_base_trophies'],
                    normalized['best_builder_base_trophies'], normalized['donations'], normalized['received'],
                    normalized['attack_wins'], normalized['defense_wins'], normalized['capital_gold'],
                    normalized['home_heroes_sum'], normalized['builder_heroes_sum'],
                    payload_str, now, now,
                ),
            )
            if record_snapshot:
                self.db.execute(
                    '''INSERT INTO player_snapshots(
                           tag, group_type, snapshot_date, name, exp_level, town_hall, town_hall_weapon,
                           builder_hall, clan_name, clan_tag, war_stars, trophies, best_trophies,
                           legend_trophies, builder_base_trophies, best_builder_base_trophies,
                           donations, received, attack_wins, defense_wins, capital_gold,
                           home_heroes_sum, builder_heroes_sum, payload_json, recorded_at
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(tag, group_type, snapshot_date) DO UPDATE SET
                           name=excluded.name, exp_level=excluded.exp_level, town_hall=excluded.town_hall,
                           town_hall_weapon=excluded.town_hall_weapon, builder_hall=excluded.builder_hall,
                           clan_name=excluded.clan_name, clan_tag=excluded.clan_tag,
                           war_stars=excluded.war_stars, trophies=excluded.trophies,
                           best_trophies=excluded.best_trophies, legend_trophies=excluded.legend_trophies,
                           builder_base_trophies=excluded.builder_base_trophies,
                           best_builder_base_trophies=excluded.best_builder_base_trophies,
                           donations=excluded.donations, received=excluded.received,
                           attack_wins=excluded.attack_wins, defense_wins=excluded.defense_wins,
                           capital_gold=excluded.capital_gold, home_heroes_sum=excluded.home_heroes_sum,
                           builder_heroes_sum=excluded.builder_heroes_sum,
                           payload_json=excluded.payload_json, recorded_at=excluded.recorded_at''',
                    (
                        tag, group_type, snap_date, normalized['name'], normalized['exp_level'],
                        normalized['town_hall'], normalized['town_hall_weapon'], normalized['builder_hall'],
                        normalized['clan_name'], normalized['clan_tag'], normalized['war_stars'],
                        normalized['trophies'], normalized['best_trophies'], normalized['legend_trophies'],
                        normalized['builder_base_trophies'], normalized['best_builder_base_trophies'],
                        normalized['donations'], normalized['received'], normalized['attack_wins'],
                        normalized['defense_wins'], normalized['capital_gold'],
                        normalized['home_heroes_sum'], normalized['builder_heroes_sum'],
                        payload_str, now,
                    ),
                )
        return self.get_player(group_type, tag)  # type: ignore[return-value]

    # ---------- Clans & Clan Members ----------
    def list_clans(self) -> list[dict[str, Any]]:
        rows = self.db.execute('SELECT * FROM clans ORDER BY id ASC').fetchall()
        return [_row_to_clan(row) for row in rows]

    def get_clan(self, tag: str) -> dict[str, Any] | None:
        clean = normalize_tag(tag)
        row = self.db.execute('SELECT * FROM clans WHERE tag=?', (clean,)).fetchone()
        return _row_to_clan(row) if row else None

    def add_clan(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        try:
            with self.db:
                self.db.execute(
                    'INSERT INTO clans(tag, created_at) VALUES (?, ?)',
                    (clean, _now_iso()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'部落 {clean} 已在关注列表中') from exc
        return self.get_clan(clean)  # type: ignore[return-value]

    def delete_clan(self, tag: str) -> None:
        clean = normalize_tag(tag)
        with self.db:
            cur = self.db.execute('DELETE FROM clans WHERE tag=?', (clean,))
            if cur.rowcount == 0:
                raise KeyError(f'未找到部落 {clean}')
            self.db.execute('DELETE FROM clan_members WHERE clan_tag=?', (clean,))

    def upsert_clan_data(
        self,
        normalized: dict[str, Any],
        *,
        record_snapshot: bool = True,
        snapshot_date: str | None = None,
    ) -> dict[str, Any]:
        now = _now_iso()
        snap_date = snapshot_date or _today_local()
        payload_str = json.dumps(normalized.get('payload') or {}, ensure_ascii=False)
        tag = normalized['tag']
        with self.db:
            self.db.execute(
                '''INSERT INTO clans(
                       tag, name, level, member_count, war_league, points, builder_base_points,
                       capital_peak_level, capital_points, war_frequency, war_win_streak,
                       war_wins, war_losses, war_ties, location, clan_type, required_trophies,
                       required_builder_base_trophies, required_townhall, public_war_log,
                       description, badge_url, payload_json, created_at, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(tag) DO UPDATE SET
                       name=excluded.name, level=excluded.level, member_count=excluded.member_count,
                       war_league=excluded.war_league, points=excluded.points,
                       builder_base_points=excluded.builder_base_points,
                       capital_peak_level=excluded.capital_peak_level,
                       capital_points=excluded.capital_points,
                       war_frequency=excluded.war_frequency,
                       war_win_streak=excluded.war_win_streak,
                       war_wins=excluded.war_wins, war_losses=excluded.war_losses,
                       war_ties=excluded.war_ties, location=excluded.location,
                       clan_type=excluded.clan_type,
                       required_trophies=excluded.required_trophies,
                       required_builder_base_trophies=excluded.required_builder_base_trophies,
                       required_townhall=excluded.required_townhall,
                       public_war_log=excluded.public_war_log,
                       description=excluded.description, badge_url=excluded.badge_url,
                       payload_json=excluded.payload_json, updated_at=excluded.updated_at''',
                (
                    tag, normalized['name'], normalized['level'], normalized['member_count'],
                    normalized['war_league'], normalized['points'], normalized['builder_base_points'],
                    normalized['capital_peak_level'], normalized['capital_points'],
                    normalized['war_frequency'], normalized['war_win_streak'], normalized['war_wins'],
                    normalized['war_losses'], normalized['war_ties'], normalized['location'],
                    normalized['clan_type'], normalized['required_trophies'],
                    normalized['required_builder_base_trophies'], normalized['required_townhall'],
                    int(bool(normalized['public_war_log'])), normalized['description'],
                    normalized['badge_url'], payload_str, now, now,
                ),
            )
            if record_snapshot:
                self.db.execute(
                    '''INSERT INTO clan_snapshots(
                           tag, snapshot_date, name, level, member_count, points,
                           builder_base_points, capital_peak_level, capital_points,
                           war_win_streak, war_wins, war_losses, war_ties, payload_json, recorded_at
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(tag, snapshot_date) DO UPDATE SET
                           name=excluded.name, level=excluded.level, member_count=excluded.member_count,
                           points=excluded.points, builder_base_points=excluded.builder_base_points,
                           capital_peak_level=excluded.capital_peak_level,
                           capital_points=excluded.capital_points,
                           war_win_streak=excluded.war_win_streak,
                           war_wins=excluded.war_wins, war_losses=excluded.war_losses,
                           war_ties=excluded.war_ties, payload_json=excluded.payload_json,
                           recorded_at=excluded.recorded_at''',
                    (
                        tag, snap_date, normalized['name'], normalized['level'], normalized['member_count'],
                        normalized['points'], normalized['builder_base_points'],
                        normalized['capital_peak_level'], normalized['capital_points'],
                        normalized['war_win_streak'], normalized['war_wins'],
                        normalized['war_losses'], normalized['war_ties'], payload_str, now,
                    ),
                )
        return self.get_clan(tag)  # type: ignore[return-value]

    def replace_clan_members(self, clan_tag: str, members: list[dict[str, Any]]) -> None:
        clean_clan = normalize_tag(clan_tag)
        now = _now_iso()
        with self.db:
            self.db.execute('DELETE FROM clan_members WHERE clan_tag=?', (clean_clan,))
            for m in members:
                payload_str = json.dumps(m.get('payload') or {}, ensure_ascii=False)
                self.db.execute(
                    '''INSERT OR REPLACE INTO clan_members(
                           clan_tag, tag, name, exp_level, town_hall, town_hall_weapon, builder_hall,
                           clan_name, clan_badge_url, role, war_stars, trophies, best_trophies,
                           legend_trophies, league_name, league_icon_url, builder_base_trophies,
                           best_builder_base_trophies, donations, received, attack_wins, defense_wins,
                           capital_gold, home_heroes_sum, builder_heroes_sum, payload_json, updated_at
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (
                        clean_clan, m['tag'], m['name'], m['exp_level'], m['town_hall'],
                        m['town_hall_weapon'], m['builder_hall'], m['clan_name'], m['clan_badge_url'],
                        m['role'], m['war_stars'], m['trophies'], m['best_trophies'],
                        m['legend_trophies'], m['league_name'], m['league_icon_url'],
                        m['builder_base_trophies'], m['best_builder_base_trophies'],
                        m['donations'], m['received'], m['attack_wins'], m['defense_wins'],
                        m['capital_gold'], m['home_heroes_sum'], m['builder_heroes_sum'],
                        payload_str, now,
                    ),
                )

    def list_clan_members(self, clan_tag: str) -> list[dict[str, Any]]:
        clean = normalize_tag(clan_tag)
        rows = self.db.execute(
            'SELECT * FROM clan_members WHERE clan_tag=? ORDER BY trophies DESC, town_hall DESC',
            (clean,),
        ).fetchall()
        return [_row_to_player(row) for row in rows]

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
            f'SELECT tag, name FROM players WHERE group_type=? AND tag IN ({placeholders})',
            (group_type, *clean_tags),
        ).fetchall()
        name_map = {r['tag']: r['name'] or r['tag'] for r in name_rows}

        clauses = ['group_type=?', f'tag IN ({placeholders})']
        params: list[Any] = [group_type, *clean_tags]
        if start_date:
            clauses.append('snapshot_date >= ?')
            params.append(start_date)
        if end_date:
            clauses.append('snapshot_date <= ?')
            params.append(end_date)

        rows = self.db.execute(
            f'''SELECT * FROM player_snapshots
                WHERE {' AND '.join(clauses)}
                ORDER BY snapshot_date ASC''',
            params,
        ).fetchall()

        by_tag_date: dict[str, dict[str, dict[str, Any]]] = {t: {} for t in clean_tags}
        all_dates_set: set[str] = set()
        for row in rows:
            parsed = _row_to_player(row)
            d = parsed['snapshot_date']
            t = parsed['tag']
            all_dates_set.add(d)
            by_tag_date.setdefault(t, {})[d] = parsed
            if parsed.get('name'):
                name_map[t] = parsed['name']

        all_dates = sorted(all_dates_set)
        charts = []
        for metric in metrics:
            series = []
            for tag in clean_tags:
                points = []
                tag_dates = by_tag_date.get(tag, {})
                for d in all_dates:
                    rec = tag_dates.get(d)
                    val = extract_metric_value(rec, metric) if rec else None
                    points.append(val)
                series.append({
                    'tag': tag,
                    'name': name_map.get(tag, tag),
                    'values': points,
                })
            charts.append({'metric': metric, 'series': series})

        return {'dates': all_dates, 'charts': charts}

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
