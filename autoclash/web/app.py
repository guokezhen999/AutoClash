import asyncio
import fcntl
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from autoclash.device.discovery import (
    connect_device,
    detect_device_resolution,
    disconnect_device,
    list_devices,
)
from autoclash.runner.manager import Manager
from autoclash.web.schemas import Connect, Migrate, Patch, Resolution, Start
from autoclash.web.store import Conflict, Store


DATA_DIR = Path.home() / 'Library/Application Support/AutoClash'
STATIC = Path(__file__).with_name('static')


@asynccontextmanager
async def lifespan(app):
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (DATA_DIR / 'launcher.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('网页启动台已在运行') from error
        app.state.store = Store(DATA_DIR / 'launcher.sqlite3')
        app.state.manager = Manager(app.state.store)
        app.state.discovery = asyncio.Lock()
        try:
            yield
        finally:
            await app.state.manager.close()
            app.state.store.db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware('http')
async def local_only(request: Request, call_next):
    host = request.headers.get('host')
    if host not in ('127.0.0.1:8000', 'localhost:8000'):
        return JSONResponse({'detail': '只允许本机访问'}, 403)
    if request.method not in ('GET', 'HEAD') and request.headers.get('origin') != f'http://{host}':
        return JSONResponse({'detail': '拒绝非同源操作'}, 403)
    response = await call_next(request)
    response.headers['Content-Security-Policy'] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    return JSONResponse({'detail': '设置无效，请检查任务开关、场数、换人次数和资源门槛'}, 422)


@app.exception_handler(Conflict)
async def conflict(request, error):
    return JSONResponse({'detail': str(error)}, 409)


@app.exception_handler(KeyError)
async def not_found(request, error):
    return JSONResponse({'detail': error.args[0]}, 404)


def _enrich(detected):
    devices = app.state.store.devices(detected)
    for device in devices:
        active = app.state.manager.active.get(device['serial'])
        device['busy'] = bool(active)
        if active:
            device['run_id'] = active.run_id
    return devices


async def _devices():
    async with app.state.discovery:
        try:
            detected = await asyncio.to_thread(list_devices)
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error
        return _enrich(detected)


def _idle(serial):
    if serial in app.state.manager.active:
        raise Conflict('设备正在运行，不能重复启动或修改配置')


async def _launch(serial, start=None):
    _idle(serial)
    devices = await _devices()
    _idle(serial)
    device = next((item for item in devices if item['serial'] == serial), None)
    if not device:
        raise HTTPException(404, '设备不存在')
    if device['state'] != 'device':
        raise Conflict('设备不在线，请检查连接和 USB 调试授权')
    try:
        return app.state.manager.start(serial, start)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get('/api/devices')
async def devices():
    return await _devices()


@app.post('/api/devices/connect')
async def connect(body: Connect):
    async with app.state.discovery:
        try:
            result = await asyncio.to_thread(connect_device, body.address)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(502, str(error)) from error
        devices = _enrich(result['devices'])
        serial = result['serial']
        target = next((item for item in devices if item['serial'] == serial), None)
        if target and target['state'] == 'device' and not target.get('resolution_width'):
            try:
                width, height = await asyncio.to_thread(detect_device_resolution, serial)
                app.state.store.set_resolution(serial, width, height)
                target['resolution_width'] = width
                target['resolution_height'] = height
            except (ValueError, RuntimeError):
                pass
        return {'serial': serial, 'message': result['message'], 'devices': devices}


@app.post('/api/devices/migrate')
async def migrate(body: Migrate):
    async with app.state.discovery:
        _idle(body.source_serial)
        _idle(body.target_serial)
        try:
            result = app.state.store.migrate(body.source_serial, body.target_serial)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        try:
            detected = await asyncio.to_thread(list_devices)
        except RuntimeError:
            return dict(result, devices=None)
        return dict(result, devices=_enrich(detected))


@app.delete('/api/devices/{serial}')
async def remove_device(serial: str):
    async with app.state.discovery:
        _idle(serial)
        if not app.state.store.has_device(serial):
            raise HTTPException(404, '设备不存在')
        await asyncio.to_thread(disconnect_device, serial)
        app.state.store.delete_device(serial)
        try:
            detected = await asyncio.to_thread(list_devices)
        except RuntimeError:
            return {'serial': serial, 'devices': None}
        return {'serial': serial, 'devices': _enrich(detected)}


@app.patch('/api/devices/{serial}/resolution')
async def set_resolution(serial: str, body: Resolution):
    _idle(serial)
    try:
        return app.state.store.set_resolution(serial, body.width, body.height)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post('/api/devices/{serial}/resolution/detect')
async def detect_resolution(serial: str):
    _idle(serial)
    devices = await _devices()
    _idle(serial)
    device = next((item for item in devices if item['serial'] == serial), None)
    if not device:
        raise HTTPException(404, '设备不存在')
    if device['state'] != 'device':
        raise Conflict('设备不在线，请检查连接和 USB 调试授权')
    try:
        width, height = await asyncio.to_thread(detect_device_resolution, serial)
        return app.state.store.set_resolution(serial, width, height)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(502, str(error)) from error


@app.post('/api/devices/{serial}/scan', status_code=202)
async def scan(serial: str):
    return await _launch(serial)


@app.get('/api/devices/{serial}/accounts')
async def accounts(serial: str):
    return app.state.store.accounts(serial)


@app.patch('/api/devices/{serial}/accounts')
async def patch(serial: str, body: Patch):
    _idle(serial)
    return app.state.store.patch(serial, body)


@app.post('/api/devices/{serial}/runs', status_code=202)
async def start(serial: str, body: Start):
    return await _launch(serial, body)


@app.get('/api/runs/{run_id}')
async def progress(run_id: str):
    return app.state.store.progress(run_id)


@app.post('/api/runs/{run_id}/stop')
async def stop(run_id: str):
    return await app.state.manager.stop(run_id)


@app.get('/api/runs/{run_id}/events')
async def events(request: Request, run_id: str, cursor: int = 0):
    store = app.state.store
    store.info(run_id)
    try:
        cursor = int(request.headers.get('last-event-id', cursor))
        if not 0 <= cursor < 2**63:
            raise ValueError
    except ValueError as error:
        raise HTTPException(422, '日志游标无效') from error

    async def stream(sequence):
        while True:
            batch = store.events(run_id, sequence)
            for event in batch:
                sequence = event['seq']
                yield f'id: {sequence}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n'
            if batch:
                continue
            if store.info(run_id)['status'] != 'running':
                yield 'event: end\ndata: {}\n\n'
                return
            await asyncio.sleep(0.35)

    return StreamingResponse(stream(cursor), media_type='text/event-stream')


app.mount('/', StaticFiles(directory=STATIC, html=True), name='console')
