"""Persistent daily schedule for timed and first-open search refreshes."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta

from autoclash.search.store import SearchStore


class DailySchedule:
    def __init__(self, store: SearchStore, clock: Callable[[], datetime]):
        self.store = store
        self.clock = clock

    @property
    def enabled(self) -> bool:
        return self.store.get_meta('auto_daily_sync', '1') == '1'

    def due(self) -> datetime | None:
        raw = self.store.get_meta('scheduled_sync_due')
        if not raw:
            return None
        due = datetime.fromisoformat(raw)
        # Only today's snapshot can be collected after downtime.
        return max(due, datetime.combine(self.clock().date(), due.time()))

    def configure(
        self, enabled: bool, daily_sync_time: str | None, min_update_minutes: int | None = None,
    ) -> None:
        # Omitted time preserves the saved mode. An empty time selects first-open.
        values = {'auto_daily_sync': '1' if enabled else '0'}
        if min_update_minutes is not None:
            if min_update_minutes < 0:
                raise ValueError('最小更新间隔不能小于 0 分钟。')
            values['min_update_minutes'] = str(min_update_minutes)
        due = self.due()
        saved_time = due.strftime('%H:%M') if due else ''
        if daily_sync_time is None:
            daily_sync_time = saved_time
        if daily_sync_time == '':
            values['scheduled_sync_due'] = ''
        else:
            if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', daily_sync_time):
                raise ValueError('请选择有效的每日更新时间（HH:MM）。')
            now = self.clock()
            resuming = enabled and self.store.get_meta('auto_daily_sync') == '0'
            if due is None or daily_sync_time != saved_time or (resuming and due < now):
                hour, minute = map(int, daily_sync_time.split(':'))
                due = now.replace(hour=hour, minute=minute)
                if due < now:
                    due += timedelta(days=1)
                values['scheduled_sync_due'] = due.isoformat(timespec='minutes')
        self.store.set_meta_values(values)

    def maybe_start(self, scheduled: bool, start: Callable[[], bool]) -> bool:
        if not self.enabled:
            return False
        due = self.due()
        if scheduled != bool(due):
            return False
        if due:
            if self.clock() < due:
                return False
        elif self.store.get_meta('last_daily_sync_date') == self.clock().date().isoformat():
            return False
        if not start():
            return False
        if due:
            # Reserve timed attempts even on failure to avoid retrying every minute.
            self.store.set_meta('scheduled_sync_due', (due + timedelta(days=1)).isoformat(timespec='minutes'))
        return True

    async def run(self, start: Callable[[], bool]) -> None:
        while True:
            try:
                self.maybe_start(True, start)
            except Exception:
                logging.exception('检查每日定时更新失败')
            await asyncio.sleep(60 - datetime.now().second)
