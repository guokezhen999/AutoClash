import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import dataclass
from typing import Optional


@dataclass
class ActiveJob:
    run_id: str
    process: Optional[asyncio.subprocess.Process] = None
    reader: Optional[asyncio.Task] = None
    cancelled: bool = False

    def kill(self):
        if self.process and self.process.returncode is None:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


class Manager:
    def __init__(self, store):
        self.store = store
        self.active = {}

    def start(self, serial, start):
        if serial in self.active:
            raise RuntimeError('设备忙，请等待当前任务结束')
        job = self.store.create(serial, start)
        active = ActiveJob(job['run_id'])
        self.active[serial] = active
        active.reader = asyncio.create_task(self._run(active, job))
        return {'run_id': active.run_id}

    async def _run(self, active, job):
        serial = job['serial']
        result = None
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable, '-m', 'autoclash.runner.worker', stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, start_new_session=True, limit=1024 * 1024)
            active.process = process
            if active.cancelled:
                return
            process.stdin.write(json.dumps(job).encode() + b'\n')
            await process.stdin.drain()
            async for line in process.stdout:
                if active.cancelled or self.active.get(serial) is not active:
                    break
                event = json.loads(line)
                if 'status' in event:
                    result = event
                else:
                    self.store.record(active.run_id, **event)
            if await process.wait() != 0:
                result = None
        except Exception:
            logging.exception('设备进程异常：%s', serial)
            result = None
        finally:
            active.kill()
            if active.process:
                await active.process.wait()
                active.process.stdin.close()
            if self.active.get(serial) is active:
                if active.cancelled:
                    result = dict(status='interrupted', message='已立即停止，已发出的设备操作无法撤销')
                self.store.finish(active.run_id, **(result or dict(status='failed', message='设备进程异常退出')))
                del self.active[serial]

    async def stop(self, run_id):
        run = self.store.info(run_id)
        active = self.active.get(run['serial'])
        if active and active.run_id == run_id:
            active.cancelled = True
            active.kill()
            await asyncio.shield(active.reader)
        return self.store.info(run_id)

    async def close(self):
        await asyncio.gather(*(self.stop(job.run_id) for job in self.active.values()))
