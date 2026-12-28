"""FastAPI router for ClashSearch (/search page and /api/search/* endpoints)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from autoclash.search.catalog import normalize_tag
from autoclash.search.client import ClashApiError, ClashAuthError, ClashNotFoundError
from autoclash.search.service import SearchService

STATIC = Path(__file__).with_name('static')
router = APIRouter()


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CredentialsBody(_Strict):
    mode: Literal['developer', 'token']
    email: str = ''
    password: str = ''
    token: str = ''


class TestConnectionBody(_Strict):
    tag: str = '#QRYU2892P'


class SettingsBody(_Strict):
    auto_daily_sync: bool


class PlayerCreateBody(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    bind_date: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=300)
    fetch_now: bool = True


class PlayerEditBody(_Strict):
    new_tag: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    bind_date: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=300)


class GroupNameBody(_Strict):
    name: str = Field(min_length=1, max_length=32)


class BulkImportBody(_Strict):
    text: str = Field(min_length=1, max_length=500_000)


class WorkbenchImportItem(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    note: Optional[str] = Field(default=None, max_length=300)


class WorkbenchImportBody(_Strict):
    items: list[WorkbenchImportItem] = Field(min_length=1, max_length=1000)


class ClanCreateBody(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    fetch_now: bool = True


class ClanWarsBody(_Strict):
    clan_tags: list[str] = Field(min_length=1, max_length=50)


class SyncBody(_Strict):
    scope: str = Field(min_length=1, max_length=64)


class TrendsBody(_Strict):
    group_type: str = Field(min_length=1, max_length=64)
    tags: list[str] = Field(min_length=1, max_length=30)
    metrics: list[str] = Field(min_length=1, max_length=30)
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class VerifyTokenBody(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    token: str = Field(min_length=1, max_length=64)


def _svc(request: Request) -> SearchService:
    svc = getattr(request.app.state, 'search', None)
    if svc is None:
        raise HTTPException(503, '数据查询模块尚未初始化')
    return svc


def _workbench_store(request: Request):
    store = getattr(request.app.state, 'store', None)
    if store is None:
        raise HTTPException(503, '工作台数据存储尚未初始化')
    return store


def _raise_api_error(exc: Exception) -> None:
    if isinstance(exc, ClashNotFoundError):
        raise HTTPException(404, str(exc)) from exc
    if isinstance(exc, ClashAuthError):
        raise HTTPException(401, str(exc)) from exc
    if isinstance(exc, ClashApiError):
        raise HTTPException(502, str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(422, str(exc)) from exc
    if isinstance(exc, KeyError):
        raise HTTPException(404, exc.args[0] if exc.args else '记录不存在') from exc
    if isinstance(exc, RuntimeError):
        raise HTTPException(409, str(exc)) from exc
    raise exc


@router.get('/search')
async def search_page():
    return FileResponse(STATIC / 'search.html')


@router.get('/api/search/state')
async def search_state(request: Request, auto_sync: bool = False):
    svc = _svc(request)
    if auto_sync:
        svc.maybe_auto_daily_sync()
    return svc.state()


@router.get('/api/search/catalog')
async def search_catalog(request: Request):
    return _svc(request).catalog()


@router.put('/api/search/credentials')
async def search_save_credentials(request: Request, body: CredentialsBody):
    try:
        return _svc(request).save_credentials(
            mode=body.mode,
            email=body.email,
            password=body.password,
            token=body.token,
        )
    except Exception as exc:
        _raise_api_error(exc)


@router.delete('/api/search/credentials')
async def search_clear_credentials(request: Request):
    try:
        return _svc(request).clear_credentials()
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/test')
async def search_test_connection(request: Request, body: TestConnectionBody | None = None):
    tag = body.tag if body else '#QRYU2892P'
    try:
        return await _svc(request).test_connection(tag)
    except Exception as exc:
        _raise_api_error(exc)


@router.patch('/api/search/settings')
async def search_update_settings(request: Request, body: SettingsBody):
    return _svc(request).set_auto_daily_sync(body.auto_daily_sync)


@router.get('/api/search/lookup/player')
async def search_lookup_player(request: Request, tag: str = Query(..., min_length=1)):
    try:
        return await _svc(request).lookup_player(tag)
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/lookup/clan')
async def search_lookup_clan(request: Request, tag: str = Query(..., min_length=1)):
    try:
        return await _svc(request).lookup_clan(tag)
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/verify-token')
async def search_verify_token(request: Request, body: VerifyTokenBody):
    try:
        return await _svc(request).verify_player_token(body.tag, body.token)
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/groups')
async def search_list_groups(request: Request):
    return {'groups': _svc(request).list_groups()}


@router.post('/api/search/groups', status_code=201)
async def search_create_group(request: Request, body: GroupNameBody):
    try:
        return _svc(request).create_group(body.name)
    except Exception as exc:
        _raise_api_error(exc)


@router.patch('/api/search/groups/{group}')
async def search_rename_group(request: Request, group: str, body: GroupNameBody):
    try:
        return _svc(request).rename_group(group, body.name)
    except Exception as exc:
        _raise_api_error(exc)


@router.delete('/api/search/groups/{group}')
async def search_delete_group(request: Request, group: str):
    try:
        return _svc(request).delete_group(group)
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/players/{group}')
async def search_list_players(request: Request, group: str):
    try:
        return {'group': group, 'players': _svc(request).store.list_players(group)}
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/players/{group}', status_code=201)
async def search_add_player(request: Request, group: str, body: PlayerCreateBody):
    try:
        return await _svc(request).add_player(
            group,
            body.tag,
            email=body.email,
            bind_date=body.bind_date,
            note=body.note,
            fetch_now=body.fetch_now,
        )
    except Exception as exc:
        _raise_api_error(exc)


@router.put('/api/search/players/{group}/{tag}')
async def search_edit_player(request: Request, group: str, tag: str, body: PlayerEditBody):
    try:
        player = _svc(request).edit_player(
            group,
            tag,
            new_tag=body.new_tag,
            email=body.email,
            bind_date=body.bind_date,
            note=body.note,
        )
        return {'player': player}
    except Exception as exc:
        _raise_api_error(exc)


@router.delete('/api/search/players/{group}/{tag}')
async def search_delete_player(request: Request, group: str, tag: str):
    try:
        _svc(request).delete_player(group, tag)
        return {'deleted': tag}
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/players/{group}/import')
async def search_import_players(request: Request, group: str, body: BulkImportBody):
    try:
        return _svc(request).import_players(group, body.text)
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/workbench/devices')
async def search_workbench_devices(request: Request, group: str = Query(default='my_player')):
    try:
        svc = _svc(request)
        wb_store = _workbench_store(request)
        existing_tags = {p['tag'] for p in svc.store.list_players(group)}
        device_rows = wb_store.db.execute(
            'SELECT serial, model, last_seen_at, scan_id FROM devices ORDER BY serial'
        ).fetchall()
        devices = []
        for dev in device_rows:
            scan_id = dev['scan_id']
            acc_rows = (
                wb_store.db.execute(
                    '''SELECT id, display_name, village, tag, town_hall
                       FROM accounts WHERE serial=? AND scan_id=? ORDER BY position''',
                    (dev['serial'], scan_id),
                ).fetchall()
                if scan_id
                else []
            )
            accounts = []
            valid_count = 0
            new_count = 0
            for row in acc_rows:
                raw_tag = (row['tag'] or '').strip()
                norm_tag = ''
                valid_tag = False
                if raw_tag:
                    try:
                        norm_tag = normalize_tag(raw_tag)
                        valid_tag = True
                    except ValueError:
                        norm_tag = raw_tag
                already_in_group = valid_tag and (norm_tag in existing_tags)
                if valid_tag:
                    valid_count += 1
                    if not already_in_group:
                        new_count += 1
                accounts.append({
                    'id': row['id'],
                    'name': row['display_name'] or '',
                    'village': row['village'] or '',
                    'tag': norm_tag,
                    'town_hall': row['town_hall'],
                    'valid_tag': valid_tag,
                    'already_in_group': already_in_group,
                })
            devices.append({
                'serial': dev['serial'],
                'model': dev['model'] or dev['serial'],
                'last_seen_at': dev['last_seen_at'],
                'account_count': len(accounts),
                'valid_count': valid_count,
                'new_count': new_count,
                'accounts': accounts,
            })
        return {'group': group, 'devices': devices}
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/players/{group}/import-workbench')
async def search_import_workbench_players(request: Request, group: str, body: WorkbenchImportBody):
    try:
        return _svc(request).import_workbench_players(
            group,
            [item.model_dump() for item in body.items],
        )
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/clans')
async def search_list_clans(request: Request):
    return {'clans': _svc(request).store.list_clans()}


@router.post('/api/search/clans', status_code=201)
async def search_add_clan(request: Request, body: ClanCreateBody):
    try:
        return await _svc(request).add_clan(body.tag, fetch_now=body.fetch_now)
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/clans/{tag}')
async def search_clan_detail(request: Request, tag: str):
    try:
        return _svc(request).get_clan_detail(tag)
    except Exception as exc:
        _raise_api_error(exc)


@router.delete('/api/search/clans/{tag}')
async def search_delete_clan(request: Request, tag: str):
    try:
        _svc(request).delete_clan(tag)
        return {'deleted': tag}
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/clans/{tag}/warlog')
async def search_clan_warlog(request: Request, tag: str, regular_only: bool = False):
    try:
        logs = _svc(request).store.list_war_logs(tag, regular_only=regular_only)
        return {'clan_tag': tag, 'logs': logs}
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/wars/group/{group}')
async def search_group_wars(request: Request, group: str):
    try:
        return await _svc(request).query_wars_for_group(group)
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/wars/clans')
async def search_clans_wars(request: Request, body: ClanWarsBody):
    try:
        return await _svc(request).query_wars_for_clans(body.clan_tags)
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/sync', status_code=202)
async def search_start_sync(request: Request, body: SyncBody):
    try:
        return _svc(request).start_sync(body.scope)
    except Exception as exc:
        _raise_api_error(exc)


@router.post('/api/search/trends')
async def search_player_trends(request: Request, body: TrendsBody):
    try:
        return _svc(request).store.player_trends(
            body.group_type,
            body.tags,
            body.metrics,
            start_date=body.start_date,
            end_date=body.end_date,
        )
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/trends/dates')
async def search_trend_dates(request: Request, group_type: Optional[str] = None):
    try:
        return {'dates': _svc(request).store.list_snapshot_dates(group_type)}
    except Exception as exc:
        _raise_api_error(exc)


@router.get('/api/search/asset')
async def search_asset_proxy(request: Request, url: str = Query(..., min_length=10, max_length=512)):
    try:
        path = await _svc(request).client.get_cached_asset(url)
        return FileResponse(path, media_type='image/png')
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f'获取官方图片资源失败：{exc}') from exc
