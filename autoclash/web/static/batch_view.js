import {byId, checkbox, element} from './api.js';
import {accountLabel, accountName} from './account_names.js';
import {setDrawerHeader, showDrawer} from './drawer.js';
import {ACCOUNT_THRESHOLDS, HOME_SWITCH_DEFS, MAX_INT, NUMBERS, RESOURCES, TASKS, TASK_SHORT, WALL_HINT, getField} from './state.js';

const SWITCH_DEFS = [
    {key: 'sell', label: '出售', sub: '魔法物品出售'},
    {key: 'buy', label: '购买', sub: '魔法物品购买'},
    {key: 'capital', label: '都城', sub: '都城突袭进攻'},
    {key: 'home', label: '家乡', sub: '家乡资源搜索进攻'},
    {key: 'selected', label: '参与下次运行', sub: '批量更新账号运行勾选'},
];

let draft = null;
let copySourceId = null;
let targetIds = new Set();
let latestAccounts = [];
let latestContext = null;
let initialized = false;

export function prefillBatchFromAccount(account) {
    copySourceId = account.id;
}

function loadDraft(account) {
    draft = {
        switches: Object.fromEntries([...SWITCH_DEFS, ...HOME_SWITCH_DEFS].map(({key}) => [key, getField(account, key)])),
        numbers: Object.fromEntries(Object.keys(NUMBERS).map(key => {
            const source = ACCOUNT_THRESHOLDS.includes(key) ? account : account.home;
            return [key, String(source[key] ?? '')];
        })),
    };
    setDrawerHeader('批量编辑', `配置来源 · ${accountName(account)}`);
}

function buildPayload() {
    const {selected, sell, buy, capital, home: enabled} = draft.switches;
    const home = {enabled};
    const changes = {selected, sell, buy, capital, home};
    for (const {key} of HOME_SWITCH_DEFS) home[key] = draft.switches[key];
    for (const [key, meta] of Object.entries(NUMBERS)) {
        const target = ACCOUNT_THRESHOLDS.includes(key) ? changes : home;
        const value = draft.numbers[key];
        if (value === '' && !meta.required) {
            target[key] = null;
            continue;
        }
        const parsed = Number(value);
        const max = meta.max ?? MAX_INT;
        if (value === '' || !Number.isInteger(parsed) || parsed < meta.min || parsed > max) {
            return {error: `${meta.label}需为 ${meta.min} ~ ${max} 的整数`};
        }
        target[key] = parsed;
    }
    return {changes};
}

function updatePreview() {
    const count = targetIds.size;
    const total = latestAccounts.length;
    const locked = latestContext?.locked ?? true;

    byId('batch-target-count').textContent = `已选 ${count} / ${total}`;
    byId('batch-sel-all').disabled = !total;
    byId('batch-sel-all').setAttribute('aria-pressed', String(total > 0 && count === total));
    byId('batch-sel-invert').disabled = !total;
    byId('batch-sel-none').disabled = !count;
    byId('batch-sel-sync').disabled = !total;

    const {error} = buildPayload();
    const preview = byId('batch-preview');
    const applyBtn = byId('batch-apply');
    preview.textContent = error || (count ? '将覆盖运行勾选、任务开关、满仓跳过、都城捐币和进攻配置。' : '请先勾选目标账号。');
    applyBtn.textContent = count ? `应用到 ${count} 个账号` : '应用到已选账号';
    applyBtn.disabled = locked || !count || Boolean(error);
}

function makeSegmented({key, label}, locked) {
    const wrap = element('div', null, 'segmented');
    wrap.setAttribute('role', 'group');
    wrap.setAttribute('aria-label', label);
    const options = key === 'selected' ? ['选中', '取消'] : ['开启', '关闭'];
    for (const [index, text] of options.entries()) {
        const value = index === 0;
        const btn = element('button', text, value ? 'seg-btn' : 'seg-btn seg-off');
        btn.type = 'button';
        btn.disabled = locked;
        btn.setAttribute('aria-pressed', String(draft.switches[key] === value));
        btn.onclick = () => {
            draft.switches[key] = value;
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
        const input = checkbox(`选择批量目标 ${accountName(account)}`, checked, value => {
            if (value) targetIds.add(account.id);
            else targetIds.delete(account.id);
            item.classList.toggle('checked', value);
            updatePreview();
        });

        const info = element('span', null, 'target-info');
        const nameLine = element('span', null, 'target-name-line');
        nameLine.append(accountLabel(account.name, account.village, 'target-name'));
        const meta = element('span', null, 'target-meta');
        const hall = account.town_hall ? `${account.town_hall}本` : '未知';
        meta.append(element('span', hall, 'mini-tag'));
        if (account.selected) meta.append(element('span', '运行', 'mini-tag on'));
        for (const [key, short] of Object.entries(TASK_SHORT)) {
            if (getField(account, key)) meta.append(element('span', short, 'mini-tag on'));
        }
        nameLine.append(meta);
        info.append(nameLine);
        item.append(input, info);
        list.append(item);
    }
}

function makeSwitchList(definitions, locked) {
    const switchList = element('div', null, 'switch-stack');
    for (const def of definitions) {
        const row = element('div', null, 'switch-row');
        const labelWrap = element('div');
        labelWrap.append(
            element('span', def.label, 'switch-row-label'),
            element('span', def.sub, 'switch-row-sub'),
        );
        row.append(labelWrap, makeSegmented(def, locked));
        switchList.append(row);
    }
    return switchList;
}

function makeNumberGrid(keys, locked) {
    const grid = element('div', null, keys.length === 3 ? 'field-grid field-grid-3' : 'field-grid');
    for (const key of keys) {
        const meta = NUMBERS[key];
        const box = element('div', null, 'field-box');
        const label = element('label', meta.label, 'field-label');
        const input = element('input');
        input.type = 'number';
        input.min = meta.min;
        input.max = meta.max ?? MAX_INT;
        input.step = 1;
        input.required = meta.required;
        if (!meta.required) input.placeholder = meta.placeholder ?? '不限';
        input.disabled = locked;
        input.value = draft.numbers[key];
        input.oninput = () => {
            draft.numbers[key] = input.value;
            updatePreview();
        };
        label.append(input);
        box.append(label);
        if (meta.hint) box.append(element('small', meta.hint, 'muted'));
        grid.append(box);
    }
    return grid;
}

function renderFormSections(locked) {
    const container = byId('batch-sections');
    container.replaceChildren();

    // Card 1: Task switches
    const taskCard = element('section', null, 'form-card');
    const taskHead = element('div', null, 'card-head');
    const taskHeadText = element('div', null, 'card-head-text');
    taskHeadText.append(
        element('h3', '任务开关'),
        element('p', '四项全开或全关不影响运行勾选。', 'muted'),
    );
    const taskActions = element('div', null, 'card-actions');
    const setAllTasks = val => {
        for (const key of Object.keys(TASKS)) draft.switches[key] = val;
        renderFormSections(locked);
        updatePreview();
    };
    const btnAllOn = element('button', '四项全开', 'mini-btn');
    btnAllOn.type = 'button';
    btnAllOn.disabled = locked;
    btnAllOn.onclick = () => setAllTasks(true);
    const btnAllOff = element('button', '四项全关', 'mini-btn');
    btnAllOff.type = 'button';
    btnAllOff.disabled = locked;
    btnAllOff.onclick = () => setAllTasks(false);
    taskActions.append(btnAllOn, btnAllOff);
    taskHead.append(taskHeadText, taskActions);

    const switchList = makeSwitchList(SWITCH_DEFS, locked);
    taskCard.append(taskHead, switchList, makeNumberGrid(ACCOUNT_THRESHOLDS, locked));

    // Card 2: Home attack strategy
    const strategyCard = element('section', null, 'form-card');
    const strategyHead = element('div', null, 'card-head');
    const strategyHeadText = element('div', null, 'card-head-text');
    strategyHeadText.append(
        element('h3', '家乡进攻策略'),
        element('p', '开启「进攻后重进」后，每个账号只进攻 1 场。', 'muted'),
    );
    strategyHead.append(strategyHeadText);

    const strategyGrid = makeNumberGrid(['battles', 'max_skips', 'wall_threshold', 'wall_spend_percent'], locked);
    const homeSwitches = makeSwitchList(HOME_SWITCH_DEFS, locked);
    strategyCard.append(strategyHead, strategyGrid, element('p', WALL_HINT, 'muted'), homeSwitches);

    // Card 3: Home resource thresholds
    const resCard = element('section', null, 'form-card');
    const resHead = element('div', null, 'card-head');
    const resHeadText = element('div', null, 'card-head-text');
    resHeadText.append(
        element('h3', '家乡资源门槛'),
        element('p', '留空会清除对应门槛，填 0 表示零门槛。搜敌时按战利品倍数计算。', 'muted'),
    );
    resHead.append(resHeadText);

    resCard.append(resHead, makeNumberGrid(RESOURCES, locked));

    container.append(taskCard, strategyCard, resCard);
}

function initBatchView() {
    if (initialized) return;
    initialized = true;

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
        loadDraft(latestAccounts[0]);
        renderFormSections(latestContext?.locked ?? true);
        updatePreview();
    };

    byId('batch-form').onsubmit = event => {
        event.preventDefault();
        if (!latestContext || latestContext.locked) return;
        const targets = latestAccounts.filter(account => targetIds.has(account.id));
        if (!targets.length) return;
        const {changes, error} = buildPayload();
        if (error) return;
        latestContext.onSaveBatch(
            [{targets, changes}],
            true,
            {info: `已将批量配置应用到 ${targets.length} 个账号。`},
        );
    };
}

export function renderBatchDrawer(accounts, context) {
    initBatchView();
    latestAccounts = accounts;
    latestContext = context;

    if (!accounts.length) return false;
    if (showDrawer('batch')) {
        const source = accounts.find(account => account.id === copySourceId);
        copySourceId = null;
        loadDraft(source || accounts[0]);
        let targets = accounts.filter(account => account.selected);
        if (source && !targets.length) targets = accounts.filter(account => account !== source);
        targetIds = new Set(targets.map(account => account.id));
    }
    renderTargets(accounts);
    renderFormSections(context.locked);
    byId('batch-reset').disabled = context.locked;
    updatePreview();
    return true;
}
