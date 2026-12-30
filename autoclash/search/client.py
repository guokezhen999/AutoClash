"""Direct Clash of Clans Official API v1 HTTP client (pure stdlib, no coc.py dependency)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from autoclash.search import USER_AGENT
from autoclash.search.auth import ClashAuth, _extract_ip_from_jwt as _extract_ip_from_jwt
from autoclash.search.errors import (
    ClashApiError, ClashAuthError, ClashNotFoundError, ClashPrivateLogError, extract_invalid_ip, parse_api_error,
)
from autoclash.search.normalize import normalize_tag

API_BASE = 'https://api.clashofclans.com/v1'
ASSET_HOST = 'api-assets.clashofclans.com'


class ClashApiClient:
    """Async-friendly direct HTTP client for the Clash of Clans Official API v1."""

    def __init__(
        self,
        credentials_path: Path | None = None,
        assets_dir: Path | None = None,
        *,
        timeout: float = 20.0,
    ):
        self.auth = ClashAuth(credentials_path, timeout=timeout)
        self.assets_dir = Path(assets_dir) if assets_dir else None
        self.timeout = timeout
        self._profile_requests: dict[str, asyncio.Task[dict[str, Any]]] = {}

    @property
    def credentials_path(self) -> Path | None:
        return self.auth.credentials_path

    def auth_state(self) -> dict[str, Any]:
        return self.auth.auth_state()

    def save_credentials(
        self, *, mode: str, email: str = '', password: str = '', token: str = '',
    ) -> dict[str, Any]:
        return self.auth.save_credentials(mode=mode, email=email, password=password, token=token)

    def clear_credentials(self) -> dict[str, Any]:
        return self.auth.clear_credentials()

    def _api_request_sync(
        self,
        method: str,
        path: str,
        token: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/json',
            'User-Agent': USER_AGENT,
        }
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(f'{API_BASE}{path}', data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode('utf-8')
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            err_body = exc.read()
            msg, reason = parse_api_error(exc.code, err_body)
            if exc.code == 404 or reason == 'notFound':
                raise ClashNotFoundError(msg, status_code=exc.code, reason=reason) from exc
            if exc.code == 403 and reason == 'accessDenied':
                raise ClashPrivateLogError(msg, status_code=exc.code, reason=reason) from exc
            if exc.code in (401, 403):
                ip = extract_invalid_ip(err_body) if reason == 'accessDenied.invalidIp' else ''
                raise ClashAuthError(msg, status_code=exc.code, reason=reason, ip=ip) from exc
            raise ClashApiError(msg, status_code=exc.code, reason=reason) from exc
        except urllib.error.URLError as exc:
            raise ClashApiError(f'无法连接官方 API：{exc.reason}') from exc

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        token = await self.auth.ensure_token()
        for attempt in range(3):
            try:
                return await asyncio.to_thread(self._api_request_sync, method, path, token, body)
            except ClashAuthError as exc:
                if attempt == 0 and self.auth.can_refresh:
                    token = await self.auth.ensure_token(rejected_token=token, required_ip=exc.ip)
                    continue
                raise
            except ClashApiError as exc:
                if exc.status_code == 429 and attempt < 2:
                    await asyncio.sleep(0.6 * (attempt + 1))
                    continue
                raise
        raise ClashApiError('官方 API 请求重试失败。')

    async def _get_profile(self, path: str) -> dict[str, Any]:
        # A lookup and a background sync can miss the same local profile concurrently.
        pending = self._profile_requests.get(path)
        if pending is not None:
            return await asyncio.shield(pending)
        task = asyncio.create_task(self._request('GET', path))
        self._profile_requests[path] = task
        try:
            return await task
        finally:
            self._profile_requests.pop(path, None)

    async def get_player(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        return await self._get_profile(f'/players/{urllib.parse.quote(clean)}')

    @staticmethod
    async def _fetch_many(
        tags: list[str],
        fetch: Callable[[str], Awaitable[dict[str, Any]]],
        concurrency: int,
        *,
        check_tag: bool = False,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        # A bounded number of workers share the iterator on one event loop.
        pending = iter(enumerate(tags))
        results: list[dict[str, Any] | None] = [None] * len(tags)
        errors: list[dict[str, str]] = []

        async def worker() -> None:
            for idx, tag in pending:
                try:
                    row = await fetch(tag)
                    if not isinstance(row, dict):
                        raise ClashApiError('官方 API 返回了无效的数据。')
                    if check_tag and normalize_tag(row.get('tag', '')) != normalize_tag(tag):
                        raise ClashApiError('官方 API 返回的标签与请求不一致。')
                    results[idx] = row
                except Exception as exc:
                    errors.append({'tag': tag, 'error': str(exc)})

        workers = min(len(tags), max(1, concurrency))
        await asyncio.gather(*(worker() for _ in range(workers)))
        return [item for item in results if item is not None], errors

    async def get_players(
        self,
        tags: list[str],
        *,
        concurrency: int = 8,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        return await self._fetch_many(tags, self.get_player, concurrency, check_tag=True)

    async def get_clan(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        return await self._get_profile(f'/clans/{urllib.parse.quote(clean)}')

    async def search_clans(self, name: str, *, after: str | None = None) -> dict[str, Any]:
        params = {'name': name, 'limit': '100'}
        if after:
            params['after'] = after
        return await self._request('GET', '/clans?' + urllib.parse.urlencode(params))

    async def get_clans(
        self,
        tags: list[str],
        *,
        concurrency: int = 6,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        return await self._fetch_many(tags, self.get_clan, concurrency, check_tag=True)

    async def get_league_group(self, clan_tag: str) -> dict[str, Any]:
        clean = normalize_tag(clan_tag)
        return await self._request('GET', f'/clans/{urllib.parse.quote(clean)}/currentwar/leaguegroup')

    async def get_league_war(self, war_tag: str) -> dict[str, Any]:
        clean = normalize_tag(war_tag)
        return await self._request('GET', f'/clanwarleagues/wars/{urllib.parse.quote(clean)}')

    async def get_cwl_wars(
        self,
        clan_tag: str,
        *,
        skip_war_tags: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch all generated CWL round wars involving clan_tag from the current league group."""
        clean = normalize_tag(clan_tag)
        try:
            group = await self.get_league_group(clean)
        except (ClashNotFoundError, ClashPrivateLogError):
            return []
        season = str(group.get('season') or '').strip()
        rounds = group.get('rounds') or []
        skipped = {normalize_tag(t) for t in (skip_war_tags or ()) if t}
        matched: list[dict[str, Any]] = []
        for round_idx, round_data in enumerate(rounds):
            war_tags = [t for t in (round_data.get('warTags') or []) if t and t != '#0']
            if not war_tags:
                continue
            normalized_tags = [normalize_tag(t) for t in war_tags]
            if skipped and any(t in skipped for t in normalized_tags):
                continue
            wars = await asyncio.gather(
                *(self.get_league_war(wt) for wt in normalized_tags),
                return_exceptions=True,
            )
            found = False
            for wt, war in zip(normalized_tags, wars):
                if isinstance(war, ClashAuthError):
                    raise war
                if not isinstance(war, dict):
                    continue
                c_tag = (war.get('clan') or {}).get('tag')
                o_tag = (war.get('opponent') or {}).get('tag')
                c_norm = normalize_tag(c_tag) if c_tag else ''
                o_norm = normalize_tag(o_tag) if o_tag else ''
                if c_norm == clean or o_norm == clean:
                    if o_norm == clean:
                        war = {**war, 'clan': war['opponent'], 'opponent': war['clan']}
                    else:
                        war = dict(war)
                    war['_war_tag'] = wt
                    war['_cwl_season'] = season
                    war['_cwl_round'] = round_idx + 1
                    matched.append(war)
                    found = True
                    break
            if not found:
                for error in wars:
                    if isinstance(error, ClashAuthError):
                        raise error
        return matched

    async def _find_cwl_war(self, clan_tag: str) -> tuple[dict[str, Any] | None, int | None]:
        try:
            group = await self.get_league_group(clan_tag)
        except (ClashNotFoundError, ClashPrivateLogError):
            return None, None
        rounds = group.get('rounds') or []
        candidates: list[tuple[int, dict[str, Any]]] = []
        # Check from latest round backwards to find inWar or preparation first
        for round_idx in range(len(rounds) - 1, -1, -1):
            war_tags = [t for t in (rounds[round_idx].get('warTags') or []) if t and t != '#0']
            if not war_tags:
                continue
            wars = await asyncio.gather(
                *(self.get_league_war(wt) for wt in war_tags),
                return_exceptions=True,
            )
            # A failed match could be the requested clan's war. Do not
            # silently fall back to a previous round if we cannot tell.
            for war in wars:
                if not isinstance(war, dict):
                    continue
                c_tag = (war.get('clan') or {}).get('tag')
                o_tag = (war.get('opponent') or {}).get('tag')
                if c_tag == clan_tag or o_tag == clan_tag:
                    if o_tag == clan_tag:
                        war = {**war, 'clan': war['opponent'], 'opponent': war['clan']}
                    state = war.get('state')
                    if state == 'inWar':
                        return war, round_idx + 1
                    candidates.append((round_idx + 1, war))
                    break
            else:
                for error in wars:
                    if isinstance(error, BaseException):
                        raise error
        if candidates:
            # Prefer preparation over warEnded
            for r_idx, w in candidates:
                if w.get('state') == 'preparation':
                    return w, r_idx
            return candidates[0][1], candidates[0][0]
        return None, None

    async def get_current_war(self, clan_tag: str, *, include_cwl: bool = True) -> dict[str, Any]:
        clean = normalize_tag(clan_tag)
        try:
            war = await self._request('GET', f'/clans/{urllib.parse.quote(clean)}/currentwar')
        except ClashPrivateLogError:
            return {'state': 'private', 'clan': {'tag': clean}, 'opponent': {}, '_is_cwl': False}
        if war.get('state') == 'notInWar' and include_cwl:
            cwl_war, round_num = await self._find_cwl_war(clean)
            if cwl_war is not None:
                cwl_war['_is_cwl'] = True
                cwl_war['_cwl_round'] = round_num
                return cwl_war
        war['_is_cwl'] = False
        return war

    async def get_current_wars(
        self,
        clan_tags: list[str],
        *,
        concurrency: int = 6,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        return await self._fetch_many(clan_tags, self.get_current_war, concurrency)

    async def get_war_log(self, clan_tag: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        clean = normalize_tag(clan_tag)
        query = f'?limit={int(limit)}' if limit and limit > 0 else ''
        data = await self._request('GET', f'/clans/{urllib.parse.quote(clean)}/warlog{query}')
        return list(data.get('items') or [])

    async def verify_player_token(self, tag: str, player_token: str) -> bool:
        clean = normalize_tag(tag)
        data = await self._request(
            'POST',
            f'/players/{urllib.parse.quote(clean)}/verifytoken',
            {'token': player_token.strip()},
        )
        return data.get('status') == 'ok'

    def _download_asset_sync(self, url: str) -> Path:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != 'https' or parsed.hostname != ASSET_HOST:
            raise ValueError('仅允许代理官方 api-assets.clashofclans.com 图片资源。')
        if not self.assets_dir:
            raise RuntimeError('未配置资源缓存目录。')
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(url.encode('utf-8')).hexdigest()
        ext = '.png' if parsed.path.lower().endswith('.png') else '.img'
        target = self.assets_dir / f'{digest}{ext}'
        if target.is_file() and target.stat().st_size > 0:
            return target
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            content = resp.read()
        tmp = target.with_suffix('.tmp')
        tmp.write_bytes(content)
        os.replace(tmp, target)
        return target

    async def get_cached_asset(self, url: str) -> Path:
        return await asyncio.to_thread(self._download_asset_sync, url)
