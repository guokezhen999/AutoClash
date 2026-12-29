"""Errors shared by the developer portal and the game API."""

import json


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


def parse_api_error(status: int, body: bytes) -> tuple[str, str]:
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
