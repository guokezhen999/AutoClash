"""Direct Clash of Clans Official API v1 HTTP client (pure stdlib, no coc.py dependency)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.cookiejar
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from autoclash.search.catalog import normalize_tag

API_BASE = 'https://api.clashofclans.com/v1'
DEV_PORTAL_BASE = 'https://developer.clashofclans.com/api'
ASSET_HOST = 'api-assets.clashofclans.com'
KEY_NAME_PREFIX = 'AutoClash'
USER_AGENT = 'AutoClash/1.0'


class ClashApiError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 0, reason: str = ''):
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason


class ClashAuthError(ClashApiError):
    pass


class ClashNotFoundError(ClashApiError):
    pass


class ClashPrivateLogError(ClashApiError):
    pass


def _mask_secret(value: str) -> str:
    if not value:
        return ''
    if '@' in value:
        local, domain = value.split('@', 1)
        head = local[:2] if len(local) > 2 else local[:1]
        return f'{head}***@{domain}'
    return ('••••' + value[-4:]) if len(value) >= 8 else '••••'


def _extract_ip_from_jwt(token: str) -> str | None:
    try:
        parts = token.split('.')
        if len(parts) < 2:
            return None
        payload_b64 = parts[1] + '=' * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode('utf-8'))
        for item in payload.get('limits') or []:
            if item.get('type') == 'client' and item.get('cidrs'):
                return str(item['cidrs'][0]).split('/')[0]
    except Exception:
        return None
    return None


def _parse_api_error(status: int, body: bytes) -> tuple[str, str]:
    reason = ''
    message = ''
    try:
        parsed = json.loads(body.decode('utf-8', errors='replace'))
        reason = str(parsed.get('reason') or '')
        message = str(parsed.get('message') or '')
    except Exception:
        message = body.decode('utf-8', errors='replace')[:200].strip()

    if status == 404 or reason == 'notFound':
        return '未找到对应玩家或部落，请检查标签是否正确。', reason or 'notFound'
    if status == 403 and reason == 'accessDenied.invalidIp':
        return 'API 令牌与当前出口 IP 不匹配。', reason
    if status == 403 and reason == 'accessDenied':
        return message or '无权限访问（可能是私有对战日志或凭证失效）。', reason
    if status == 429:
        return '官方 API 请求过于频繁，请稍后重试。', reason or 'throttled'
    if status == 503:
        return '《部落冲突》官方 API 正在维护，请稍后再试。', reason or 'inMaintenance'
    return message or f'官方 API 请求失败 (HTTP {status})', reason


class ClashApiClient:
    """Async-friendly direct HTTP client for the Clash of Clans Official API v1."""

    def __init__(
        self,
        credentials_path: Path | None = None,
        assets_dir: Path | None = None,
        *,
        timeout: float = 20.0,
    ):
        self.credentials_path = Path(credentials_path) if credentials_path else None
        self.assets_dir = Path(assets_dir) if assets_dir else None
        self.timeout = timeout
        self._saved = self._load_saved_credentials()
        self._active_token: str = ''
        self._active_ip: str = ''
        self._auth_lock = asyncio.Lock()

    def _load_saved_credentials(self) -> dict[str, str]:
        if not self.credentials_path or not self.credentials_path.is_file():
            return {}
        try:
            data = json.loads(self.credentials_path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return {k: str(v).strip() for k, v in data.items() if isinstance(v, str) and v.strip()}
        except (OSError, ValueError):
            logging.warning('已忽略无效的 CoC API 凭证文件：%s', self.credentials_path)
        return {}

    def _effective_credentials(self) -> tuple[dict[str, str], str]:
        if self._saved:
            return dict(self._saved), 'saved'
        env_token = os.environ.get('COC_API_TOKEN', '').strip()
        if env_token:
            return {'mode': 'token', 'token': env_token}, 'env'
        env_email = os.environ.get('COC_API_EMAIL', '').strip()
        env_password = os.environ.get('COC_API_PASSWORD', '').strip()
        if env_email and env_password:
            return {'mode': 'developer', 'email': env_email, 'password': env_password}, 'env'
        return {}, 'none'

    def auth_state(self) -> dict[str, Any]:
        creds, source = self._effective_credentials()
        mode = creds.get('mode', 'none')
        hint = ''
        if mode == 'developer':
            hint = _mask_secret(creds.get('email', ''))
        elif mode == 'token':
            hint = _mask_secret(creds.get('token', ''))
        return {
            'configured': mode in ('developer', 'token'),
            'mode': mode,
            'source': source,
            'bound': bool(self._saved),
            'hint': hint,
            'has_active_token': bool(self._active_token),
            'active_ip': self._active_ip or None,
        }

    def save_credentials(
        self,
        *,
        mode: str,
        email: str = '',
        password: str = '',
        token: str = '',
    ) -> dict[str, Any]:
        mode = (mode or '').strip().lower()
        if mode == 'developer':
            email = (email or '').strip()
            password = (password or '').strip()
            if not email or '@' not in email or not password:
                raise ValueError('请输入有效的开发者账号邮箱和密码。')
            payload = {'mode': 'developer', 'email': email, 'password': password}
        elif mode == 'token':
            token = (token or '').strip()
            if token.lower().startswith('bearer '):
                token = token[7:].strip()
            if not token or any(ch.isspace() for ch in token):
                raise ValueError('请输入有效的官方 API Token（不能包含空格或换行）。')
            payload = {'mode': 'token', 'token': token}
        else:
            raise ValueError('认证方式仅支持 developer 或 token。')

        if self.credentials_path:
            self.credentials_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.credentials_path.with_name(f'.{self.credentials_path.name}.{os.getpid()}.tmp')
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    os.fchmod(handle.fileno(), 0o600)
                    json.dump(payload, handle, ensure_ascii=False)
                os.replace(tmp, self.credentials_path)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise

        self._saved = payload
        self._active_token = payload['token'] if mode == 'token' else ''
        self._active_ip = ''
        return self.auth_state()

    def clear_credentials(self) -> dict[str, Any]:
        if self.credentials_path:
            self.credentials_path.unlink(missing_ok=True)
        self._saved = {}
        self._active_token = ''
        self._active_ip = ''
        return self.auth_state()

    def _portal_post(
        self,
        opener: urllib.request.OpenerDirector,
        path: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        req = urllib.request.Request(
            f'{DEV_PORTAL_BASE}{path}',
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'User-Agent': USER_AGENT},
            method='POST',
        )
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            body = exc.read()
            msg, reason = _parse_api_error(exc.code, body)
            if exc.code in (401, 403):
                raise ClashAuthError(f'开发者账号认证失败：{msg}', status_code=exc.code, reason=reason) from exc
            raise ClashApiError(f'开发者后台请求失败：{msg}', status_code=exc.code, reason=reason) from exc
        except urllib.error.URLError as exc:
            raise ClashApiError(f'无法连接 CoC 开发者后台：{exc.reason}') from exc

    def _login_developer_sync(self, email: str, password: str) -> tuple[str, str]:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

        login_resp = self._portal_post(opener, '/login', {'email': email, 'password': password})
        temp_token = login_resp.get('temporaryAPIToken')
        if not temp_token:
            raise ClashAuthError('开发者账号登录失败：未返回临时令牌，请检查邮箱和密码。')

        current_ip = _extract_ip_from_jwt(temp_token)
        if not current_ip:
            raise ClashAuthError('无法从登录令牌中解析当前公网 IP。')

        list_resp = self._portal_post(opener, '/apikey/list', {})
        keys = list_resp.get('keys') or []

        # 1. Reuse existing key matching current IP (prefer AutoClash key)
        for preferred in (True, False):
            for key_obj in keys:
                cidrs = key_obj.get('cidrRanges') or []
                is_mine = str(key_obj.get('name') or '').startswith(KEY_NAME_PREFIX)
                if preferred and not is_mine:
                    continue
                if current_ip in cidrs and key_obj.get('key'):
                    return str(key_obj['key']), current_ip

        # 2. If at 10-key limit, revoke an old auto-created key first
        if len(keys) >= 10:
            revoked = False
            for key_obj in keys:
                name = str(key_obj.get('name') or '')
                if name.startswith(KEY_NAME_PREFIX) or name.startswith('Created with coc.py'):
                    self._portal_post(opener, '/apikey/revoke', {'id': key_obj['id']})
                    revoked = True
                    break
            if not revoked:
                raise ClashAuthError('开发者后台 API Key 数量已达上限（10 个），请手动删除旧 Key 后重试。')

        created = self._portal_post(
            opener,
            '/apikey/create',
            {
                'name': KEY_NAME_PREFIX,
                'description': 'Auto-managed key for AutoClash',
                'cidrRanges': [current_ip],
                'scopes': None,
            },
        )
        key_val = (created.get('key') or {}).get('key')
        if not key_val:
            raise ClashAuthError('创建 API Key 失败，请检查开发者账号状态。')
        return str(key_val), current_ip

    async def _ensure_token(self, *, force_refresh: bool = False) -> str:
        async with self._auth_lock:
            creds, _ = self._effective_credentials()
            mode = creds.get('mode')
            if mode == 'token':
                self._active_token = creds['token']
                return self._active_token
            if mode != 'developer':
                raise ClashAuthError('尚未配置 CoC 官方 API 凭证，请先在「API 配置」中绑定开发者账号或 API Token。')
            if self._active_token and not force_refresh:
                return self._active_token
            token, ip = await asyncio.to_thread(self._login_developer_sync, creds['email'], creds['password'])
            self._active_token = token
            self._active_ip = ip
            return token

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
            msg, reason = _parse_api_error(exc.code, err_body)
            if exc.code == 404 or reason == 'notFound':
                raise ClashNotFoundError(msg, status_code=exc.code, reason=reason) from exc
            if exc.code == 403 and reason == 'accessDenied':
                raise ClashPrivateLogError(msg, status_code=exc.code, reason=reason) from exc
            if exc.code in (401, 403):
                raise ClashAuthError(msg, status_code=exc.code, reason=reason) from exc
            raise ClashApiError(msg, status_code=exc.code, reason=reason) from exc
        except urllib.error.URLError as exc:
            raise ClashApiError(f'无法连接官方 API：{exc.reason}') from exc

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        token = await self._ensure_token(force_refresh=False)
        for attempt in range(3):
            try:
                return await asyncio.to_thread(self._api_request_sync, method, path, token, body)
            except ClashAuthError as exc:
                creds, _ = self._effective_credentials()
                if creds.get('mode') == 'developer' and attempt == 0:
                    token = await self._ensure_token(force_refresh=True)
                    continue
                raise
            except ClashApiError as exc:
                if exc.status_code == 429 and attempt < 2:
                    await asyncio.sleep(0.6 * (attempt + 1))
                    continue
                raise
        raise ClashApiError('官方 API 请求重试失败。')

    async def get_player(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        return await self._request('GET', f'/players/{urllib.parse.quote(clean)}')

    async def get_players(
        self,
        tags: list[str],
        *,
        concurrency: int = 8,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        sem = asyncio.Semaphore(max(1, concurrency))
        results: list[dict[str, Any] | None] = [None] * len(tags)
        errors: list[dict[str, str]] = []

        async def _fetch(idx: int, raw_tag: str) -> None:
            async with sem:
                try:
                    results[idx] = await self.get_player(raw_tag)
                except Exception as exc:
                    errors.append({'tag': raw_tag, 'error': str(exc)})

        await asyncio.gather(*(_fetch(i, t) for i, t in enumerate(tags)))
        return [item for item in results if item is not None], errors

    async def get_clan(self, tag: str) -> dict[str, Any]:
        clean = normalize_tag(tag)
        return await self._request('GET', f'/clans/{urllib.parse.quote(clean)}')

    async def get_clans(
        self,
        tags: list[str],
        *,
        concurrency: int = 6,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        sem = asyncio.Semaphore(max(1, concurrency))
        results: list[dict[str, Any] | None] = [None] * len(tags)
        errors: list[dict[str, str]] = []

        async def _fetch(idx: int, raw_tag: str) -> None:
            async with sem:
                try:
                    results[idx] = await self.get_clan(raw_tag)
                except Exception as exc:
                    errors.append({'tag': raw_tag, 'error': str(exc)})

        await asyncio.gather(*(_fetch(i, t) for i, t in enumerate(tags)))
        return [item for item in results if item is not None], errors

    async def get_league_group(self, clan_tag: str) -> dict[str, Any]:
        clean = normalize_tag(clan_tag)
        return await self._request('GET', f'/clans/{urllib.parse.quote(clean)}/currentwar/leaguegroup')

    async def get_league_war(self, war_tag: str) -> dict[str, Any]:
        clean = normalize_tag(war_tag)
        return await self._request('GET', f'/clanwarleagues/wars/{urllib.parse.quote(clean)}')

    async def _find_cwl_war(self, clan_tag: str) -> tuple[dict[str, Any] | None, int | None]:
        try:
            group = await self.get_league_group(clan_tag)
        except (ClashNotFoundError, ClashPrivateLogError, ClashApiError):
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
        sem = asyncio.Semaphore(max(1, concurrency))
        results: list[dict[str, Any] | None] = [None] * len(clan_tags)
        errors: list[dict[str, str]] = []

        async def _fetch(idx: int, raw_tag: str) -> None:
            async with sem:
                try:
                    results[idx] = await self.get_current_war(raw_tag)
                except Exception as exc:
                    errors.append({'tag': raw_tag, 'error': str(exc)})

        await asyncio.gather(*(_fetch(i, t) for i, t in enumerate(clan_tags)))
        return [item for item in results if item is not None], errors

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
