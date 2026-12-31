"""FastAPI router for ClashSearch (/search page and /api/search/* endpoints)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from autoclash.search.errors import ClashApiError, ClashAuthError, ClashNotFoundError
from autoclash.search.service import SearchService

STATIC = Path(__file__).with_name('static')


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
    auto_daily_sync: bool | None = None
    daily_sync_time: str | None = None
    min_update_minutes: int | None = Field(default=None, ge=0, strict=True)


class PlayerCreateBody(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    bind_date: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=300)
    fetch_now: bool = True


class RecentLookup(_Strict):
    tag: str = Field(min_length=1, max_length=32)
    name: str = Field(max_length=200)


class RecentPlayersBody(_Strict):
    players: list[RecentLookup] = Field(min_length=1, max_length=6)


class RecentClansBody(_Strict):
    clans: list[RecentLookup] = Field(min_length=1, max_length=6)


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


async def _search_errors():
    """Translate search errors here without affecting other FastAPI routers."""
    try:
        yield
    except ClashNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ClashAuthError as exc:
        raise HTTPException(401, str(exc)) from exc
    except ClashApiError as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, exc.args[0] if exc.args else '记录不存在') from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


router = APIRouter(dependencies=[Depends(_search_errors)])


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
    return _svc(request).save_credentials(**body.model_dump())


@router.delete('/api/search/credentials')
async def search_clear_credentials(request: Request):
    return _svc(request).clear_credentials()


@router.post('/api/search/test')
async def search_test_connection(request: Request, body: TestConnectionBody | None = None):
    tag = body.tag if body else '#QRYU2892P'
    return await _svc(request).test_connection(tag)


@router.patch('/api/search/settings')
async def search_update_settings(request: Request, body: SettingsBody):
    svc = _svc(request)
    enabled = svc.schedule.enabled if body.auto_daily_sync is None else body.auto_daily_sync
    return svc.set_auto_daily_sync(enabled, body.daily_sync_time, body.min_update_minutes)


@router.get('/api/search/lookup/{kind}/matches')
async def search_lookup_matches(
    request: Request, kind: Literal['player', 'clan'], name: str = Query(..., min_length=1),
    after: str | None = None,
):
    return await _svc(request).lookup_matches(kind, name, after)


@router.get('/api/search/lookup/player')
async def search_lookup_player(request: Request, tag: str = Query(..., min_length=1)):
    return await _svc(request).lookup_player(tag)


@router.get('/api/search/lookup/clan')
async def search_lookup_clan(request: Request, tag: str = Query(..., min_length=1)):
    return await _svc(request).lookup_clan(tag)


@router.get('/api/search/history/players')
async def search_player_history(request: Request):
    return {'players': _svc(request).store.player_history()}


@router.get('/api/search/history/players/{tag}/clans')
async def search_player_clan_history(request: Request, tag: str):
    return _svc(request).player_clan_history(tag)


@router.post('/api/search/history/players/import')
async def search_import_recent_players(request: Request, body: RecentPlayersBody):
    _svc(request).store.import_recent_players(body.model_dump()['players'])
    return {'ok': True}


@router.get('/api/search/history/clans')
async def search_clan_history(request: Request):
    return {'clans': _svc(request).store.clan_history()}


@router.post('/api/search/history/clans/import')
async def search_import_recent_clans(request: Request, body: RecentClansBody):
    _svc(request).store.import_recent_clans(body.model_dump()['clans'])
    return {'ok': True}


@router.get('/api/search/history/clans/{tag}')
async def search_history_clan_detail(request: Request, tag: str):
    return _svc(request).get_clan_detail(tag, history=True)


@router.post('/api/search/verify-token')
async def search_verify_token(request: Request, body: VerifyTokenBody):
    return await _svc(request).verify_player_token(body.tag, body.token)


@router.get('/api/search/groups')
async def search_list_groups(request: Request):
    return {'groups': _svc(request).list_groups()}


@router.post('/api/search/groups', status_code=201)
async def search_create_group(request: Request, body: GroupNameBody):
    return _svc(request).create_group(body.name)


@router.patch('/api/search/groups/{group}')
async def search_rename_group(request: Request, group: str, body: GroupNameBody):
    return _svc(request).rename_group(group, body.name)


@router.delete('/api/search/groups/{group}')
async def search_delete_group(request: Request, group: str):
    return _svc(request).delete_group(group)


@router.get('/api/search/players/{group}')
async def search_list_players(request: Request, group: str):
    return {'group': group, 'players': _svc(request).list_players(group)}


@router.post('/api/search/players/{group}', status_code=201)
async def search_add_player(request: Request, group: str, body: PlayerCreateBody):
    return await _svc(request).add_player(group, **body.model_dump())


@router.put('/api/search/players/{group}/{tag}')
async def search_edit_player(request: Request, group: str, tag: str, body: PlayerEditBody):
    return await _svc(request).edit_and_refresh_player(group, tag, **body.model_dump())


@router.delete('/api/search/players/{group}/{tag}')
async def search_delete_player(request: Request, group: str, tag: str):
    _svc(request).delete_player(group, tag)
    return {'deleted': tag}


@router.post('/api/search/players/{group}/import')
async def search_import_players(request: Request, group: str, body: BulkImportBody):
    return _svc(request).import_players(group, body.text)


@router.get('/api/search/workbench/devices')
async def search_workbench_devices(request: Request, group: str = Query(default='my_player')):
    return _svc(request).workbench_devices(group, _workbench_store(request).current_scan_devices())


@router.post('/api/search/players/{group}/import-workbench')
async def search_import_workbench_players(request: Request, group: str, body: WorkbenchImportBody):
    return _svc(request).import_workbench_players(group, body.model_dump()['items'])


@router.get('/api/search/clans')
async def search_list_clans(request: Request):
    return {'clans': _svc(request).list_clans()}


@router.post('/api/search/clans', status_code=201)
async def search_add_clan(request: Request, body: ClanCreateBody):
    return await _svc(request).add_clan(body.tag, fetch_now=body.fetch_now)


@router.get('/api/search/clans/{tag}')
async def search_clan_detail(request: Request, tag: str):
    return _svc(request).get_clan_detail(tag)


@router.get('/api/search/clans/{tag}/resolve')
async def search_resolve_clan_detail(request: Request, tag: str, refresh: bool = False):
    return await _svc(request).resolve_clan_detail(tag, refresh=refresh)


@router.delete('/api/search/clans/{tag}')
async def search_delete_clan(request: Request, tag: str):
    _svc(request).delete_clan(tag)
    return {'deleted': tag}


@router.get('/api/search/clans/{tag}/warlog')
async def search_clan_warlog(request: Request, tag: str, regular_only: bool = False):
    svc = _svc(request)
    logs = svc.list_war_logs(tag, regular_only=regular_only)
    cwl_wars = [] if regular_only else svc.list_cwl_wars(tag)
    return {'clan_tag': tag, 'logs': logs, 'cwl_wars': cwl_wars}


@router.post('/api/search/wars/group/{group}')
async def search_group_wars(request: Request, group: str):
    return await _svc(request).query_wars_for_group(group)


@router.post('/api/search/wars/clans')
async def search_clans_wars(request: Request, body: ClanWarsBody):
    return await _svc(request).query_wars_for_clans(body.clan_tags)


@router.post('/api/search/sync', status_code=202)
async def search_start_sync(request: Request, body: SyncBody):
    return _svc(request).start_sync(body.scope)


@router.get('/api/search/sync/logs')
async def search_sync_logs(request: Request, issues_only: bool = False, page: int = Query(1, ge=1)):
    return _svc(request).store.sync_logs(issues_only=issues_only, page=page)


@router.post('/api/search/trends')
async def search_player_trends(request: Request, body: TrendsBody):
    return _svc(request).player_trends(**body.model_dump())


@router.get('/api/search/trends/dates')
async def search_trend_dates(request: Request, group_type: Optional[str] = None):
    return {'dates': _svc(request).snapshot_dates(group_type)}


@router.get('/api/search/asset')
async def search_asset_proxy(request: Request, url: str = Query(..., min_length=10, max_length=512)):
    svc = _svc(request)
    try:
        path = await svc.get_cached_asset(url)
        return FileResponse(path, media_type='image/png')
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f'获取官方图片资源失败：{exc}') from exc
