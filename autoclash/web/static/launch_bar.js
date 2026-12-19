import {api, byId} from './api.js';
import {MAX_INT} from './state.js';

const DEFAULT_DONATE_THRESHOLD = '25000';
const loopConfigBySerial = new Map();
const skipRatioBySerial = new Map();
const donateThresholdBySerial = new Map();
let ctx = null;
let togglingScreenshots = false;

function getLoopConfig(serial) {
    if (!loopConfigBySerial.has(serial)) {
        loopConfigBySerial.set(serial, {count: '1', infinite: false});
    }
    return loopConfigBySerial.get(serial);
}

function getSkipRatio(serial) {
    if (!skipRatioBySerial.has(serial)) {
        let saved = '';
        try {
            saved = window.localStorage.getItem(`autoclash:skipRatio:${serial}`) || '';
        } catch {
            saved = '';
        }
        skipRatioBySerial.set(serial, saved);
    }
    return skipRatioBySerial.get(serial);
}

function setSkipRatio(serial, value) {
    skipRatioBySerial.set(serial, value);
    try {
        if (value) window.localStorage.setItem(`autoclash:skipRatio:${serial}`, value);
        else window.localStorage.removeItem(`autoclash:skipRatio:${serial}`);
    } catch {
        // Ignore storage quota / privacy mode errors
    }
}

function parseSkipRatio(raw) {
    const text = String(raw ?? '').trim();
    if (!text) return {ok: true, value: null};
    const parsed = Number(text);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 100) {
        return {ok: false, error: '满仓跳过比例需为 1 ~ 100 的整数，或留空表示不启用'};
    }
    return {ok: true, value: parsed};
}

function getDonateThreshold(serial) {
    if (!donateThresholdBySerial.has(serial)) {
        let saved = DEFAULT_DONATE_THRESHOLD;
        try {
            const stored = window.localStorage.getItem(`autoclash:donateThreshold:${serial}`);
            if (stored !== null) saved = stored;
        } catch {
            saved = DEFAULT_DONATE_THRESHOLD;
        }
        donateThresholdBySerial.set(serial, saved);
    }
    return donateThresholdBySerial.get(serial);
}

function setDonateThreshold(serial, value) {
    donateThresholdBySerial.set(serial, value);
    try {
        window.localStorage.setItem(`autoclash:donateThreshold:${serial}`, value);
    } catch {
        // Ignore storage quota / privacy mode errors
    }
}

function parseDonateThreshold(raw) {
    const text = String(raw ?? '').trim();
    if (!text) return {ok: true, value: null};
    const parsed = Number(text);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > MAX_INT) {
        return {ok: false, error: `都城捐币阈值需为 1 ~ ${MAX_INT} 的整数，或留空表示不启用`};
    }
    return {ok: true, value: parsed};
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
    const skip = parseSkipRatio(getSkipRatio(serial));
    if (!skip.ok) return {ok: false, error: skip.error};
    const donate = parseDonateThreshold(getDonateThreshold(serial));
    if (!donate.ok) return {ok: false, error: donate.error};
    return {
        ok: true,
        loop_count: loop.value,
        skip_storage_ratio: skip.value,
        capital_donate_threshold: donate.value,
    };
}

async function toggleScreenshots(enabled) {
    const view = ctx.current();
    if (!view || togglingScreenshots || view.device.busy || view.action) return;
    togglingScreenshots = true;
    ctx.bump();
    view.error = '';
    view.info = '';
    ctx.refreshUi();
    try {
        const result = await api(`${view.path}/screenshots`, 'PATCH', {save_screenshots: enabled});
        view.device.save_screenshots = result.save_screenshots;
        ctx.syncListedDevice(view.device.serial, {save_screenshots: result.save_screenshots});
        view.info = result.save_screenshots ? '已开启「保留截图」，下次运行将保存截图与文本日志' : '已关闭「保留截图」';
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

    byId('save-screenshots').onchange = event => toggleScreenshots(event.target.checked);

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
        if (!view || view.device.busy || view.action) return;
        const cfg = getLoopConfig(view.device.serial);
        cfg.infinite = Boolean(event.target.checked);
        view.error = '';
        view.info = cfg.infinite
            ? '已开启「无限循环」，启动后将持续循环执行已选账号队列直至手动停止'
            : `已关闭「无限循环」，将执行 ${cfg.count || 1} 轮账号队列`;
        ctx.refreshUi();
    };

    byId('skip-storage-ratio').oninput = event => {
        const view = ctx.current();
        if (!view) return;
        const raw = event.target.value;
        setSkipRatio(view.device.serial, raw);
        byId('skip-ratio-control').classList.toggle('is-on', parseSkipRatio(raw).value != null);
    };
    byId('skip-storage-ratio').onchange = event => {
        const view = ctx.current();
        if (!view) return;
        const raw = event.target.value.trim();
        const parsed = parseSkipRatio(raw);
        if (!parsed.ok) {
            setSkipRatio(view.device.serial, raw);
            view.error = parsed.error;
        } else {
            setSkipRatio(view.device.serial, parsed.value == null ? '' : String(parsed.value));
            view.error = '';
            view.info = parsed.value == null
                ? '已关闭「满仓跳过」，家乡任务将正常进攻'
                : `已开启「满仓跳过」：金币、圣水、黑油储量均 ≥ ${parsed.value}% 时跳过家乡进攻`;
        }
        ctx.refreshUi();
    };

    byId('capital-donate-threshold').oninput = event => {
        const view = ctx.current();
        if (!view) return;
        const raw = event.target.value;
        setDonateThreshold(view.device.serial, raw);
        byId('donate-threshold-control').classList.toggle('is-on', parseDonateThreshold(raw).value != null);
    };
    byId('capital-donate-threshold').onchange = event => {
        const view = ctx.current();
        if (!view) return;
        const raw = event.target.value.trim();
        const parsed = parseDonateThreshold(raw);
        if (!parsed.ok) {
            setDonateThreshold(view.device.serial, raw);
            view.error = parsed.error;
        } else {
            setDonateThreshold(view.device.serial, parsed.value == null ? '' : String(parsed.value));
            view.error = '';
            view.info = parsed.value == null
                ? '已关闭「都城捐币」，都城任务将直接进攻'
                : `已开启「都城捐币」：都城币 > ${parsed.value} 时进攻前先去都城宝库捐献`;
        }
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
    byId('launch-params').hidden = busy;
    byId('launch-busy').hidden = !busy;
    syncLaunchLive(live);

    const paramLocked = busy || busyUi;
    const saveShot = byId('save-screenshots');
    saveShot.checked = Boolean(device.save_screenshots);
    saveShot.disabled = paramLocked || togglingScreenshots;
    byId('capture-control').classList.toggle('is-on', saveShot.checked);

    const loopCfg = getLoopConfig(device.serial);
    const loopCount = byId('loop-count');
    if (document.activeElement !== loopCount) loopCount.value = loopCfg.count;
    byId('loop-infinite').checked = loopCfg.infinite;
    loopCount.disabled = paramLocked || loopCfg.infinite;
    byId('loop-infinite').disabled = paramLocked;
    byId('loop-control').classList.toggle('is-on', loopCfg.infinite || Number(loopCfg.count) > 1);

    const skipRaw = getSkipRatio(device.serial);
    const skipInput = byId('skip-storage-ratio');
    if (document.activeElement !== skipInput) skipInput.value = skipRaw;
    skipInput.disabled = paramLocked;
    byId('skip-ratio-control').classList.toggle('is-on', parseSkipRatio(skipRaw).value != null);

    const donateRaw = getDonateThreshold(device.serial);
    const donateInput = byId('capital-donate-threshold');
    if (document.activeElement !== donateInput) donateInput.value = donateRaw;
    donateInput.disabled = paramLocked;
    byId('donate-threshold-control').classList.toggle('is-on', parseDonateThreshold(donateRaw).value != null);

    byId('start').hidden = busy;
    byId('start').disabled = locked || !hasAccounts || pending > 0 || !count || Boolean(problem);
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
