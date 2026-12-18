import {api, byId} from './api.js';
import {formatResolution} from './state.js';

let ctx = null;
let resolving = false;
let migrating = false;
let deleting = false;

export function isDeviceBusyAction() {
    return resolving || migrating || deleting;
}

function setFeedback(message, tone = '') {
    const node = byId('dd-feedback');
    node.textContent = message;
    node.className = `dialog-feedback ${tone}`.trim();
    node.hidden = !message;
}

function populateMigrate(reset = false) {
    const devices = ctx.devices();
    const current = ctx.current();
    const sourceSelect = byId('migrate-source');
    const targetSelect = byId('migrate-target');
    const prevSource = reset ? '' : sourceSelect.value;
    const prevTarget = reset ? '' : targetSelect.value;
    sourceSelect.replaceChildren();
    targetSelect.replaceChildren();
    for (const device of devices) {
        const text = `${device.model || 'Android 设备'} · ${device.serial} (${device.count} 个账号)`;
        sourceSelect.add(new Option(text, device.serial));
        targetSelect.add(new Option(text, device.serial));
    }
    const has = serial => devices.some(item => item.serial === serial);
    if (has(prevSource) && has(prevTarget)) {
        sourceSelect.value = prevSource;
        targetSelect.value = prevTarget;
    } else if (current && devices.length >= 2) {
        const others = devices.filter(item => item.serial !== current.device.serial);
        if (current.device.count > 0) {
            sourceSelect.value = current.device.serial;
            targetSelect.value = (others.find(item => item.state === 'device') || others[0]).serial;
        } else {
            sourceSelect.value = (others.find(item => item.count > 0) || others[0]).serial;
            targetSelect.value = current.device.serial;
        }
    }
    syncMigrateControls();
}

function syncMigrateControls() {
    const devices = ctx.devices();
    const current = ctx.current();
    const canMigrate = devices.length >= 2;
    const sourceSelect = byId('migrate-source');
    const targetSelect = byId('migrate-target');
    const source = devices.find(item => item.serial === sourceSelect.value);
    const target = devices.find(item => item.serial === targetSelect.value);
    const busy = migrating || deleting || current?.device.busy || current?.action || (current?.pending ?? 0) > 0;

    sourceSelect.disabled = !canMigrate || busy;
    targetSelect.disabled = !canMigrate || busy;
    byId('migrate-apply').disabled = !canMigrate || busy || !source || !target
        || source.serial === target.serial || source.busy || target.busy;
    byId('migrate-tip').textContent = canMigrate
        ? '按 Supercell ID 名称覆盖目标设备配置，不影响源设备。'
        : '至少需要两台已记录设备才能迁移配置。';
}

export function syncDeviceDialog() {
    const dialog = byId('device-dialog');
    const view = ctx?.current();
    if (!dialog?.open || !view) return;
    const {device, pending, action} = view;
    const online = ctx.isOnline(device);
    const busyUi = view.loading || action || resolving || migrating || deleting;
    const resLocked = device.busy || busyUi;
    const resText = formatResolution(device);

    byId('dd-title').textContent = device.model || 'Android 设备';
    byId('dd-sub').textContent = device.serial;
    const status = byId('dd-status');
    status.textContent = ctx.deviceStateLabel(device);
    status.className = `badge ${ctx.deviceTone(device)}`.trim();

    const tcp = device.serial.includes(':');
    byId('dd-reconnect-row').hidden = online || device.busy || !tcp;
    byId('reconnect').disabled = ctx.isConnecting() || busyUi;

    byId('res-width').disabled = resLocked;
    byId('res-height').disabled = resLocked;
    byId('res-save').disabled = resLocked;
    byId('res-detect').disabled = !online || resLocked;
    byId('res-auto').disabled = resLocked || !resText;
    byId('res-hint').textContent = resText
        ? `当前按 ${resText} 映射到 1600 × 900 模板`
        : '运行时自动识别横屏 16:9 分辨率并映射';

    byId('delete-device').disabled = device.busy || busyUi || pending > 0;
    syncMigrateControls();
}

export function openDeviceDialog() {
    const view = ctx?.current();
    const dialog = byId('device-dialog');
    if (!view || !dialog) return;
    byId('res-width').value = view.device.resolution_width ?? '';
    byId('res-height').value = view.device.resolution_height ?? '';
    setFeedback('');
    populateMigrate(true);
    if (!dialog.open) dialog.showModal();
    syncDeviceDialog();
}

export function closeDeviceDialog() {
    const dialog = byId('device-dialog');
    if (dialog?.open) dialog.close();
}

async function saveResolution(width, height) {
    const view = ctx.current();
    if (!view || resolving || view.device.busy || view.action) return;
    resolving = true;
    ctx.bump();
    setFeedback('');
    ctx.refreshUi();
    try {
        const result = await api(`${view.path}/resolution`, 'PATCH', {width, height});
        view.device.resolution_width = result.resolution_width;
        view.device.resolution_height = result.resolution_height;
        ctx.syncListedDevice(view.device.serial, {
            resolution_width: result.resolution_width,
            resolution_height: result.resolution_height,
        });
        byId('res-width').value = result.resolution_width ?? '';
        byId('res-height').value = result.resolution_height ?? '';
        const msg = result.resolution_width
            ? `已保存分辨率 ${result.resolution_width} × ${result.resolution_height}`
            : '已切换为运行时自动识别分辨率';
        setFeedback(msg, 'ok');
        view.info = msg;
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        ctx.bump();
        resolving = false;
        ctx.refreshUi();
    }
}

async function detectResolution() {
    const view = ctx.current();
    if (!view || resolving || view.device.busy || view.action) return;
    resolving = true;
    ctx.bump();
    setFeedback('');
    ctx.refreshUi();
    try {
        const result = await api(`${view.path}/resolution/detect`, 'POST');
        view.device.resolution_width = result.resolution_width;
        view.device.resolution_height = result.resolution_height;
        ctx.syncListedDevice(view.device.serial, {
            resolution_width: result.resolution_width,
            resolution_height: result.resolution_height,
        });
        byId('res-width').value = result.resolution_width ?? '';
        byId('res-height').value = result.resolution_height ?? '';
        const msg = `已自动获取设备分辨率 ${result.resolution_width} × ${result.resolution_height}`;
        setFeedback(msg, 'ok');
        view.info = msg;
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        ctx.bump();
        resolving = false;
        ctx.refreshUi();
    }
}

async function migrateConfig(event) {
    event.preventDefault();
    const view = ctx.current();
    if (migrating || deleting || !view) return;
    const source_serial = byId('migrate-source').value;
    const target_serial = byId('migrate-target').value;
    if (!source_serial || !target_serial || source_serial === target_serial) {
        setFeedback('请选择两台不同的设备进行迁移', 'error');
        return;
    }
    migrating = true;
    ctx.bump();
    setFeedback('');
    ctx.refreshUi();
    try {
        const result = await api('/devices/migrate', 'POST', {source_serial, target_serial});
        closeDeviceDialog();
        await ctx.afterMigrate(result, source_serial, target_serial);
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        ctx.bump();
        migrating = false;
        ctx.refreshUi();
    }
}

async function removeDevice() {
    const view = ctx.current();
    if (!view || view.device.busy || view.action || view.pending || deleting || migrating) return;
    const {serial} = view.device;
    const tip = serial.includes(':') ? '，并断开其 ADB 连接' : '';
    if (!window.confirm(`确定删除设备 ${serial} 及其保存的账号配置和运行记录${tip}吗？`)) return;
    deleting = true;
    ctx.bump();
    setFeedback('');
    ctx.refreshUi();
    try {
        const result = await api(view.path, 'DELETE');
        closeDeviceDialog();
        await ctx.afterRemove(result, serial);
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        ctx.bump();
        deleting = false;
        ctx.refreshUi();
    }
}

export function initDeviceDialog(context) {
    ctx = context;
    const dialog = byId('device-dialog');

    byId('dd-close').onclick = closeDeviceDialog;
    dialog.onclick = event => {
        if (event.target === dialog) closeDeviceDialog();
    };
    byId('reconnect').onclick = async () => {
        const view = ctx.current();
        if (!view) return;
        closeDeviceDialog();
        await ctx.reconnect(view.device.serial);
    };

    byId('resolution-form').onsubmit = event => {
        event.preventDefault();
        const rawW = byId('res-width').value.trim();
        const rawH = byId('res-height').value.trim();
        if (!rawW && !rawH) {
            saveResolution(null, null);
            return;
        }
        const width = Number(rawW);
        const height = Number(rawH);
        if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0) {
            setFeedback('请输入有效的正整数宽度和高度（如 1600 × 900）', 'error');
            return;
        }
        saveResolution(width, height);
    };
    byId('res-detect').onclick = detectResolution;
    byId('res-auto').onclick = () => saveResolution(null, null);

    byId('migrate-source').onchange = syncMigrateControls;
    byId('migrate-target').onchange = syncMigrateControls;
    byId('migrate').onsubmit = migrateConfig;
    byId('delete-device').onclick = removeDevice;
}
