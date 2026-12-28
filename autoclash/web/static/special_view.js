import {byId, checkbox, element} from './api.js';
import {accountName} from './account_names.js';
import {openHomeArmyDialog} from './home_army_view.js';
import {createScreenshotSelect, isTogglingScreenshots} from './launch_bar.js';
import {MAX_INT, armyStylesIssue, armyUnitsIssue} from './state.js';

const STORAGE_PREFIX = 'autoclash:special:donate:';
const CLAN_WAR_STORAGE_PREFIX = 'autoclash:special:clan-war:';
const CLAN_WAR_DIRECTIONS = ['上', '下', '左', '右', '左上', '右上', '左下', '右下'];

const DEFAULT_DONATE_CONFIG = () => ({
    durationMinutes: '30',
    resourceThreshold: '20',
    selected: {},
});

const DEFAULT_CLAN_WAR_CONFIG = () => ({
    autoCleanup: false,
    autoStartIndex: '1',
    target1Index: '1',
    target1Direction: '左上',
    target2Index: '2',
    target2Direction: '右下',
    restartAfterDeploy: false,
    customOrder: false,
    order: [],
    selected: {},
});

const donateConfigs = new Map();
const clanWarConfigs = new Map();
let dragCleanup = null;

function loadClanWarConfig(serial) {
    if (clanWarConfigs.has(serial)) return clanWarConfigs.get(serial);
    const cfg = DEFAULT_CLAN_WAR_CONFIG();
    try {
        const raw = localStorage.getItem(CLAN_WAR_STORAGE_PREFIX + serial);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object') {
                cfg.autoCleanup = parsed.autoCleanup === true;
                cfg.autoStartIndex = String(parsed.autoStartIndex ?? parsed.target1Index ?? '1');
                if (parsed.target1Index != null) cfg.target1Index = String(parsed.target1Index);
                if (CLAN_WAR_DIRECTIONS.includes(parsed.target1Direction)) cfg.target1Direction = parsed.target1Direction;
                if (parsed.target2Index != null) cfg.target2Index = String(parsed.target2Index);
                if (CLAN_WAR_DIRECTIONS.includes(parsed.target2Direction)) cfg.target2Direction = parsed.target2Direction;
                cfg.restartAfterDeploy = parsed.restartAfterDeploy === true;
                cfg.customOrder = parsed.customOrder === true;
                if (Array.isArray(parsed.order)) {
                    cfg.order = parsed.order.filter(name => typeof name === 'string');
                }
                if (parsed.selected && typeof parsed.selected === 'object') cfg.selected = parsed.selected;
            }
        }
    } catch {}
    clanWarConfigs.set(serial, cfg);
    return cfg;
}

function saveClanWarConfig(serial, cfg) {
    try {
        localStorage.setItem(CLAN_WAR_STORAGE_PREFIX + serial, JSON.stringify(cfg));
    } catch {}
}

function parseWarIndex(raw) {
    const text = String(raw ?? '').trim();
    if (!text) return null;
    const value = Number(text);
    if (!Number.isInteger(value) || value < 1 || value > 50) return NaN;
    return value;
}

function loadDonateConfig(serial) {
    if (donateConfigs.has(serial)) return donateConfigs.get(serial);
    const cfg = DEFAULT_DONATE_CONFIG();
    try {
        const raw = localStorage.getItem(STORAGE_PREFIX + serial);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object') {
                const dur = parsed.durationMinutes ?? parsed.defaultDuration;
                if (dur != null) cfg.durationMinutes = String(dur);
                if (parsed.resourceThreshold != null) cfg.resourceThreshold = String(parsed.resourceThreshold);
                if (parsed.selected && typeof parsed.selected === 'object') cfg.selected = parsed.selected;
            }
        }
    } catch {}
    donateConfigs.set(serial, cfg);
    return cfg;
}

function saveDonateConfig(serial, cfg) {
    try {
        localStorage.setItem(STORAGE_PREFIX + serial, JSON.stringify(cfg));
    } catch {}
}

function parsePositiveInt(raw) {
    const text = String(raw ?? '').trim();
    if (!text) return null;
    const value = Number(text);
    if (!Number.isInteger(value) || value < 1 || value > MAX_INT) return null;
    return value;
}

function parseThreshold(raw) {
    const text = String(raw ?? '').trim();
    if (!text) return {ok: true, value: null};
    const value = Number(text);
    if (!Number.isInteger(value) || value < 1 || value > 100) {
        return {ok: false, error: '阈值需为 1~100 或留空'};
    }
    return {ok: true, value};
}

function buildEmptyPanel() {
    const panel = element('section', null, 'panel placeholder');
    const link = element('a', '运行配置', 'text-link');
    link.href = '#/config';
    const message = element('p');
    message.append('请先在', link, '中检测或添加账号。');
    panel.append(message);
    return panel;
}

function buildAccountGrid(accounts, isChecked, locked, onToggle) {
    const items = accounts.map(account => {
        const item = element('label');
        const name = accountName(account);
        const check = checkbox(name, isChecked(account), checked => {
            onToggle(account, checked);
        });
        check.disabled = locked;
        item.append(check, element('span', name, 'account-name'));
        return item;
    });
    const grid = element('div', null, 'special-accounts');
    grid.append(...items);
    return {grid, items};
}

function buildAccountsPanel({ariaLabel, accounts, isChecked, locked, onToggle, onToggleAll}) {
    const panel = element('section', null, 'panel');
    panel.setAttribute('aria-label', ariaLabel);

    const toolbar = element('div', null, 'stats-toolbar');
    const allLabel = element('label');
    const allCheck = element('input');
    allCheck.type = 'checkbox';
    allLabel.append(allCheck, '全选账号');
    const countLabel = element('span', '', 'muted');
    toolbar.append(allLabel, countLabel);

    const {grid, items} = buildAccountGrid(accounts, isChecked, locked, onToggle);
    panel.append(toolbar, grid);

    allCheck.onchange = () => {
        const checked = allCheck.checked;
        items.forEach(item => {
            item.querySelector('input').checked = checked;
        });
        onToggleAll(checked);
    };

    function syncCount(count) {
        allCheck.checked = count > 0 && count === accounts.length;
        allCheck.indeterminate = count > 0 && count < accounts.length;
        allCheck.disabled = locked || !accounts.length;
        countLabel.textContent = `已选 ${count} / ${accounts.length} 个账号`;
    }

    return {panel, syncCount};
}

function buildSettingsPanel(title, ...rows) {
    const panel = element('section', null, 'panel special-settings');
    panel.setAttribute('aria-label', title);
    panel.append(...rows);
    return panel;
}

function buildSegmented(options, value, {ariaLabel, disabled, onChange}) {
    const group = element('div', null, 'segmented');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', ariaLabel);
    const buttons = options.map(([val, label]) => {
        const btn = element('button', label, 'seg-btn');
        btn.type = 'button';
        btn.dataset.value = val;
        btn.disabled = disabled;
        btn.setAttribute('aria-pressed', String(val === value));
        btn.onclick = () => {
            if (btn.disabled) return;
            sync(val);
            onChange(val);
        };
        group.append(btn);
        return btn;
    });
    function sync(current) {
        buttons.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.value === current)));
    }
    return {group, sync};
}

function buildUnitInput(input, unit, sizeClass = '') {
    const box = element('div', null, `special-unit-input ${sizeClass}`.trim());
    box.append(input, element('span', unit, 'special-unit'));
    return box;
}

function buildLaunchBar(ctx, {startLabel, onStart}) {
    const {device, busy, busyUi, action, live, launchLocked, onScreenshotMode, onStop} = ctx;
    const bar = element('div', null, `launch-bar${busy ? ' is-busy' : ''}`);
    const paramsWrap = element('div', null, 'launch-params');
    const screenshotSelect = createScreenshotSelect({
        device,
        disabled: busyUi,
        onChange: onScreenshotMode,
    });
    paramsWrap.append(screenshotSelect);
    bar.append(paramsWrap);

    if (busy) {
        const status = element('div', null, 'launch-busy');
        let label = '任务运行中';
        if (live?.status === 'running') {
            label = live.kind === 'scan'
                ? '正在检测账号…'
                : `任务运行中 · ${live.finished} / ${live.total} 账号`;
        }
        const link = element('a', '查看当前运行 →', 'text-link');
        link.href = '#/run';
        status.append(element('i'), element('span', label, 'launch-busy-label'), link);
        bar.append(status);
    }
    const hint = element('span', '', 'launch-hint');
    hint.setAttribute('role', 'alert');
    bar.append(hint);

    const startBtn = element('button', null, 'primary');
    startBtn.type = 'button';
    startBtn.hidden = busy;
    startBtn.disabled = true;
    startBtn.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 4v16l14-8z"/></svg><span></span>';
    startBtn.querySelector('span').textContent = startLabel;
    startBtn.onclick = onStart;

    const stopBtn = element('button', null, 'danger');
    stopBtn.type = 'button';
    stopBtn.hidden = !busy;
    stopBtn.disabled = action;
    stopBtn.innerHTML = '<svg viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2"/></svg><span>立即停止</span>';
    stopBtn.onclick = onStop;

    bar.append(startBtn, stopBtn);
    function syncStart(valid) {
        startBtn.disabled = launchLocked || isTogglingScreenshots() || !valid;
    }
    return {bar, hint, syncStart};
}

function renderCwlMedals(content, ctx) {
    const {accounts, cwlIds, locked, onLaunch} = ctx;

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const {panel, syncCount} = buildAccountsPanel({
        ariaLabel: '查询账号',
        accounts,
        isChecked: account => cwlIds.has(account.id),
        locked,
        onToggle: (account, checked) => {
            if (checked) cwlIds.add(account.id);
            else cwlIds.delete(account.id);
            sync();
        },
        onToggleAll: checked => {
            cwlIds.clear();
            if (checked) accounts.forEach(account => cwlIds.add(account.id));
            sync();
        },
    });

    const launch = buildLaunchBar(ctx, {
        startLabel: '查看联赛奖章',
        onStart: () => onLaunch('cwl-medals', {
            account_ids: accounts.filter(a => cwlIds.has(a.id)).map(a => a.id),
        }),
    });

    function sync() {
        const count = accounts.filter(account => cwlIds.has(account.id)).length;
        syncCount(count);
        launch.syncStart(count > 0);
    }

    content.replaceChildren(panel, launch.bar);
    sync();
}

function renderDonate(content, ctx) {
    const {accounts, device, locked, busy, onLaunch} = ctx;

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const cfg = loadDonateConfig(device.serial);
    const persist = () => saveDonateConfig(device.serial, cfg);

    for (const account of accounts) {
        if (!(account.name in cfg.selected)) cfg.selected[account.name] = Boolean(account.selected);
    }

    const {panel, syncCount} = buildAccountsPanel({
        ariaLabel: '捐兵账号',
        accounts,
        isChecked: account => Boolean(cfg.selected[account.name]),
        locked,
        onToggle: (account, checked) => {
            cfg.selected[account.name] = checked;
            persist();
            sync();
        },
        onToggleAll: checked => {
            accounts.forEach(account => {
                cfg.selected[account.name] = checked;
            });
            persist();
            sync();
        },
    });

    const durationField = element('label', null, 'special-inline-field');
    const durationInput = element('input');
    durationInput.type = 'number';
    durationInput.min = '1';
    durationInput.max = String(MAX_INT);
    durationInput.step = '1';
    durationInput.value = cfg.durationMinutes;
    durationInput.disabled = locked;
    durationInput.setAttribute('aria-label', '单号时长（分钟）');
    durationInput.oninput = () => {
        cfg.durationMinutes = durationInput.value.trim();
        persist();
        sync();
    };
    durationField.append(element('span', '单号时长', 'special-field-label'), buildUnitInput(durationInput, '分钟', 'is-md'));

    const thresholdField = element('label', null, 'special-inline-field');
    const thresholdInput = element('input');
    thresholdInput.type = 'number';
    thresholdInput.min = '1';
    thresholdInput.max = '100';
    thresholdInput.step = '1';
    thresholdInput.placeholder = '关';
    thresholdInput.value = cfg.resourceThreshold;
    thresholdInput.disabled = locked;
    thresholdInput.setAttribute('aria-label', '资源低于此比例进攻');
    thresholdInput.oninput = () => {
        cfg.resourceThreshold = thresholdInput.value.trim();
        persist();
        sync();
    };
    thresholdField.append(
        element('span', '资源低于', 'special-field-label'),
        buildUnitInput(thresholdInput, '%', 'is-sm'),
        element('span', '进攻', 'special-field-label'),
    );

    const row = element('div', null, 'special-inline-row');
    row.append(durationField, thresholdField);
    const settings = buildSettingsPanel('捐兵设置', row);

    const launch = buildLaunchBar(ctx, {
        startLabel: '启动捐兵模式',
        onStart: () => {
            const payload = buildPayload();
            if (payload) onLaunch('donate', payload);
        },
    });

    function buildPayload() {
        const duration = parsePositiveInt(cfg.durationMinutes);
        if (!duration) return null;
        const threshold = parseThreshold(cfg.resourceThreshold);
        if (!threshold.ok) return null;
        const picked = accounts
            .filter(account => cfg.selected[account.name])
            .map(account => ({account_id: account.id, duration_minutes: duration}));
        if (!picked.length) return null;
        return {
            accounts: picked,
            resource_threshold: threshold.value,
            loop_count: null,
        };
    }

    function sync() {
        const count = accounts.filter(account => cfg.selected[account.name]).length;
        syncCount(count);

        const duration = parsePositiveInt(cfg.durationMinutes);
        const threshold = parseThreshold(cfg.resourceThreshold);

        const error = !duration ? '单号时长需为正整数' : threshold.error;
        launch.syncStart(count > 0 && !error);
        launch.hint.textContent = busy || !count ? '' : error || '';
    }

    content.replaceChildren(panel, settings, launch.bar);
    sync();
}

function initAccountDrag(grid, onMove) {
    dragCleanup?.abort();
    const controller = new AbortController();
    dragCleanup = controller;
    const {signal} = controller;
    let drag = null;

    function reset() {
        if (!drag) return;
        drag.ghost?.remove();
        drag.card.classList.remove('is-dragging');
        drag.target?.removeAttribute('data-drop');
        if (grid.hasPointerCapture(drag.id)) grid.releasePointerCapture(drag.id);
        drag = null;
    }

    grid.addEventListener('pointerdown', event => {
        const card = event.target.closest('li[data-position]');
        if (!card || event.button !== 0 || !event.isPrimary) return;
        drag = {card, id: event.pointerId, x: event.clientX, y: event.clientY};
    }, {signal});

    window.addEventListener('pointermove', event => {
        if (!drag || event.pointerId !== drag.id) return;
        const {card, x, y} = drag;
        if (!card.isConnected) return reset();
        const dx = event.clientX - x;
        const dy = event.clientY - y;
        if (!drag.ghost) {
            if (Math.hypot(dx, dy) < 5) return;
            grid.setPointerCapture(drag.id);
            const box = card.getBoundingClientRect();
            const ghost = card.cloneNode(true);
            ghost.classList.add('special-account-ghost');
            ghost.setAttribute('aria-hidden', 'true');
            ghost.inert = true;
            Object.assign(ghost.style, {left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`});
            document.body.append(ghost);
            drag.ghost = ghost;
            card.classList.add('is-dragging');
        }
        drag.ghost.style.transform = `translate(${dx}px, ${dy}px) rotate(-1.5deg)`;
        drag.target?.removeAttribute('data-drop');
        const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('li[data-position]');
        drag.target = target && target !== card && grid.contains(target) ? target : null;
        if (drag.target) {
            drag.target.dataset.drop = Number(target.dataset.position) < Number(card.dataset.position) ? 'before' : 'after';
        }
    }, {signal});

    window.addEventListener('pointerup', event => {
        if (!drag || event.pointerId !== drag.id) return;
        const {card, target, ghost} = drag;
        reset();
        if (!ghost) return;
        if (target) onMove(Number(card.dataset.position), Number(target.dataset.position));
    }, {signal});

    window.addEventListener('pointercancel', reset, {signal});
    window.addEventListener('blur', reset, {signal});
    signal.addEventListener('abort', reset);
}

function renderClanWar(content, ctx) {
    const {accounts, device, locked, busy, onSaveBatch, onLaunch} = ctx;

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const cfg = loadClanWarConfig(device.serial);
    const persist = () => saveClanWarConfig(device.serial, cfg);

    for (const account of accounts) {
        if (!(account.name in cfg.selected)) cfg.selected[account.name] = Boolean(account.selected);
    }

    const byName = new Map(accounts.map(account => [account.name, account]));

    function syncOrder() {
        const selectedNames = accounts.filter(a => cfg.selected[a.name]).map(a => a.name);
        const selectedSet = new Set(selectedNames);
        const kept = (cfg.order || []).filter(name => selectedSet.has(name));
        const keptSet = new Set(kept);
        for (const name of selectedNames) {
            if (!keptSet.has(name)) kept.push(name);
        }
        cfg.order = kept;
    }
    syncOrder();

    function selectedAccounts() {
        if (!cfg.customOrder) return accounts.filter(account => cfg.selected[account.name]);
        return cfg.order.map(name => byName.get(name)).filter(Boolean);
    }

    const {panel, syncCount} = buildAccountsPanel({
        ariaLabel: '部落战账号',
        accounts,
        isChecked: account => Boolean(cfg.selected[account.name]),
        locked,
        onToggle: (account, checked) => {
            cfg.selected[account.name] = checked;
            updateOrder();
        },
        onToggleAll: checked => {
            for (const account of accounts) cfg.selected[account.name] = checked;
            updateOrder();
        },
    });

    const orderToggle = element('label', null, 'special-inline-field special-toggle-field');
    const orderInput = checkbox('执行顺序', cfg.customOrder, checked => {
        cfg.customOrder = checked;
        updateOrder();
    });
    orderInput.disabled = locked;
    const orderSwitch = element('span', null, 'ha-switch');
    orderSwitch.append(orderInput);
    orderToggle.append(element('span', '执行顺序', 'special-field-label'), orderSwitch);

    const orderHint = element('span', '', 'muted');
    const orderRow = element('div', null, 'special-inline-row');
    orderRow.append(orderToggle, orderHint);
    const grid = element('ol', null, 'special-order-list');
    const orderPanel = buildSettingsPanel('执行顺序', orderRow, grid);

    function updateOrder() {
        syncOrder();
        persist();
        renderOrder();
        sync();
    }

    function moveOrderedAccount(from, to) {
        if (locked || !cfg.customOrder || from === to || to < 0 || to >= cfg.order.length) return;
        const [name] = cfg.order.splice(from, 1);
        cfg.order.splice(to, 0, name);
        updateOrder();
        grid.children[to]?.focus({preventScroll: true});
    }

    function renderOrder() {
        grid.hidden = !cfg.customOrder || !cfg.order.length;
        orderHint.textContent = !cfg.customOrder ? '使用默认顺序'
            : !cfg.order.length ? '请先在上方选择账号'
            : locked ? '当前不可调整'
            : cfg.order.length === 1 ? '选中多个账号后可调整顺序'
            : '拖动账号或使用方向键调整顺序';
        grid.replaceChildren();
        if (grid.hidden) return;

        const canDrag = !locked && cfg.order.length > 1;
        cfg.order.forEach((name, index) => {
            const item = element('li');
            if (canDrag) {
                item.tabIndex = 0;
                item.dataset.position = String(index);
                item.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown');
                item.onkeydown = event => {
                    const delta = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1}[event.key];
                    if (!delta) return;
                    event.preventDefault();
                    moveOrderedAccount(index, index + delta);
                };
                item.append(element('span', null, 'ha-grip'));
            }
            const label = element('span', accountName(byName.get(name)), 'account-name');
            label.title = label.textContent;
            item.append(element('span', String(index + 1), 'special-order-badge'), label);
            grid.append(item);
        });
    }

    initAccountDrag(grid, moveOrderedAccount);
    renderOrder();

    const modeSeg = buildSegmented(
        [['fixed', '固定目标'], ['auto', '自动补星']],
        cfg.autoCleanup ? 'auto' : 'fixed',
        {
            ariaLabel: '部落战进攻模式',
            disabled: locked,
            onChange: value => {
                cfg.autoCleanup = value === 'auto';
                persist();
                sync();
            },
        },
    );

    const startField = element('label', null, 'special-inline-field');
    const startInput = element('input');
    startInput.type = 'number';
    startInput.min = '1';
    startInput.max = '50';
    startInput.step = '1';
    startInput.value = cfg.autoStartIndex;
    startInput.disabled = locked;
    startInput.setAttribute('aria-label', '补星起始序号');
    startInput.oninput = () => {
        cfg.autoStartIndex = startInput.value.trim();
        persist();
        sync();
    };
    startField.append(element('span', '补星起始', 'special-field-label'), buildUnitInput(startInput, '号', 'is-sm'));

    function buildTargetField(labelText, indexKey, dirKey) {
        const field = element('div', null, 'special-inline-field');
        const idxInput = element('input');
        idxInput.type = 'number';
        idxInput.min = '1';
        idxInput.max = '50';
        idxInput.step = '1';
        idxInput.placeholder = indexKey === 'target2Index' ? '可选' : '1~50';
        idxInput.value = cfg[indexKey];
        idxInput.disabled = locked;
        idxInput.setAttribute('aria-label', `${labelText}对方序号`);
        idxInput.oninput = () => {
            cfg[indexKey] = idxInput.value.trim();
            persist();
            sync();
        };

        const dirSelect = element('select', null, 'special-dir-select');
        dirSelect.disabled = locked;
        dirSelect.setAttribute('aria-label', `${labelText}下兵位置`);
        for (const dir of CLAN_WAR_DIRECTIONS) {
            dirSelect.append(new Option(dir, dir));
        }
        dirSelect.value = cfg[dirKey];
        dirSelect.onchange = () => {
            cfg[dirKey] = dirSelect.value;
            persist();
            sync();
        };

        field.append(
            element('span', labelText, 'special-field-label'),
            buildUnitInput(idxInput, '号', 'is-sm'),
            dirSelect,
        );
        return field;
    }

    const target1Field = buildTargetField('第 1 次', 'target1Index', 'target1Direction');
    const target2Field = buildTargetField('第 2 次', 'target2Index', 'target2Direction');
    const targetsRow = element('div', null, 'special-inline-row');
    targetsRow.append(modeSeg.group, startField, target1Field, target2Field);

    const armyField = element('div', null, 'special-inline-field');
    const armyBtn = element('button', '配置', 'special-config-btn');
    armyBtn.type = 'button';
    armyBtn.setAttribute('aria-haspopup', 'dialog');
    armyBtn.setAttribute('aria-controls', 'home-army-dialog');
    armyBtn.onclick = () => {
        const targets = selectedAccounts();
        if (!targets.length) return;
        const base = targets[0].home;
        openHomeArmyDialog({
            scopeLabel: targets.length === 1 ? accountName(targets[0]) : `${targets.length} 个已选账号`,
            submitLabel: '保存',
            value: base.deploy_units,
            styles: base.army_styles || [],
            siegePriority: base.siege_priority || [],
            locked,
            onSave: (next, styles, priority) => {
                onSaveBatch?.([{
                    targets,
                    changes: {home: {deploy_units: next, army_styles: styles, siege_priority: priority}},
                }], true, {info: `已更新 ${targets.length} 个账号的家乡/部落战出兵配置`});
            },
        });
    };
    armyField.append(element('span', '流派与出兵', 'special-field-label'), armyBtn);

    const restartField = element('label', null, 'special-inline-field special-toggle-field');
    const restartInput = checkbox('进攻后重进', cfg.restartAfterDeploy, checked => {
        cfg.restartAfterDeploy = checked;
        persist();
        sync();
    });
    restartInput.disabled = locked;
    const restartToggle = element('span', null, 'ha-switch');
    restartToggle.append(restartInput);
    restartField.append(element('span', '进攻后重进', 'special-field-label'), restartToggle);

    const optionsRow = element('div', null, 'special-inline-row');
    optionsRow.append(armyField, restartField);

    const settings = buildSettingsPanel('部落战设置', targetsRow, optionsRow);

    function selectedArmyIssue(targets) {
        for (const account of targets) {
            const issue = armyUnitsIssue(account.home.deploy_units) || armyStylesIssue(account.home.army_styles);
            if (issue) return `${accountName(account)}：${issue}`;
        }
        return '';
    }

    function parseTargets() {
        const start = parseWarIndex(cfg.autoStartIndex);
        if (cfg.autoCleanup && !Number.isInteger(start)) return {ok: false, error: '补星起始序号需为 1~50 的整数'};
        const idx1 = parseWarIndex(cfg.target1Index);
        const idx2 = parseWarIndex(cfg.target2Index);
        if (idx1 === null) return {ok: false, error: '请填写第 1 次进攻的对方序号（1~50）'};
        if (Number.isNaN(idx1)) return {ok: false, error: '第 1 次序号需为 1~50 的整数'};
        if (Number.isNaN(idx2)) return {ok: false, error: '第 2 次序号需为 1~50 的整数或留空'};
        if (idx2 !== null && idx1 === idx2) return {ok: false, error: '两次进攻的对方序号不能相同'};
        const targets = [{index: idx1, direction: cfg.target1Direction}];
        if (idx2 !== null) targets.push({index: idx2, direction: cfg.target2Direction});
        const issue = selectedArmyIssue(selectedAccounts());
        if (issue) return {ok: false, error: issue};
        return {ok: true, targets, start: cfg.autoCleanup ? start : null};
    }

    function buildPayload() {
        const parsed = parseTargets();
        if (!parsed.ok) return null;
        const accountIds = selectedAccounts().map(account => account.id);
        if (!accountIds.length) return null;
        return {
            account_ids: accountIds,
            targets: parsed.targets,
            auto_start_index: parsed.start,
            restart_after_deploy: Boolean(cfg.restartAfterDeploy),
            custom_order: Boolean(cfg.customOrder),
        };
    }

    const launch = buildLaunchBar(ctx, {
        startLabel: '开始部落战',
        onStart: () => {
            const payload = buildPayload();
            if (payload) onLaunch('clan-war', payload);
        },
    });

    function sync() {
        startField.hidden = !cfg.autoCleanup;

        const targets = selectedAccounts();
        const count = targets.length;
        const issue = selectedArmyIssue(targets);
        armyBtn.disabled = locked || !count;
        armyBtn.classList.toggle('has-error', Boolean(issue));

        syncCount(count);
        const parsed = parseTargets();
        launch.syncStart(count > 0 && parsed.ok);
        launch.hint.textContent = busy || !count ? '' : parsed.error || '';
    }

    content.replaceChildren(panel, orderPanel, settings, launch.bar);
    sync();
}

export const SPECIAL_MODES = [
    {
        id: 'cwl-medals',
        label: '联赛奖章',
        render: renderCwlMedals,
    },
    {
        id: 'donate',
        label: '捐兵专用',
        render: renderDonate,
    },
    {
        id: 'clan-war',
        label: '部落战',
        render: renderClanWar,
    },
];

export const DEFAULT_SPECIAL_MODE = SPECIAL_MODES[0].id;

export function resolveSpecialMode(modeId) {
    return SPECIAL_MODES.find(mode => mode.id === modeId) || SPECIAL_MODES[0];
}

export function renderSpecialView(ctx) {
    dragCleanup?.abort();
    dragCleanup = null;
    const mode = resolveSpecialMode(ctx.mode);
    const modes = byId('special-mode');
    const content = byId('special-content');

    if (!modes.childElementCount) {
        for (const item of SPECIAL_MODES) {
            const button = element('button', item.label, 'seg-btn');
            button.type = 'button';
            button.value = item.id;
            modes.append(button);
        }
    }
    for (const button of modes.children) {
        button.setAttribute('aria-pressed', String(button.value === mode.id));
        button.onclick = () => {
            if (button.value !== mode.id) ctx.onSelectMode?.(button.value);
        };
    }

    mode.render(content, ctx);
}
