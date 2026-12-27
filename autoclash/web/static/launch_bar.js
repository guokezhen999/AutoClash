import {api, byId, element} from './api.js';
import {MAX_INT} from './state.js';

const loopConfigBySerial = new Map();
let ctx = null;
let togglingScreenshots = false;

export const SCREENSHOT_MODES = [
    ['off', '不保存截图'],
    ['errors', '调试模式（仅报错截图）'],
    ['all', '保留关键画面'],
];

export function isTogglingScreenshots() {
    return togglingScreenshots;
}

export function screenshotModeValue(device) {
    return device?.errors_only ? 'errors' : device?.save_screenshots ? 'all' : 'off';
}

export function createScreenshotSelect({device, disabled, onChange}) {
    const select = element('select', null, 'param special-screenshots');
    select.setAttribute('aria-label', '截图保存方式');
    select.title = '按设备保存设置，下次运行或检测账号时生效';
    for (const [value, label] of SCREENSHOT_MODES) {
        select.append(new Option(label, value));
    }
    syncScreenshotSelect(select, device, disabled);
    select.onchange = event => onChange(event.target.value);
    return select;
}

export function syncScreenshotSelect(select, device, disabled) {
    if (!select || !device) return;
    select.value = screenshotModeValue(device);
    select.disabled = Boolean(disabled) || togglingScreenshots;
    select.classList.toggle('is-on', Boolean(device.save_screenshots));
}

function getLoopConfig(serial) {
    if (!loopConfigBySerial.has(serial)) {
        loopConfigBySerial.set(serial, {count: '1', infinite: true});
    }
    return loopConfigBySerial.get(serial);
}

function parseLoopCount(cfg) {
    if (cfg.infinite) return {ok: true, value: null};
    const raw = String(cfg.count ?? '').trim();
    const parsed = Number(raw);
    if (!raw || !Number.isInteger(parsed) || parsed < 1 || parsed > MAX_INT) {
        return {ok: false, error: `循环次数需为 1 ~ ${MAX_INT} 的整数，或勾选「无限」`};
    }
    return {ok: true, value: parsed};
}

export function launchParams(serial) {
    const loop = parseLoopCount(getLoopConfig(serial));
    if (!loop.ok) return {ok: false, error: loop.error};
    return {ok: true, loop_count: loop.value};
}

export async function setScreenshotMode(mode) {
    const view = ctx.current();
    if (!view || togglingScreenshots || view.action) return;
    togglingScreenshots = true;
    ctx.bump();
    view.error = '';
    view.info = '';
    ctx.refreshUi();
    try {
        const result = await api(`${view.path}/screenshots`, 'PATCH', {
            save_screenshots: mode !== 'off', errors_only: mode === 'errors',
        });
        Object.assign(view.device, result);
        ctx.syncListedDevice(view.device.serial, result);
        if (result.errors_only) view.info = '已开启调试模式，下次运行仅在报错时保存截图';
        else view.info = result.save_screenshots ? '下次运行将保留关键画面与文本日志' : '下次运行将不保存截图';
    } catch (error) {
        if (ctx.current() === view) view.error = error.message;
    } finally {
        ctx.bump();
        togglingScreenshots = false;
        ctx.refreshUi();
    }
}

export function initLaunchBar(context) {
    ctx = context;

    byId('save-screenshots').onchange = event => setScreenshotMode(event.target.value);

    byId('loop-count').oninput = event => {
        const view = ctx.current();
        if (!view) return;
        const cfg = getLoopConfig(view.device.serial);
        cfg.count = event.target.value;
        byId('loop-control').classList.toggle('is-on', cfg.infinite || Number(cfg.count) > 1);
    };
    byId('loop-count').onchange = event => {
        const view = ctx.current();
        if (!view) return;
        const cfg = getLoopConfig(view.device.serial);
        cfg.count = event.target.value.trim();
        const parsed = parseLoopCount(cfg);
        if (!parsed.ok) {
            view.error = parsed.error;
        } else {
            cfg.count = String(parsed.value);
            view.error = '';
        }
        ctx.refreshUi();
    };
    byId('loop-infinite').onchange = event => {
        const view = ctx.current();
        if (!view || view.action) return;
        const cfg = getLoopConfig(view.device.serial);
        cfg.infinite = Boolean(event.target.checked);
        view.error = '';
        view.info = view.device.busy ? '' : cfg.infinite
            ? '已开启「无限循环」，启动后将持续循环执行已选账号队列直至手动停止'
            : `已关闭「无限循环」，将执行 ${cfg.count || 1} 轮账号队列`;
        ctx.refreshUi();
    };

    byId('start').onclick = () => ctx.act('runs');
    byId('stop').onclick = () => ctx.act('stop');
}

export function syncLaunchLive(live) {
    const label = !live || live.status !== 'running'
        ? '任务运行中'
        : live.kind === 'scan'
            ? '正在检测账号…'
            : `任务运行中 · ${live.finished} / ${live.total} 账号`;
    byId('launch-busy-text').textContent = label;
    const specialBusy = byId('special-content')?.querySelector('.launch-busy-label');
    if (specialBusy) specialBusy.textContent = label;
}

export function syncLaunchBar({device, locked, busyUi, hasAccounts, pending, count, problem, action, live}) {
    const busy = Boolean(device.busy);
    byId('launch-bar').classList.toggle('is-busy', busy);
    byId('launch-busy').hidden = !busy;
    syncLaunchLive(live);

    const paramLocked = busyUi;
    syncScreenshotSelect(byId('save-screenshots'), device, paramLocked);
    syncScreenshotSelect(byId('special-content')?.querySelector('.special-screenshots'), device, paramLocked);

    const loopCfg = getLoopConfig(device.serial);
    const loopCount = byId('loop-count');
    if (document.activeElement !== loopCount) loopCount.value = loopCfg.count;
    byId('loop-infinite').checked = loopCfg.infinite;
    loopCount.disabled = paramLocked || loopCfg.infinite;
    byId('loop-infinite').disabled = paramLocked;
    byId('loop-control').classList.toggle('is-on', loopCfg.infinite || Number(loopCfg.count) > 1);

    byId('start').hidden = busy;
    byId('start').disabled = locked || togglingScreenshots || !hasAccounts || pending > 0 || !count || Boolean(problem);
    byId('stop').hidden = !busy;
    byId('stop').disabled = action;

    byId('start-label').textContent = count ? `启动任务 (${count})` : '启动任务';
}
