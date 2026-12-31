"""High-level ClashSearch orchestration: live queries, background sync jobs, war tracker, and daily snapshots."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from autoclash.search.catalog import catalog_payload
from autoclash.search.client import ClashApiClient
from autoclash.search.normalize import (
    normalize_clan_payload,
    normalize_player_payload,
    normalize_tag,
    normalize_war_payload,
)
from autoclash.search.scheduler import DailySchedule
from autoclash.search.store import SYNC_LOG_LIMIT, SearchStore
from autoclash.search.sync import SyncJob, refresh_cwl_wars, refresh_war_logs

_TAG_FINDER = re.compile(r'#[0-9A-Za-z]{3,16}')


def _today_local() -> str:
    return _local_minute().date().isoformat()


def _local_minute() -> datetime:
    return datetime.now().replace(second=0, microsecond=0)


def parse_bulk_tags(raw_text: str) -> list[str]:
    """Parse tags from ClashSearch robot import txt (e.g. 'name-#TAG' or '#TAG' or bare 'TAG' per line)."""
    tags: list[str] = []
    seen: set[str] = set()
    for line in (raw_text or '').splitlines():
        line = line.strip()
        if not line:
            continue
        found = _TAG_FINDER.findall(line)
        if found:
            candidates = found
        else:
            part = line.split('-')[-1].strip()
            candidates = [part] if part else []
        for cand in candidates:
            try:
                norm = normalize_tag(cand)
            except ValueError:
                continue
            if norm not in seen:
                seen.add(norm)
                tags.append(norm)
    return tags


class SearchService:
    """Manages ClashSearch API client, SQLite persistence, and background batch sync tasks."""

    def __init__(self, store: SearchStore, client: ClashApiClient):
        self.store = store
        self.client = client
        self.task: asyncio.Task[None] | None = None
        self.schedule = DailySchedule(store, lambda: _local_minute())
        self.scheduler: asyncio.Task[None] | None = None
        self.job: dict[str, Any] | None = None

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def state(self) -> dict[str, Any]:
        enabled = self.schedule.enabled
        due = self.schedule.due()
        return {
            'auth': self.client.auth_state(),
            'groups': self.store.list_groups(),
            'counts': self.store.counts(),
            'busy': self.busy,
            'job': self.job,
            'sync_log_limit': SYNC_LOG_LIMIT,
            'last_sync_date': self.store.get_meta('last_daily_sync_date') or None,
            'last_sync_at': self.store.get_meta('last_daily_sync_at') or None,
            'last_sync_attempt_at': self.store.get_meta('last_daily_sync_attempt_at') or None,
            'auto_daily_sync': enabled,
            'min_update_minutes': self.store.min_update_minutes,
            'daily_sync_time': due.strftime('%H:%M') if due else '',
            'next_sync_at': due.strftime('%Y-%m-%d %H:%M') if enabled and due else None,
            'today': _today_local(),
        }

    def catalog(self) -> dict[str, Any]:
        payload = catalog_payload()
        payload['groups'] = [
            {'key': g['key'], 'label': g['name'], 'is_system': g['is_system']}
            for g in self.store.list_groups()
        ]
        return payload

    # ---------- Custom Groups ----------
    def list_groups(self) -> list[dict[str, Any]]:
        return self.store.list_groups()

    def create_group(self, name: str) -> dict[str, Any]:
        group = self.store.create_group(name)
        return {'group': group, 'state': self.state()}

    def rename_group(self, key: str, name: str) -> dict[str, Any]:
        group = self.store.rename_group(key, name)
        return {'group': group, 'state': self.state()}

    def delete_group(self, key: str) -> dict[str, Any]:
        if self.busy:
            raise RuntimeError('当前正在同步数据，请等待完成后再删除分组。')
        self.store.delete_group(key)
        return {'deleted': key, 'state': self.state()}

    def set_auto_daily_sync(
        self, enabled: bool, daily_sync_time: str | None = None, min_update_minutes: int | None = None,
    ) -> dict[str, Any]:
        self.schedule.configure(enabled, daily_sync_time, min_update_minutes)
        if enabled:
            self.maybe_auto_daily_sync(scheduled=True)
        return self.state()

    # ---------- Auth ----------
    def save_credentials(self, *, mode: str, email: str = '', password: str = '', token: str = '') -> dict[str, Any]:
        if self.busy:
            raise RuntimeError('当前正在同步数据，请等待完成后再修改 API 凭证。')
        self.client.save_credentials(mode=mode, email=email, password=password, token=token)
        return self.state()

    def clear_credentials(self) -> dict[str, Any]:
        if self.busy:
            raise RuntimeError('当前正在同步数据，请等待完成后再解除绑定。')
        self.client.clear_credentials()
        return self.state()

    async def test_connection(self, test_tag: str = '#QRYU2892P') -> dict[str, Any]:
        raw = await self.client.get_player(test_tag)
        normalized = normalize_player_payload(raw)
        return {
            'ok': True,
            'auth': self.client.auth_state(),
            'sample_player': {
                'tag': normalized['tag'],
                'name': normalized['name'],
                'town_hall': normalized['town_hall'],
                'clan_name': normalized['clan_name'],
                'trophies': normalized['trophies'],
            },
        }

    # ---------- Live Lookup ----------
    async def lookup_matches(self, kind: str, name: str, after: str | None = None) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise ValueError('请输入名称')
        if kind == 'player':
            return {'items': self.store.find_players_by_name(name), 'after': None}

        page = await self.client.search_clans(name, after=after)
        fields = ('tag', 'name', 'level', 'member_count', 'points', 'badge_url', 'location', 'clan_type')
        items = []
        for raw in page.get('items') or []:
            clan = normalize_clan_payload(raw)
            items.append({key: clan[key] for key in fields})
        cursors = (page.get('paging') or {}).get('cursors') or {}
        return {'items': items, 'after': cursors.get('after')}

    async def lookup_player(self, tag: str) -> dict[str, Any]:
        tag = normalize_tag(tag)
        player = self.store.recent_players([tag], with_payload=True).get(tag)
        if player is None:
            player = normalize_player_payload(await self.client.get_player(tag))
            self.store.record_player_lookup(player)
            player['source'] = 'api'
        else:
            player.pop('payload_id')
            player['source'] = 'database'
        player['in_groups'] = self.store.player_groups_for_tag(tag)
        player['clan_in_db'] = bool(player.get('clan_tag') and self.store.has_saved_clan(player['clan_tag']))
        player['clan_history'] = self.store.player_clan_history(tag)
        return player

    def player_clan_history(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        return {'tag': clean, 'clans': self.store.player_clan_history(clean)}

    async def lookup_clan(self, tag: str) -> dict[str, Any]:
        tag = normalize_tag(tag)
        clan = self.store.get_clan(tag, history=True)
        if clan and self.store.is_recent(clan['updated_at']):
            clan['member_tags'] = [m['tag'] for m in (clan['payload'].get('member_summary') or []) if m.get('tag')]
            clan['source'] = 'database'
            return clan
        normalized = normalize_clan_payload(await self.client.get_clan(tag))
        saved = self.store.upsert_clan_data(normalized, lookup_only=True)
        normalized['followed'] = bool(saved and saved['followed'])
        normalized['source'] = 'api'
        return normalized

    async def verify_player_token(self, tag: str, token: str) -> dict[str, Any]:
        valid = await self.client.verify_player_token(tag, token)
        return {'tag': normalize_tag(tag), 'valid': valid}

    async def get_cached_asset(self, url: str) -> Path:
        return await self.client.get_cached_asset(url)

    def player_trends(
        self, group_type: str, tags: list[str], metrics: list[str], *,
        start_date: str | None = None, end_date: str | None = None,
    ) -> dict[str, Any]:
        return self.store.player_trends(group_type, tags, metrics, start_date=start_date, end_date=end_date)

    def snapshot_dates(self, group_type: str | None = None) -> list[str]:
        return self.store.list_snapshot_dates(group_type)

    # ---------- Player CRUD ----------
    def list_players(self, group_type: str) -> list[dict[str, Any]]:
        return self.store.list_players(group_type)

    async def add_player(
        self,
        group_type: str,
        tag: str,
        *,
        email: str | None = None,
        bind_date: str | None = None,
        note: str | None = None,
        fetch_now: bool = True,
    ) -> dict[str, Any]:
        player = self.store.add_player(group_type, tag, email=email, bind_date=bind_date, note=note)
        if fetch_now:
            return await self._refresh_player(player)
        return {'player': player, 'warning': None}

    async def _refresh_player(self, player: dict[str, Any]) -> dict[str, Any]:
        warning = None
        cached = self.store.recent_players([player['tag']]).get(player['tag'])
        if cached:
            self.store.refresh_player_groups(
                cached, [(player['group_type'], player['id'])], _today_local(), cached=True,
            )
        elif self.client.auth_state()['configured']:
            try:
                raw = await self.client.get_player(player['tag'])
                updated = self.store.upsert_player_data(
                    player['group_type'], normalize_player_payload(raw), expected_id=player['id'],
                )
                if updated is None:
                    warning = '玩家记录已变更，已忽略本次查询结果。'
                else:
                    player = updated
            except Exception as exc:
                warning = f'已保存标签，但即时拉取数据失败：{exc}'
        return {'player': player, 'warning': warning}

    async def edit_and_refresh_player(self, group_type: str, old_tag: str, **changes: str | None) -> dict[str, Any]:
        player = self.edit_player(group_type, old_tag, **changes)
        if player['tag'] != normalize_tag(old_tag):
            return await self._refresh_player(player)
        return {'player': player, 'warning': None}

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
        return self.store.edit_player(
            group_type, old_tag, new_tag=new_tag, email=email, bind_date=bind_date, note=note,
        )

    def delete_player(self, group_type: str, tag: str) -> None:
        self.store.delete_player(group_type, tag)

    def import_players(self, group_type: str, raw_text: str) -> dict[str, Any]:
        tags = parse_bulk_tags(raw_text)
        if not tags:
            raise ValueError('未解析到有效的玩家标签（请确保包含类似 #QRYU2892P 的标签）。')
        result = self.store.add_players_bulk(group_type, tags)
        return {**result, 'parsed': len(tags)}

    def workbench_devices(self, group: str, devices: list[dict[str, Any]]) -> dict[str, Any]:
        """Mark accounts eligible for import without changing the workbench records."""
        existing = self.store.player_tags(group)
        result = []
        for device in devices:
            accounts = []
            for account in device['accounts']:
                tag = account['tag'].strip()
                try:
                    tag = normalize_tag(tag)
                    valid = True
                except ValueError:
                    valid = False
                accounts.append({
                    **account, 'tag': tag, 'valid_tag': valid,
                    'already_in_group': valid and tag in existing,
                })
            result.append({
                **device, 'accounts': accounts, 'account_count': len(accounts),
                'valid_count': sum(a['valid_tag'] for a in accounts),
                'new_count': sum(a['valid_tag'] and not a['already_in_group'] for a in accounts),
            })
        return {'group': group, 'devices': result}

    def import_workbench_players(self, group_type: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        if not items:
            raise ValueError('请至少选择一个有效的工作台账号。')
        result = self.store.add_players_bulk_items(group_type, items)
        return {**result, 'selected': len(items)}

    # ---------- Clan CRUD ----------
    def list_clans(self) -> list[dict[str, Any]]:
        return self.store.list_clans()

    def list_war_logs(self, tag: str, *, regular_only: bool = False) -> list[dict[str, Any]]:
        return self.store.list_war_logs(tag, regular_only=regular_only)

    def list_cwl_wars(self, tag: str) -> list[dict[str, Any]]:
        return self.store.list_cwl_wars(tag)

    async def add_clan(self, tag: str, *, fetch_now: bool = True) -> dict[str, Any]:
        clan = self.store.add_clan(tag)
        warning = None
        if fetch_now and self.store.is_recent(clan['updated_at']):
            self.store.snapshot_cached_clan(clan, _today_local())
        elif fetch_now and self.client.auth_state()['configured']:
            try:
                raw_clan = await self.client.get_clan(clan['tag'])
                norm_clan = normalize_clan_payload(raw_clan)
                updated = self.store.upsert_clan_data(norm_clan, expected_id=clan['id'])
                if updated is None:
                    warning = '部落记录已变更，已忽略本次查询结果。'
                else:
                    clan = updated
                    if norm_clan['public_war_log']:
                        await refresh_war_logs(self.store, self.client, clan['tag'], clan['id'], 50)
                        await refresh_cwl_wars(self.store, self.client, clan['tag'], clan['id'])
            except Exception as exc:
                warning = f'已添加部落标签，但即时拉取数据失败：{exc}'
        return {'clan': clan, 'warning': warning}

    def delete_clan(self, tag: str) -> None:
        self.store.delete_clan(tag)

    def _build_clan_detail(self, clan: dict[str, Any], *, history: bool = False) -> dict[str, Any]:
        if history:
            members = self.store.history_clan_members(clan)
        else:
            members = self.store.list_clan_members(clan['tag'])
            if not members and clan.get('updated_at'):
                members = self.store.history_clan_members(clan)
        logs = self.store.list_war_logs(clan['tag'])
        cwl_wars = self.store.list_cwl_wars(clan['tag'])
        focus_tags = self.store.player_tags('focus_player')
        return {
            'clan': clan,
            'members': members,
            'war_log_count': len(logs),
            'cwl_war_count': len(cwl_wars),
            'focus_tags': sorted(focus_tags),
        }

    def get_clan_detail(self, tag: str, *, history: bool = False) -> dict[str, Any]:
        clan = self.store.get_clan(tag, history=history)
        if not clan:
            raise KeyError(f'未找到部落 {tag}')
        return self._build_clan_detail(clan, history=history)

    async def resolve_clan_detail(self, tag: str, *, refresh: bool = False) -> dict[str, Any]:
        """Return a clan detail from the local database when saved, falling back to the API once."""
        clean = normalize_tag(tag)
        clan = self.store.get_clan(clean, history=True)
        if clan and clan['updated_at'] and (not refresh or self.store.is_recent(clan['updated_at'])):
            detail = self._build_clan_detail(clan, history=not clan['followed'])
            detail['source'] = 'database'
            return detail
        raw = await self.client.get_clan(clean)
        normalized = normalize_clan_payload(raw)
        saved = self.store.upsert_clan_data(normalized, lookup_only=True)
        if saved is None:
            raise KeyError(f'未找到部落 {clean}')
        detail = self._build_clan_detail(saved, history=not saved['followed'])
        detail['source'] = 'api'
        return detail

    # ---------- War Tracking (Regular + CWL) ----------
    async def query_wars_for_clans(
        self,
        clan_tags: list[str],
        *,
        filter_player_tags: set[str] | None = None,
    ) -> dict[str, Any]:
        clean_tags = []
        seen: set[str] = set()
        for raw in clan_tags:
            try:
                c = normalize_tag(raw)
            except ValueError:
                continue
            if c not in seen:
                seen.add(c)
                clean_tags.append(c)

        if not clean_tags:
            return {'wars': [], 'errors': []}

        raw_wars, errors = await self.client.get_current_wars(clean_tags)
        wars: list[dict[str, Any]] = []
        for raw in raw_wars:
            state = raw.get('state')
            if state in ('notInWar', 'private', None):
                continue
            norm = normalize_war_payload(
                raw,
                is_cwl=bool(raw.get('_is_cwl')),
                cwl_round=raw.get('_cwl_round'),
            )
            if filter_player_tags is not None:
                matched_members = [m for m in norm['clan']['members'] if m['tag'] in filter_player_tags]
                if not matched_members:
                    continue
                norm['matched_members'] = matched_members
            else:
                norm['matched_members'] = norm['clan']['members']
            wars.append(norm)

        order = {'inWar': 0, 'preparation': 1, 'warEnded': 2}
        wars.sort(key=lambda w: (order.get(w['state'], 9), w['clan'].get('name') or ''))
        return {'wars': wars, 'errors': errors}

    async def query_wars_for_group(self, group_type: str) -> dict[str, Any]:
        players = self.store.list_players(group_type)
        player_tags = {p['tag'] for p in players}
        if not player_tags:
            return {'wars': [], 'errors': [], 'clan_count': 0}

        # Check all followed clans AND any unique clan_tag these players currently belong to
        clan_tags: list[str] = [c['tag'] for c in self.store.list_clans()]
        for p in players:
            if p.get('clan_tag') and p['clan_tag'] not in clan_tags:
                clan_tags.append(p['clan_tag'])

        result = await self.query_wars_for_clans(clan_tags, filter_player_tags=player_tags)
        result['clan_count'] = len(clan_tags)
        return result

    # ---------- Background Sync Jobs ----------
    def start_sync(self, scope: str, *, trigger: str = 'manual') -> dict[str, Any]:
        groups = {g['key']: g['name'] for g in self.store.list_groups()}
        if scope not in (*groups.keys(), 'clans', 'all'):
            raise ValueError(f'无效的同步范围：{scope}')
        if self.busy:
            raise RuntimeError('已有同步任务正在运行，请等待完成。')
        if not self.client.auth_state()['configured']:
            raise RuntimeError('尚未配置 CoC 官方 API 凭证，请先在「更新设置」中绑定。')

        scope_label = {
            **groups,
            'clans': '关注部落及成员',
            'all': '全部数据与每日快照',
        }[scope]
        job = SyncJob(self.store, self.client, scope, scope_label, _today_local(), trigger)
        self.job = job.state
        self.task = asyncio.create_task(job.run())
        return self.state()

    def start_scheduler(self) -> None:
        if not self.scheduler or self.scheduler.done():
            self.scheduler = asyncio.create_task(self.schedule.run(self._start_daily_sync))

    def _start_daily_sync(self, trigger: str = 'timed') -> bool:
        if self.busy or not self.client.auth_state()['configured']:
            return False
        if not self.store.has_sync_targets():
            return False
        self.start_sync('all', trigger=trigger)
        return True

    def maybe_auto_daily_sync(self, *, scheduled: bool = False) -> bool:
        trigger = 'timed' if scheduled else 'open'
        return self.schedule.maybe_start(scheduled, lambda: self._start_daily_sync(trigger))

    async def close(self) -> None:
        tasks = [task for task in (self.scheduler, self.task) if task and not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.store.close()
