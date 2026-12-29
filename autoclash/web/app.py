import asyncio
import fcntl
import json
import re
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from autoclash.device.discovery import (
    connect_device,
    detect_device_resolution,
    disconnect_device,
    list_devices,
)
from autoclash.runner.capture import read_manifest
from autoclash.runner.manager import Manager
from autoclash.vision.army_catalog import army_catalog_payload, get_army_unit_icon_path
from autoclash.vision.clan_games_catalog import clan_games_catalog_payload, get_task_icon_path
from autoclash.search.catalog import APK_ICON_FOLDERS, APK_ICONS_DIR
from autoclash.search.client import ClashApiClient
from autoclash.search.service import SearchService
from autoclash.search.store import SearchStore
from autoclash.web.schemas import (
    AccountsReplace, ClanWarStart, Connect, CwlMedalsStart, DonateStart, ImportAccountConfig, Migrate, Patch, Resolution, SaveScreenshots, ShopClaim, ShopToken, Start,
)
from autoclash.web.search import router as search_router
from autoclash.web.shop import Shop
from autoclash.web.store import Conflict, Store


DATA_DIR = Path.home() / 'Library/Application Support/AutoClash'
CAPTURES_DIR = DATA_DIR / 'captures'
SHOP_TOKEN_FILE = DATA_DIR / 'playwright_extension_token'
SEARCH_DB_FILE = DATA_DIR / 'clash_search.sqlite3'
SEARCH_CREDENTIALS_FILE = DATA_DIR / 'clash_api_credentials.json'
SEARCH_ASSETS_DIR = DATA_DIR / 'clash_assets'
STATIC = Path(__file__).with_name('static')
_SAFE_NAME = re.compile(r'^[A-Za-z0-9._-]+$')


@asynccontextmanager
async def lifespan(app):
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (DATA_DIR / 'launcher.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('网页启动台已在运行') from error
        app.state.store = Store(DATA_DIR / 'launcher.sqlite3', captures_dir=CAPTURES_DIR)
        app.state.manager = Manager(app.state.store)
        app.state.shop = Shop(app.state.store.db, token_path=SHOP_TOKEN_FILE)
        app.state.search = SearchService(
            SearchStore(SEARCH_DB_FILE),
            ClashApiClient(credentials_path=SEARCH_CREDENTIALS_FILE, assets_dir=SEARCH_ASSETS_DIR),
        )
        app.state.discovery = asyncio.Lock()
        try:
            app.state.search.start_scheduler()
            yield
        finally:
            await app.state.search.close()
            await app.state.shop.close()
            await app.state.manager.close()
            app.state.store.db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(search_router)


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
    if any('siege_priority' in item['loc'] for item in error.errors()):
        return JSONResponse({'detail': '请检查攻城机器优先级，机型必须有效且不能重复'}, 422)
    if any('army_styles' in item['loc'] for item in error.errors()):
        return JSONResponse({'detail': '请检查流派名称、识别兵种和要放置的单位'}, 422)
    if request.url.path == '/api/shop/token':
        return JSONResponse({'detail': '请输入有效的 Playwright 扩展令牌。'}, 422)
    if request.url.path.startswith('/api/shop/'):
        return JSONResponse({'detail': '请检查商城账号选择或记录页码。'}, 422)
    if request.url.path.startswith('/api/search/'):
        return JSONResponse({'detail': '请检查输入的标签、凭证或查询参数。'}, 422)
    if request.url.path.endswith('/donate'):
        return JSONResponse({'detail': '捐兵设置无效，请检查所选账号、单号运行时长（正整数分钟）、资源补给阈值（1~100%）和循环次数'}, 422)
    if request.url.path.endswith('/clan-war'):
        return JSONResponse({'detail': '部落战设置无效，请检查所选账号、对方序号（1~50，不能重复）和下兵位置'}, 422)
    if request.url.path.endswith('/import-config'):
        return JSONResponse({'detail': '导入配置参数无效，请检查来源设备、来源账号和目标账号选择'}, 422)
    return JSONResponse({'detail': '设置无效，请检查任务开关、场数、换人次数、资源门槛、满仓跳过比例或都城捐币阈值'}, 422)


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
            device['summary'] = app.state.store.run_summary(active.run_id)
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
        raise Conflict('设备正在运行，请等待当前任务结束后再执行此操作')


def _safe_name(name):
    if not name or '..' in name or not _SAFE_NAME.fullmatch(name):
        raise HTTPException(400, '无效的目录或文件名')
    return name


def _captures_root():
    root = app.state.store.captures_dir or CAPTURES_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _capture_folder(dir_name):
    _safe_name(dir_name)
    root = _captures_root()
    target = (root / dir_name).resolve()
    if target.parent != root or not target.is_dir():
        raise HTTPException(404, '截图目录不存在')
    return target


def _capture_png(dir_name, filename):
    folder = _capture_folder(dir_name)
    _safe_name(filename)
    if not filename.lower().endswith('.png'):
        raise HTTPException(400, '仅支持 PNG 截图文件')
    target = (folder / filename).resolve()
    if target.parent != folder or not target.is_file():
        raise HTTPException(404, '截图文件不存在')
    return target


def _call_422(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


async def _require_online_device(serial):
    _idle(serial)
    devices = await _devices()
    _idle(serial)
    device = next((item for item in devices if item['serial'] == serial), None)
    if not device:
        raise HTTPException(404, '设备不存在')
    if device['state'] != 'device':
        raise Conflict('设备不在线，请检查连接和 USB 调试授权')
    return device


async def _with_refreshed_devices(payload):
    try:
        detected = await asyncio.to_thread(list_devices)
    except RuntimeError:
        return dict(payload, devices=None)
    return dict(payload, devices=_enrich(detected))


def _active_capture_dirs():
    active = set()
    for job in app.state.manager.active.values():
        try:
            info = app.state.store.info(job.run_id)
        except KeyError:
            continue
        if info.get('capture_dir'):
            active.add(info['capture_dir'])
    return active


def _capture_stats(folder):
    if not folder or not folder.is_dir():
        return {'capture_exists': False, 'image_count': 0, 'size_bytes': 0, 'has_log_file': False}
    images = 0
    total = 0
    for child in folder.iterdir():
        if child.is_file():
            try:
                total += child.stat().st_size
            except OSError:
                pass
            if child.suffix.lower() == '.png':
                images += 1
    return {
        'capture_exists': True,
        'image_count': images,
        'size_bytes': total,
        'has_log_file': (folder / 'run.log').is_file(),
    }


def _capture_files(dir_name, folder):
    manifest = {entry['file']: entry for entry in read_manifest(folder)}
    files = []
    for child in sorted(folder.glob('*.png')):
        meta = manifest.get(child.name, {})
        try:
            size = child.stat().st_size
        except OSError:
            size = 0
        files.append({
            'name': child.name,
            'size_bytes': size,
            'time': meta.get('time'),
            'account': meta.get('account'),
            'task': meta.get('task'),
            'phase': meta.get('phase'),
            'state': meta.get('state'),
            'url': f'/api/captures/{dir_name}/files/{child.name}',
        })
    return files


async def _launch(serial, start=None):
    await _require_online_device(serial)
    return _call_422(app.state.manager.start, serial, start)


@app.get('/store')
async def store_page():
    return FileResponse(STATIC / 'shop.html')


@app.get('/api/clan-games/catalog')
async def clan_games_catalog():
    return {'tasks': clan_games_catalog_payload()}


@app.get('/api/clan-games/tasks/{task_id}/icon')
async def clan_games_task_icon(task_id: str):
    path = get_task_icon_path(task_id)
    if path is None or not path.is_file():
        raise HTTPException(404, '竞赛任务图标不存在')
    return FileResponse(path, media_type='image/png')


@app.get('/api/home-army/catalog')
async def home_army_catalog():
    return {'units': army_catalog_payload()}


@app.get('/api/home-army/units/{unit_id}/icon')
async def home_army_unit_icon(unit_id: str):
    path = get_army_unit_icon_path(unit_id)
    if path is None or not path.is_file():
        raise HTTPException(404, '兵种图标不存在')
    # Siege recognition uses a narrow strip. Use the square portrait for the editor.
    portrait = STATIC / 'siege_icons' / path.name
    return FileResponse(portrait if portrait.is_file() else path, media_type='image/png')


@app.get('/api/shop/state')
async def shop_state():
    return app.state.shop.state()


@app.put('/api/shop/token')
async def shop_set_token(body: ShopToken):
    return _call_422(app.state.shop.set_token, body.token)


@app.delete('/api/shop/token')
async def shop_clear_token():
    return app.state.shop.clear_token()


@app.post('/api/shop/scan', status_code=202)
async def shop_scan():
    return app.state.shop.start()


@app.post('/api/shop/claim', status_code=202)
async def shop_claim(body: ShopClaim):
    return app.state.shop.start(body.account_ids)


@app.get('/api/shop/history')
async def shop_history(account_id: int = Query(None, gt=0, le=2**63-1),
                       page: int = Query(1, ge=1, le=2**31-1)):
    return app.state.shop.history(account_id, page)


@app.get('/api/statistics')
async def statistics():
    return app.state.store.statistics()


@app.post('/api/statistics/reset-capital')
async def reset_weekly_capital():
    return app.state.store.reset_weekly_capital()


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
        result = _call_422(app.state.store.migrate, body.source_serial, body.target_serial)
        return await _with_refreshed_devices(result)


@app.delete('/api/devices/{serial}')
async def remove_device(serial: str):
    async with app.state.discovery:
        _idle(serial)
        if not app.state.store.has_device(serial):
            raise HTTPException(404, '设备不存在')
        await asyncio.to_thread(disconnect_device, serial)
        app.state.store.delete_device(serial)
        return await _with_refreshed_devices({'serial': serial})


@app.patch('/api/devices/{serial}/resolution')
async def set_resolution(serial: str, body: Resolution):
    _idle(serial)
    return _call_422(app.state.store.set_resolution, serial, body.width, body.height)


@app.patch('/api/devices/{serial}/screenshots')
async def set_screenshots(serial: str, body: SaveScreenshots):
    return app.state.store.set_save_screenshots(serial, body.save_screenshots, errors_only=body.errors_only)


@app.get('/api/devices/{serial}/runs')
async def device_runs(serial: str, limit: int = 50):
    limit = max(1, min(limit, 200))
    root = _captures_root()
    active_dirs = _active_capture_dirs()
    runs = app.state.store.runs_for_device(serial, limit=limit)
    enriched = []
    for run in runs:
        dir_name = run.get('capture_dir')
        folder = (root / dir_name) if dir_name else None
        stats = _capture_stats(folder)
        enriched.append({
            **run,
            **stats,
            'capture_path': str(folder) if (dir_name and stats['capture_exists']) else None,
            'active': bool(dir_name and dir_name in active_dirs),
        })
    return {'captures_root': str(root), 'runs': enriched}


@app.delete('/api/devices/{serial}/captures')
async def clear_device_captures(serial: str):
    _idle(serial)
    root = _captures_root()
    runs = app.state.store.runs_for_device(serial, limit=500)
    deleted = 0
    for run in runs:
        dir_name = run.get('capture_dir')
        if not dir_name:
            continue
        target = (root / dir_name).resolve()
        if target.parent == root and target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            deleted += 1
        app.state.store.clear_capture_dir(dir_name)
    return {'serial': serial, 'deleted_count': deleted}


@app.post('/api/devices/{serial}/resolution/detect')
async def detect_resolution(serial: str):
    await _require_online_device(serial)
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
    # Store.create 已固定本次任务队列及配置快照，这里只更新后续启动使用的账号设置。
    return app.state.store.patch(serial, body)


@app.post('/api/devices/{serial}/accounts/import-config')
async def import_account_config(serial: str, body: ImportAccountConfig):
    # 同 PATCH：只更新后续启动使用的账号配置，不影响正在执行的快照。
    return _call_422(app.state.store.import_account_config, serial, body)


@app.put('/api/devices/{serial}/accounts')
async def replace_accounts(serial: str, body: AccountsReplace):
    _idle(serial)
    return _call_422(app.state.store.replace_accounts, serial, body)


@app.post('/api/devices/{serial}/runs', status_code=202)
async def start(serial: str, body: Start):
    return await _launch(serial, body)


@app.post('/api/devices/{serial}/cwl-medals', status_code=202)
async def cwl_medals(serial: str, body: CwlMedalsStart):
    return await _launch(serial, body)


@app.post('/api/devices/{serial}/donate', status_code=202)
async def donate(serial: str, body: DonateStart):
    return await _launch(serial, body)


@app.post('/api/devices/{serial}/clan-war', status_code=202)
async def clan_war(serial: str, body: ClanWarStart):
    return await _launch(serial, body)


@app.get('/api/runs/{run_id}')
async def progress(run_id: str):
    return app.state.store.progress(run_id)


@app.get('/api/runs/{run_id}/log')
async def run_log(run_id: str, download: bool = False):
    text = app.state.store.format_run_log(run_id)
    headers = {}
    if download:
        headers['Content-Disposition'] = f'attachment; filename="autoclash_{run_id[:8]}.log"'
    return PlainTextResponse(text, media_type='text/plain; charset=utf-8', headers=headers)


def _reveal_in_finder(target: Path, *, reveal: bool = True):
    cmd = ['open', '-R', str(target)] if reveal else ['open', str(target)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise HTTPException(500, result.stderr.strip() or '无法在 Finder 中打开目录')


@app.post('/api/captures/reveal')
async def reveal_captures_root():
    root = _captures_root()
    await asyncio.to_thread(_reveal_in_finder, root, reveal=False)
    return {'path': str(root)}


@app.post('/api/captures/{dir_name}/reveal')
async def reveal_capture_dir(dir_name: str):
    folder = _capture_folder(dir_name)
    await asyncio.to_thread(_reveal_in_finder, folder, reveal=True)
    return {'path': str(folder)}


@app.get('/api/captures/{dir_name}')
async def capture_detail(dir_name: str):
    folder = _capture_folder(dir_name)
    stats = _capture_stats(folder)
    files = _capture_files(dir_name, folder)
    run = app.state.store.run_by_capture_dir(dir_name)
    return {
        'dir_name': dir_name,
        'path': str(folder),
        'active': dir_name in _active_capture_dirs(),
        'run': run,
        'files': files,
        **stats,
    }


@app.get('/api/captures/{dir_name}/files/{filename}')
async def capture_file(dir_name: str, filename: str):
    return FileResponse(_capture_png(dir_name, filename), media_type='image/png')


@app.delete('/api/captures/{dir_name}')
async def delete_capture(dir_name: str):
    if dir_name in _active_capture_dirs():
        raise Conflict('该目录正在写入中，请等待任务结束后再删除')
    folder = _capture_folder(dir_name)
    shutil.rmtree(folder)
    app.state.store.clear_capture_dir(dir_name)
    return {'deleted': dir_name}


@app.delete('/api/captures/{dir_name}/files/{filename}')
async def delete_capture_file(dir_name: str, filename: str):
    if dir_name in _active_capture_dirs():
        raise Conflict('该目录正在写入中，请等待任务结束后再删除')
    _capture_png(dir_name, filename).unlink()
    return {'deleted': filename}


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


# Serve only the exported image folders, keeping the APK and translation data private.
for folder in APK_ICON_FOLDERS:
    if (APK_ICONS_DIR / folder).is_dir():
        app.mount(f'/search_icons/apk/{folder}', StaticFiles(directory=APK_ICONS_DIR / folder))

app.mount('/', StaticFiles(directory=STATIC, html=True), name='console')
