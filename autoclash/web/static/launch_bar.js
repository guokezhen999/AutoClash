import {api, byId} from './api.js';
import {MAX_INT} from './state.js';

const loopConfigBySerial = new Map();
let ctx = null;
let togglingScreenshots = false;

function getLoopConfig(serial) {
    if (!loopConfigBySerial.has(serial)) {
        loopConfigBySerial.set(serial, {count: '1', infinite: false});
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

async function setScreenshotMode(mode) {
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
    const text = byId('launch-busy-text');
    if (!live || live.status !== 'running') {
        text.textContent = '任务运行中';
    } else if (live.kind === 'scan') {
        text.textContent = '正在检测账号…';
    } else {
        text.textContent = `任务运行中 · ${live.finished} / ${live.total} 账号`;
    }
}

export function syncLaunchBar({device, locked, busyUi, hasAccounts, pending, count, problem, action, live}) {
    const busy = Boolean(device.busy);
    byId('launch-bar').classList.toggle('is-busy', busy);
    byId('launch-busy').hidden = !busy;
    syncLaunchLive(live);

    const paramLocked = busyUi;
    const saveShot = byId('save-screenshots');
    saveShot.value = device.errors_only ? 'errors' : device.save_screenshots ? 'all' : 'off';
    saveShot.disabled = paramLocked || togglingScreenshots;
    saveShot.classList.toggle('is-on', Boolean(device.save_screenshots));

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

    let hint = '';
    if (!busy) {
        if (!hasAccounts) hint = '请先检测账号';
        else if (!count) hint = '未选择参与运行的账号';
        else if (problem) hint = '有账号配置待完善';
        else if (pending > 0) hint = '正在保存…';
        else hint = `将运行 ${count} 个账号`;
    }
    const hintNode = byId('launch-hint');
    hintNode.textContent = hint;
    hintNode.classList.toggle('warn', Boolean(hasAccounts && (!count || problem)));
}
