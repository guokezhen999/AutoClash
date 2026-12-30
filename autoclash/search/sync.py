"""One search refresh, including its request plan, progress and snapshot outcome."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from datetime import datetime
from typing import Any

from autoclash.search.client import ClashApiClient
from autoclash.search.errors import ClashNotFoundError, ClashPrivateLogError
from autoclash.search.normalize import (
    normalize_clan_payload, normalize_cwl_war_item, normalize_player_payload, normalize_tag, normalize_war_log_item,
)
from autoclash.search.store import SearchStore


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


async def refresh_war_logs(store: SearchStore, client: ClashApiClient, tag: str, row_id: int, limit: int) -> int:
    try:
        logs = await client.get_war_log(tag, limit=limit)
    except ClashPrivateLogError:
        return 0
    if not store.follows_clan(tag, row_id):
        return 0
    return store.upsert_war_logs([normalize_war_log_item(item, tag) for item in logs])


async def refresh_cwl_wars(store: SearchStore, client: ClashApiClient, tag: str, row_id: int) -> int:
    finished = store.finished_cwl_war_tags(tag)
    try:
        wars = await client.get_cwl_wars(tag, skip_war_tags=finished)
    except (ClashPrivateLogError, ClashNotFoundError):
        return 0
    if not store.follows_clan(tag, row_id):
        return 0
    return store.upsert_cwl_wars([normalize_cwl_war_item(item, tag) for item in wars])


def _roster(members: Any, count: int | None) -> list[str]:
    # Only a complete roster can establish which players actually left.
    if not isinstance(members, list):
        raise ValueError('部落成员名单缺失，已保留原有数据。')
    tags = [normalize_tag(m.get('tag')) for m in members]
    if len(set(tags)) != len(tags) or (count is not None and int(count) != len(tags)):
        raise ValueError('部落成员名单不完整，已保留原有数据。')
    return tags


class SyncJob:
    def __init__(self, store: SearchStore, client: ClashApiClient, scope: str, label: str,
                 snapshot_date: str, trigger: str = 'manual'):
        self.store = store
        self.client = client
        self.scope = scope
        self.state: dict[str, Any] = {
            'scope': scope, 'label': label, 'trigger': trigger, 'status': 'running', 'result': None,
            'message': f'正在准备更新{label}…',
            'updated_players': 0, 'updated_clans': 0, 'updated_members': 0, 'updated_war_logs': 0,
            'cached_profiles': 0, 'errors': [], 'started_at': _now(), 'finished_at': None,
        }
        # Keep a single snapshot date even if the batch crosses midnight.
        self.date = snapshot_date

    def _error(self, tag: str, exc: Exception) -> None:
        self.state['errors'].append({'tag': tag, 'error': str(exc)})

    async def _clans(self) -> list[dict[str, Any]]:
        targets = {row['tag']: row['id'] for row in self.store.clan_targets()}
        if not targets:
            return []
        self.state['message'] = f'正在更新关注部落（共 {len(targets)} 个）…'
        clans = []
        pending = []
        for tag, row_id in targets.items():
            clan = self.store.get_clan(tag)
            if not clan or not self.store.is_recent(clan['updated_at']):
                pending.append(tag)
                continue
            # The stored roster can still contain players due for their own refresh.
            try:
                roster = _roster(clan['payload'].get('member_summary'), clan['member_count'])
            except (TypeError, ValueError, AttributeError):
                # An incomplete cached summary must not imply any departures.
                roster = self.store.clan_member_tags(tag)
            self.store.snapshot_cached_clan(clan, self.date)
            clans.append({'id': row_id, 'tag': tag, 'name': clan['name'], 'roster': roster,
                          'refresh_logs': False})
            self.state['cached_profiles'] += 1
        if not pending:
            return clans
        rows, errors = await self.client.get_clans(pending)
        self.state['errors'].extend(errors)
        for raw in rows:
            try:
                roster = _roster(raw.get('memberList'), raw.get('members'))
                clan = normalize_clan_payload(raw)
                row_id = targets[clan['tag']]
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                self._error(raw.get('tag', ''), exc)
                continue
            saved = self.store.upsert_clan_data(clan, snapshot_date=self.date, expected_id=row_id)
            if saved is not None:
                clans.append({'id': row_id, 'tag': clan['tag'], 'name': clan['name'],
                              'roster': roster, 'refresh_logs': clan['public_war_log']})
                self.state['updated_clans'] += 1
        return clans

    async def _refresh(self) -> None:
        # Capture row IDs before any network wait. A replacement with the
        # same tag is a new subscription and must not receive an old response.
        groups: dict[str, list[tuple[str, int]]] = defaultdict(list)
        if self.scope != 'clans':
            for row in self.store.player_targets(None if self.scope == 'all' else self.scope):
                groups[row['tag']].append((row['group_type'], row['id']))
        clans = await self._clans() if self.scope in ('all', 'clans') else []
        member_tags = dict.fromkeys(tag for clan in clans for tag in clan['roster'])
        tags = list(dict.fromkeys([*groups, *member_tags]))
        members = {}
        saved_tags: set[str] = set()
        # Bound raw payload memory and yield to the web loop between batches.
        for start in range(0, len(tags), 100):
            self.state['message'] = f'正在更新玩家和部落成员（{start}/{len(tags)}）…'
            batch = tags[start:start + 100]
            cached = self.store.recent_players(batch)
            # Cached members are already linked by roster in replace_clan_members.
            for tag, profile in cached.items():
                if tag in groups:
                    self.store.refresh_player_groups(profile, groups[tag], self.date, cached=True)
            self.state['cached_profiles'] += len(cached)
            pending = [tag for tag in batch if tag not in cached]
            if not pending:
                await asyncio.sleep(0)
                continue
            rows, errors = await self.client.get_players(pending)
            self.state['errors'].extend(errors)
            for raw in rows:
                try:
                    player = normalize_player_payload(raw)
                except (KeyError, TypeError, ValueError, AttributeError) as exc:
                    self._error(raw.get('tag', ''), exc)
                    continue
                tag = player['tag']
                if tag in groups:
                    updated = self.store.refresh_player_groups(player, groups[tag], self.date)
                    self.state['updated_players'] += updated
                    if updated and tag in member_tags:
                        saved_tags.add(tag)
                if tag in member_tags:
                    members[tag] = player

        for clan in clans:
            tag = clan['tag']
            if not self.store.follows_clan(tag, clan['id']):
                continue
            roster = clan['roster']
            details = [members[t] for t in roster if t in members]
            self.store.replace_clan_members(tag, details, roster=roster, saved_tags=saved_tags)
            saved_tags.update(m['tag'] for m in details)
            self.state['updated_members'] += len(details)
            if clan['refresh_logs']:
                self.state['message'] = f"正在同步部落「{clan['name']}」历史战绩…"
                try:
                    self.state['updated_war_logs'] += await refresh_war_logs(self.store, self.client, tag, clan['id'], 50)
                except Exception as exc:
                    self._error(tag, exc)
                try:
                    self.state['updated_war_logs'] += await refresh_cwl_wars(self.store, self.client, tag, clan['id'])
                except Exception as exc:
                    self._error(tag, exc)

    def _finish(self) -> None:
        counts = [('players', '玩家'), ('clans', '部落'), ('members', '成员'), ('war_logs', '战绩')]
        parts = [f'{label} {count}' for key, label in counts if (count := self.state[f'updated_{key}'])]
        if self.state['cached_profiles']:
            parts.append(f"复用本地资料 {self.state['cached_profiles']}")
        errors = self.state['errors']
        if errors:
            result = 'partial' if parts else 'failed'
            summary = '部分更新完成' if parts else '更新失败'
            message = f"{summary}（{len(errors)} 项失败）：{errors[0]['tag']} {errors[0]['error']}"
        else:
            result = 'success'
            message = '更新完成：' + '、'.join(parts) if parts else '暂无需要更新的数据'
        finished = _now()
        if self.scope == 'all' and parts and result == 'success':
            self.store.set_meta_values({'last_daily_sync_date': self.date, 'last_daily_sync_at': finished})
        # Keep the existing lifecycle status for clients that poll /state.
        self.state.update(status='error' if result == 'failed' else 'done',
                          result=result, message=message, finished_at=finished)

    async def run(self) -> None:
        started = time.monotonic()
        try:
            if self.scope == 'all':
                self.store.set_meta('last_daily_sync_attempt_at', self.state['started_at'])
            await self._refresh()
            self._finish()
        except asyncio.CancelledError:
            self.state.update(status='cancelled', result='cancelled', message='同步任务已取消。', finished_at=_now())
            raise
        except Exception as exc:
            logging.exception('ClashSearch 同步任务异常')
            self._error('', exc)
            self.state.update(status='error', result='failed', message=f'同步失败：{exc}', finished_at=_now())
        finally:
            self.state['duration_seconds'] = round(time.monotonic() - started, 1)
            try:
                self.state['id'] = self.store.record_sync(self.state)
            except Exception:
                logging.exception('保存更新日志失败')
                self.state['message'] += '（本次更新日志保存失败）'
