"""Credential persistence, developer portal sessions and API token selection."""

from __future__ import annotations

import asyncio
import base64
import http.cookiejar
import ipaddress
import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from autoclash.search import USER_AGENT
from autoclash.search.errors import ClashApiError, ClashAuthError, parse_api_error

DEV_PORTAL_BASE = 'https://developer.clashofclans.com/api'
KEY_NAME_PREFIX = 'AutoClash'


def _mask_secret(value: str) -> str:
    if not value:
        return ''
    if '@' in value:
        local, domain = value.split('@', 1)
        head = local[:2] if len(local) > 2 else local[:1]
        return f'{head}***@{domain}'
    return ('••••' + value[-4:]) if len(value) >= 8 else '••••'


def _is_ipv4(value: str) -> bool:
    if not value:
        return False
    try:
        return isinstance(ipaddress.ip_address(value), ipaddress.IPv4Address)
    except ValueError:
        return False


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


class ClashAuth:
    """Manage local credentials and serialize developer portal logins."""

    def __init__(self, credentials_path: Path | None = None, *, timeout: float = 20.0):
        self.credentials_path = Path(credentials_path) if credentials_path else None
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
            msg, reason = parse_api_error(exc.code, body)
            if exc.code in (401, 403):
                raise ClashAuthError(f'开发者账号认证失败：{msg}', status_code=exc.code, reason=reason) from exc
            raise ClashApiError(f'开发者后台请求失败：{msg}', status_code=exc.code, reason=reason) from exc
        except urllib.error.URLError as exc:
            raise ClashApiError(f'无法连接 CoC 开发者后台：{exc.reason}') from exc

    def _login_developer_sync(self, email: str, password: str, *, required_ip: str = '') -> tuple[str, str]:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

        login_resp = self._portal_post(opener, '/login', {'email': email, 'password': password})
        temp_token = login_resp.get('temporaryAPIToken')
        if not temp_token:
            raise ClashAuthError('开发者账号登录失败：未返回临时令牌，请检查邮箱和密码。')

        portal_ip = _extract_ip_from_jwt(temp_token)
        # When developer.clashofclans.com and api.clashofclans.com egress via
        # different IPs (e.g. split proxy routing), bind the key to the IP that
        # api.clashofclans.com actually observed.
        current_ip = required_ip if _is_ipv4(required_ip) else (portal_ip or '')
        if not current_ip:
            raise ClashAuthError('无法从登录令牌中解析当前公网 IP。')

        list_resp = self._portal_post(opener, '/apikey/list', {})
        keys = list_resp.get('keys') or []

        # Reuse an existing key matching the target IP, preferring AutoClash.
        for preferred in (True, False):
            for key_obj in keys:
                cidrs = key_obj.get('cidrRanges') or []
                is_mine = str(key_obj.get('name') or '').startswith(KEY_NAME_PREFIX)
                if preferred and not is_mine:
                    continue
                if current_ip in cidrs and key_obj.get('key'):
                    return str(key_obj['key']), current_ip

        # Names are not proof of ownership, even for keys called AutoClash.
        if len(keys) >= 10:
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

    @property
    def can_refresh(self) -> bool:
        creds, _ = self._effective_credentials()
        return creds.get('mode') == 'developer'

    async def ensure_token(self, *, rejected_token: str | None = None, required_ip: str = '') -> str:
        async with self._auth_lock:
            creds, _ = self._effective_credentials()
            mode = creds.get('mode')
            if mode == 'token':
                self._active_token = creds['token']
                return self._active_token
            if mode != 'developer':
                raise ClashAuthError('尚未配置 CoC 官方 API 凭证，请先在「更新设置」中绑定开发者账号或 API Token。')
            # A concurrent request may already have replaced the rejected key.
            if self._active_token and self._active_token != rejected_token and (
                not required_ip or self._active_ip == required_ip
            ):
                return self._active_token
            if required_ip:
                token, ip = await asyncio.to_thread(
                    self._login_developer_sync, creds['email'], creds['password'], required_ip=required_ip,
                )
            else:
                token, ip = await asyncio.to_thread(
                    self._login_developer_sync, creds['email'], creds['password'],
                )
            # Saving or clearing credentials can happen while login runs in a thread.
            current, _ = self._effective_credentials()
            if current != creds:
                raise ClashAuthError('登录期间凭证已变更，请重新查询。')
            self._active_token = token
            self._active_ip = ip
            return token
