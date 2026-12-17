import {byId, checkbox, element} from './api.js';
import {MAX_INT, NUMBERS, RESOURCES, TASKS, TASK_SHORT, getField, homeChips} from './state.js';

const SWITCH_DEFS = [
    {key: 'sell', label: '出售', sub: '魔法物品出售', group: 'tasks'},
    {key: 'buy', label: '购买', sub: '魔法物品购买', group: 'tasks'},
    {key: 'capital', label: '都城', sub: '都城突袭进攻', group: 'tasks'},
    {key: 'home', label: '家乡', sub: '家乡资源搜索进攻', group: 'tasks'},
    {key: 'selected', label: '参与本轮运行', sub: '同时批量更新账号运行勾选', group: 'tasks'},
];

const HOME_SWITCH_DEFS = [
    {key: 'event_rewards', label: '自动领取活动奖励', sub: '家乡进攻结束后检查领取'},
    {key: 'restart_after_deploy', label: '进攻后重进', sub: '下完兵、法术与英雄技能后重启游戏（开启时单号仅进攻 1 场）'},
];

const SEG_OPTIONS = [
    {value: '', label: '不修改', cls: 'seg-keep'},
    {value: 'on', label: '开启', cls: 'seg-on'},
    {value: 'off', label: '关闭', cls: 'seg-off'},
];

const SELECT_SEG_OPTIONS = [
    {value: '', label: '不修改', cls: 'seg-keep'},
    {value: 'on', label: '选中', cls: 'seg-on'},
    {value: 'off', label: '取消', cls: 'seg-off'},
];

function emptyDraft() {
    return {
        switches: {
            selected: '', sell: '', buy: '', capital: '', home: '',
            event_rewards: '', restart_after_deploy: '',
        },
        numbers: {battles: '', max_skips: '', gold: '', elixir: '', dark_elixir: ''},
        clears: {gold: false, elixir: false, dark_elixir: false},
    };
}

let draft = emptyDraft();
let targetIds = new Set();
let syncedDeviceSerial = null;
let latestAccounts = [];
let latestContext = null;
let initialized = false;

export function resetBatchForDevice(serial, accounts) {
    if (syncedDeviceSerial !== serial) {
        syncedDeviceSerial = serial;
        draft = emptyDraft();
        targetIds = new Set(accounts.filter(account => account.selected).map(account => account.id));
    } else {
        const valid = new Set(accounts.map(account => account.id));
        targetIds = new Set([...targetIds].filter(id => valid.has(id)));
    }
}

export function prefillBatchFromAccount(account, accounts) {
    draft = emptyDraft();
    draft.switches.sell = account.sell ? 'on' : 'off';
    draft.switches.buy = account.buy ? 'on' : 'off';
    draft.switches.capital = account.capital ? 'on' : 'off';
    draft.switches.home = account.home.enabled ? 'on' : 'off';
    draft.switches.event_rewards = account.home.event_rewards ? 'on' : 'off';
    draft.switches.restart_after_deploy = account.home.restart_after_deploy ? 'on' : 'off';
    draft.numbers.battles = String(account.home.battles);
    draft.numbers.max_skips = String(account.home.max_skips);
    for (const key of RESOURCES) {
        if (account.home[key] == null) {
            draft.numbers[key] = '';
            draft.clears[key] = true;
        } else {
            draft.numbers[key] = String(account.home[key]);
            draft.clears[key] = false;
        }
    }
    if (!targetIds.size) {
        const selected = accounts.filter(item => item.selected && item.id !== account.id);
        targetIds = new Set((selected.length ? selected : accounts.filter(item => item.id !== account.id)).map(item => item.id));
    }
}

function buildPayload() {
    const changes = {};
    const home = {};
    const summary = [];

    for (const def of [...SWITCH_DEFS, ...HOME_SWITCH_DEFS]) {
        const val = draft.switches[def.key];
        if (!val) continue;
        const boolVal = val === 'on';
        if (def.key === 'home') home.enabled = boolVal;
        else if (def.key === 'event_rewards') home.event_rewards = boolVal;
        else if (def.key === 'restart_after_deploy') home.restart_after_deploy = boolVal;
        else changes[def.key] = boolVal;
        const word = def.key === 'selected' ? (boolVal ? '选中' : '取消选中') : (boolVal ? '开启' : '关闭');
        summary.push(`${def.label} → ${word}`);
    }

    for (const [key, meta] of Object.entries(NUMBERS)) {
        if (RESOURCES.includes(key) && draft.clears[key]) {
            home[key] = null;
            summary.push(`${meta.label} → 清空`);
        } else if (draft.numbers[key] !== '') {
            const parsed = Number(draft.numbers[key]);
            if (!Number.isInteger(parsed) || parsed < meta.min || parsed > MAX_INT) {
                return {error: `${meta.label} 需为 ${meta.min} ~ ${MAX_INT} 的整数`};
            }
            home[key] = parsed;
            summary.push(`${meta.label} → ${parsed}`);
        }
    }

    if (Object.keys(home).length) changes.home = home;
    return {changes, summary};
}

function updatePreview() {
    const targets = latestAccounts.filter(account => targetIds.has(account.id));
    const count = targets.length;
    const total = latestAccounts.length;
    const locked = latestContext?.locked ?? true;

    byId('batch-target-count').textContent = `已选 ${count} / ${total}`;
    byId('batch-sel-all').disabled = !total;
    byId('batch-sel-all').setAttribute('aria-pressed', String(total > 0 && count === total));
    byId('batch-sel-invert').disabled = !total;
    byId('batch-sel-none').disabled = !count;
    byId('batch-sel-sync').disabled = !total;

    const {changes, summary, error} = buildPayload();
    const preview = byId('batch-preview');
    const applyBtn = byId('batch-apply');

    if (error) {
        preview.textContent = error;
        applyBtn.disabled = true;
        applyBtn.textContent = `应用到 ${count} 个账号`;
        return;
    }

    if (!summary.length) {
        preview.textContent = '尚未修改任何字段（保持「不修改」或留空的项目不会被改动）';
    } else if (!count) {
        preview.textContent = `已配置 ${summary.length} 项变更（${summary.join('，')}），请在左侧勾选目标账号`;
    } else {
        preview.textContent = `即将更新 ${count} 个账号：${summary.join('，')}`;
    }

    applyBtn.textContent = count ? `应用到 ${count} 个账号` : '请先选择目标账号';
    applyBtn.disabled = locked || !count || !Object.keys(changes).length;
}

function makeSegmented(key, options, locked) {
    const wrap = element('div', null, 'segmented');
    wrap.setAttribute('role', 'group');
    for (const opt of options) {
        const btn = element('button', opt.label, `seg-btn ${opt.cls}`);
        btn.type = 'button';
        btn.disabled = locked;
        btn.setAttribute('aria-pressed', String(draft.switches[key] === opt.value));
        btn.onclick = () => {
            draft.switches[key] = opt.value;
            for (const sibling of wrap.children) {
                sibling.setAttribute('aria-pressed', String(sibling === btn));
            }
            updatePreview();
        };
        wrap.append(btn);
    }
    return wrap;
}

function renderTargets(accounts) {
    const list = byId('batch-targets');
    list.replaceChildren();
    for (const account of accounts) {
        const checked = targetIds.has(account.id);
        const item = element('label', null, `target-item${checked ? ' checked' : ''}`);
        const input = checkbox(`选择批量目标 ${account.name}`, checked, value => {
            if (value) targetIds.add(account.id);
            else targetIds.delete(account.id);
            item.classList.toggle('checked', value);
            updatePreview();
        });

        const info = element('span', null, 'target-info');
        const nameLine = element('span', null, 'target-name-line');
        nameLine.append(element('span', account.name, 'target-name'));
        if (account.selected) {
            nameLine.append(element('span', '运行中勾选', 'mini-tag on'));
        }
        const meta = element('span', null, 'target-meta');
        const hall = account.town_hall ? `${account.town_hall}本` : '未知本';
        meta.append(element('span', hall, 'mini-tag'));
        for (const [key, short] of Object.entries(TASK_SHORT)) {
            if (getField(account, key)) meta.append(element('span', short, 'mini-tag on'));
        }
        for (const chip of homeChips(account.home).slice(0, 2)) {
            meta.append(element('span', chip.text, 'mini-tag'));
        }
        info.append(nameLine, meta);
        item.append(input, info);
        list.append(item);
    }
}

function renderFormSections(locked) {
    const container = byId('batch-sections');
    container.replaceChildren();

    // Card 1: Task switches
    const taskCard = element('section', null, 'panel form-card');
    const taskHead = element('div', null, 'card-head');
    const taskHeadText = element('div', null, 'card-head-text');
    taskHeadText.append(
        element('h3', '任务开关批量设置'),
        element('p', '选择「开启」或「关闭」以统一覆盖目标账号；保持「不修改」则维持原样。', 'muted'),
    );
    const taskActions = element('div', null, 'card-actions');
    const setAllTasks = val => {
        for (const key of Object.keys(TASKS)) draft.switches[key] = val;
        renderFormSections(locked);
        updatePreview();
    };
    const btnAllOn = element('button', '四项任务全开', 'mini-btn');
    btnAllOn.type = 'button';
    btnAllOn.disabled = locked;
    btnAllOn.onclick = () => setAllTasks('on');
    const btnAllOff = element('button', '四项任务全关', 'mini-btn');
    btnAllOff.type = 'button';
    btnAllOff.disabled = locked;
    btnAllOff.onclick = () => setAllTasks('off');
    const btnAllKeep = element('button', '重置不修改', 'mini-btn ghost');
    btnAllKeep.type = 'button';
    btnAllKeep.disabled = locked;
    btnAllKeep.onclick = () => {
        for (const def of SWITCH_DEFS) draft.switches[def.key] = '';
        renderFormSections(locked);
        updatePreview();
    };
    taskActions.append(btnAllOn, btnAllOff, btnAllKeep);
    taskHead.append(taskHeadText, taskActions);

    const switchGrid = element('div', null, 'switch-grid');
    for (const def of SWITCH_DEFS) {
        const row = element('div', null, 'switch-row');
        const labelWrap = element('div');
        labelWrap.append(
            element('span', def.label, 'switch-row-label'),
            element('span', def.sub, 'switch-row-sub'),
        );
        const options = def.key === 'selected' ? SELECT_SEG_OPTIONS : SEG_OPTIONS;
        row.append(labelWrap, makeSegmented(def.key, options, locked));
        switchGrid.append(row);
    }
    taskCard.append(taskHead, switchGrid);

    // Card 2: Home attack strategy
    const strategyCard = element('section', null, 'panel form-card');
    const strategyHead = element('div', null, 'card-head');
    const strategyHeadText = element('div', null, 'card-head-text');
    strategyHeadText.append(
        element('h3', '家乡进攻策略'),
        element('p', '留空表示不修改目标账号当前的场数或换人上限。', 'muted'),
    );
    strategyHead.append(strategyHeadText);

    const strategyGrid = element('div', null, 'field-grid');
    for (const key of ['battles', 'max_skips']) {
        const meta = NUMBERS[key];
        const box = element('div', null, 'field-box');
        const label = element('label', meta.label, 'field-label');
        const input = element('input');
        input.type = 'number';
        input.min = meta.min;
        input.max = MAX_INT;
        input.step = 1;
        input.placeholder = '不修改';
        input.disabled = locked;
        input.value = draft.numbers[key];
        input.oninput = () => {
            draft.numbers[key] = input.value;
            updatePreview();
        };
        label.append(input);
        box.append(label, element('small', meta.hint, 'muted'));
        strategyGrid.append(box);
    }

    for (const def of HOME_SWITCH_DEFS) {
        const box = element('div', null, 'field-box');
        const label = element('span', def.label, 'field-label');
        box.append(label, makeSegmented(def.key, SEG_OPTIONS, locked), element('small', def.sub, 'muted'));
        strategyGrid.append(box);
    }
    strategyCard.append(strategyHead, strategyGrid);

    // Card 3: Home resource thresholds
    const resCard = element('section', null, 'panel form-card');
    const resHead = element('div', null, 'card-head');
    const resHeadText = element('div', null, 'card-head-text');
    resHeadText.append(
        element('h3', '家乡资源门槛'),
        element('p', '填写数值以统一覆盖门槛；勾选「清空门槛」会将对应资源门槛重置为不限。', 'muted'),
    );
    resHead.append(resHeadText);

    const resGrid = element('div', null, 'field-grid');
    for (const key of RESOURCES) {
        const meta = NUMBERS[key];
        const box = element('div', null, 'field-box');
        const label = element('label', meta.label, 'field-label');
        const input = element('input');
        input.type = 'number';
        input.min = meta.min;
        input.max = MAX_INT;
        input.step = 1;
        input.placeholder = draft.clears[key] ? '将清空门槛' : '不修改';
        input.disabled = locked || draft.clears[key];
        input.value = draft.clears[key] ? '' : draft.numbers[key];
        input.oninput = () => {
            draft.numbers[key] = input.value;
            updatePreview();
        };
        label.append(input);

        const clearLabel = element('label', null, 'clear-check');
        const clearInput = checkbox(`清空${meta.label}`, draft.clears[key], checked => {
            draft.clears[key] = checked;
            if (checked) {
                draft.numbers[key] = '';
                input.value = '';
            }
            input.disabled = locked || checked;
            input.placeholder = checked ? '将清空门槛' : '不修改';
            updatePreview();
        });
        clearInput.disabled = locked;
        clearLabel.append(clearInput, '清空该项门槛');

        box.append(label, clearLabel);
        resGrid.append(box);
    }
    resCard.append(resHead, resGrid);

    container.append(taskCard, strategyCard, resCard);
}

export function initBatchView() {
    if (initialized) return;
    initialized = true;

    byId('batch-back').onclick = () => latestContext?.onBack();

    byId('batch-sel-all').onclick = () => {
        const allChecked = latestAccounts.length > 0 && latestAccounts.every(a => targetIds.has(a.id));
        if (allChecked) targetIds.clear();
        else targetIds = new Set(latestAccounts.map(a => a.id));
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-sel-invert').onclick = () => {
        const next = new Set();
        for (const account of latestAccounts) {
            if (!targetIds.has(account.id)) next.add(account.id);
        }
        targetIds = next;
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-sel-none').onclick = () => {
        targetIds.clear();
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-sel-sync').onclick = () => {
        targetIds = new Set(latestAccounts.filter(a => a.selected).map(a => a.id));
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-reset').onclick = () => {
        draft = emptyDraft();
        renderFormSections(latestContext?.locked ?? true);
        updatePreview();
    };

    byId('batch-form').onsubmit = event => {
        event.preventDefault();
        if (!latestContext || latestContext.locked) return;
        const targets = latestAccounts.filter(account => targetIds.has(account.id));
        if (!targets.length) return;
        const {changes, summary, error} = buildPayload();
        if (error || !Object.keys(changes).length) return;
        latestContext.onSaveBatch(
            [{targets, changes}],
            true,
            {info: `已将批量配置应用到 ${targets.length} 个账号（${summary.join('，')}）`},
        );
    };
}

export function renderBatchView(accounts, context) {
    initBatchView();
    latestAccounts = accounts;
    latestContext = context;

    const empty = byId('batch-empty');
    const body = byId('batch-body');
    if (!accounts.length) {
        empty.hidden = false;
        body.hidden = true;
        empty.textContent = context.emptyMessage;
        return;
    }

    empty.hidden = true;
    body.hidden = false;
    renderTargets(accounts);
    renderFormSections(context.locked);
    byId('batch-reset').disabled = context.locked;
    updatePreview();
}
