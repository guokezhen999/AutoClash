"""High-level ClashSearch orchestration: live queries, background sync jobs, war tracker, and daily snapshots."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Any

from autoclash.search.catalog import (
    catalog_payload,
    normalize_clan_payload,
    normalize_player_payload,
    normalize_tag,
    normalize_war_log_item,
    normalize_war_payload,
)
from autoclash.search.client import ClashApiClient, ClashPrivateLogError
from autoclash.search.store import SearchStore

_TAG_FINDER = re.compile(r'#[0-9A-Za-z]{3,16}')


def _today_local() -> str:
    return datetime.now().astimezone().strftime('%Y-%m-%d')


def _now_local_str() -> str:
    return datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')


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
        self.job: dict[str, Any] | None = None

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def state(self) -> dict[str, Any]:
        return {
            'auth': self.client.auth_state(),
            'groups': self.store.list_groups(),
            'counts': self.store.counts(),
            'busy': self.busy,
            'job': self.job,
            'last_sync_date': self.store.get_meta('last_daily_sync_date') or None,
            'last_sync_at': self.store.get_meta('last_daily_sync_at') or None,
            'auto_daily_sync': self.store.get_meta('auto_daily_sync', '1') == '1',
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

    def set_auto_daily_sync(self, enabled: bool) -> dict[str, Any]:
        self.store.set_meta('auto_daily_sync', '1' if enabled else '0')
        return self.state()

    # ---------- Auth ----------
    def save_credentials(self, *, mode: str, email: str = '', password: str = '', token: str = '') -> dict[str, Any]:
        if self.busy:
            raise RuntimeError('当前正在同步数据，请等待完成后再修改 API 配置。')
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
    async def lookup_player(self, tag: str) -> dict[str, Any]:
        raw = await self.client.get_player(tag)
        normalized = normalize_player_payload(raw)
        normalized['in_groups'] = self.store.player_groups_for_tag(normalized['tag'])
        return normalized

    async def lookup_clan(self, tag: str) -> dict[str, Any]:
        raw = await self.client.get_clan(tag)
        normalized = normalize_clan_payload(raw)
        normalized['followed'] = self.store.get_clan(normalized['tag']) is not None
        return normalized

    async def verify_player_token(self, tag: str, token: str) -> dict[str, Any]:
        valid = await self.client.verify_player_token(tag, token)
        return {'tag': normalize_tag(tag), 'valid': valid}

    # ---------- Player CRUD ----------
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
        warning = None
        if fetch_now and self.client.auth_state()['configured']:
            try:
                raw = await self.client.get_player(player['tag'])
                player = self.store.upsert_player_data(group_type, normalize_player_payload(raw), record_snapshot=True)
            except Exception as exc:
                warning = f'已添加标签，但即时拉取数据失败：{exc}'
        return {'player': player, 'warning': warning}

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

    def import_workbench_players(self, group_type: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        if not items:
            raise ValueError('请至少选择一个有效的工作台账号。')
        result = self.store.add_players_bulk_items(group_type, items)
        return {**result, 'selected': len(items)}

    # ---------- Clan CRUD ----------
    async def add_clan(self, tag: str, *, fetch_now: bool = True) -> dict[str, Any]:
        clan = self.store.add_clan(tag)
        warning = None
        if fetch_now and self.client.auth_state()['configured']:
            try:
                raw_clan = await self.client.get_clan(clan['tag'])
                norm_clan = normalize_clan_payload(raw_clan)
                clan = self.store.upsert_clan_data(norm_clan, record_snapshot=True)
                if norm_clan['public_war_log']:
                    try:
                        raw_logs = await self.client.get_war_log(clan['tag'], limit=20)
                        self.store.upsert_war_logs([normalize_war_log_item(item, clan['tag']) for item in raw_logs])
                    except ClashPrivateLogError:
                        pass
            except Exception as exc:
                warning = f'已添加部落标签，但即时拉取数据失败：{exc}'
        return {'clan': clan, 'warning': warning}

    def delete_clan(self, tag: str) -> None:
        self.store.delete_clan(tag)

    def get_clan_detail(self, tag: str) -> dict[str, Any]:
        clan = self.store.get_clan(tag)
        if not clan:
            raise KeyError(f'未找到关注部落 {tag}')
        members = self.store.list_clan_members(clan['tag'])
        logs = self.store.list_war_logs(clan['tag'])
        focus_tags = {p['tag'] for p in self.store.list_players('focus_player')}
        return {
            'clan': clan,
            'members': members,
            'war_log_count': len(logs),
            'focus_tags': sorted(focus_tags),
        }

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
    def start_sync(self, scope: str) -> dict[str, Any]:
        groups = {g['key']: g['name'] for g in self.store.list_groups()}
        if scope not in (*groups.keys(), 'clans', 'all'):
            raise ValueError(f'无效的同步范围：{scope}')
        if self.busy:
            raise RuntimeError('已有同步任务正在运行，请等待完成。')
        if not self.client.auth_state()['configured']:
            raise RuntimeError('尚未配置 CoC 官方 API 凭证，请先在「API 配置」中绑定。')

        scope_label = {
            **groups,
            'clans': '关注部落及成员',
            'all': '全部数据与每日快照',
        }[scope]
        self.job = {
            'scope': scope,
            'label': scope_label,
            'status': 'running',
            'message': f'正在准备更新{scope_label}…',
            'updated_players': 0,
            'updated_clans': 0,
            'updated_members': 0,
            'updated_war_logs': 0,
            'errors': [],
            'started_at': _now_local_str(),
            'finished_at': None,
        }
        self.task = asyncio.create_task(self._run_sync(scope))
        return self.state()

    def maybe_auto_daily_sync(self) -> bool:
        if self.busy:
            return False
        if self.store.get_meta('auto_daily_sync', '1') != '1':
            return False
        if not self.client.auth_state()['configured']:
            return False
        total_players = sum(g['count'] for g in self.store.list_groups())
        if total_players + self.store.counts().get('clans', 0) == 0:
            return False
        if self.store.get_meta('last_daily_sync_date') == _today_local():
            return False
        self.start_sync('all')
        return True

    async def _sync_player_group(self, group_type: str) -> None:
        group = self.store.get_group(group_type)
        if not group:
            return
        players = self.store.list_players(group_type)
        tags = [p['tag'] for p in players]
        if not tags:
            return
        label = group['name']
        if self.job:
            self.job['message'] = f'正在更新{label}（共 {len(tags)} 个）…'
        raw_players, errors = await self.client.get_players(tags)
        today = _today_local()
        for raw in raw_players:
            self.store.upsert_player_data(
                group_type,
                normalize_player_payload(raw),
                record_snapshot=True,
                snapshot_date=today,
            )
            if self.job:
                self.job['updated_players'] += 1
        if self.job and errors:
            self.job['errors'].extend(errors)

    async def _sync_clans(self) -> None:
        clans = self.store.list_clans()
        clan_tags = [c['tag'] for c in clans]
        if not clan_tags:
            return
        if self.job:
            self.job['message'] = f'正在更新关注部落（共 {len(clan_tags)} 个）…'
        raw_clans, errors = await self.client.get_clans(clan_tags)
        if self.job and errors:
            self.job['errors'].extend(errors)

        today = _today_local()
        for idx, raw_clan in enumerate(raw_clans, start=1):
            norm_clan = normalize_clan_payload(raw_clan)
            self.store.upsert_clan_data(norm_clan, record_snapshot=True, snapshot_date=today)
            if self.job:
                self.job['updated_clans'] += 1

            member_tags = norm_clan['member_tags']
            if member_tags:
                if self.job:
                    self.job['message'] = (
                        f"正在更新部落「{norm_clan['name']}」成员（{idx}/{len(raw_clans)}，{len(member_tags)} 人）…"
                    )
                raw_members, m_errors = await self.client.get_players(member_tags)
                norm_members = [normalize_player_payload(m) for m in raw_members]
                self.store.replace_clan_members(norm_clan['tag'], norm_members)
                if self.job:
                    self.job['updated_members'] += len(norm_members)
                    if m_errors:
                        self.job['errors'].extend(m_errors)

            if norm_clan['public_war_log']:
                if self.job:
                    self.job['message'] = f"正在同步部落「{norm_clan['name']}」历史战绩…"
                try:
                    raw_logs = await self.client.get_war_log(norm_clan['tag'], limit=50)
                    count = self.store.upsert_war_logs(
                        [normalize_war_log_item(item, norm_clan['tag']) for item in raw_logs]
                    )
                    if self.job:
                        self.job['updated_war_logs'] += count
                except ClashPrivateLogError:
                    pass
                except Exception as exc:
                    if self.job:
                        self.job['errors'].append({'tag': norm_clan['tag'], 'error': f'战绩同步失败：{exc}'})

    async def _run_sync(self, scope: str) -> None:
        try:
            if scope == 'clans':
                await self._sync_clans()
            elif scope == 'all':
                for g in self.store.list_groups():
                    await self._sync_player_group(g['key'])
                await self._sync_clans()
                self.store.set_meta('last_daily_sync_date', _today_local())
                self.store.set_meta('last_daily_sync_at', _now_local_str())
            else:
                await self._sync_player_group(scope)

            if self.job:
                err_cnt = len(self.job['errors'])
                parts = []
                if self.job['updated_players']:
                    parts.append(f"玩家 {self.job['updated_players']} 条")
                if self.job['updated_clans']:
                    parts.append(f"部落 {self.job['updated_clans']} 个")
                if self.job['updated_members']:
                    parts.append(f"成员 {self.job['updated_members']} 人")
                if self.job['updated_war_logs']:
                    parts.append(f"战绩 {self.job['updated_war_logs']} 场")
                summary = '、'.join(parts) if parts else '暂无需要更新的数据'
                if err_cnt:
                    summary += f'（{err_cnt} 项失败）'
                self.job['status'] = 'done'
                self.job['message'] = f'更新完成：{summary}'
                self.job['finished_at'] = _now_local_str()
        except asyncio.CancelledError:
            if self.job:
                self.job['status'] = 'cancelled'
                self.job['message'] = '同步任务已取消。'
                self.job['finished_at'] = _now_local_str()
            raise
        except Exception as exc:
            logging.exception('ClashSearch 同步任务异常')
            if self.job:
                self.job['status'] = 'error'
                self.job['message'] = f'同步失败：{exc}'
                self.job['finished_at'] = _now_local_str()

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.store.close()
