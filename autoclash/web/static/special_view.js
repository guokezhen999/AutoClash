import {byId, checkbox, element} from './api.js';
import {accountName, accountSubtitle} from './account_names.js';
import {MAX_INT} from './state.js';

const STORAGE_PREFIX = 'autoclash:special:donate:';

const DEFAULT_DONATE_CONFIG = () => ({
    durationMinutes: '30',
    resourceThreshold: '20',
    selected: {},
});

const donateConfigs = new Map();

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
    panel.append('请先在', link, '中检测或添加账号。');
    return panel;
}

function buildAccountGrid(accounts, isChecked, locked, onToggle) {
    const items = accounts.map(account => {
        const item = element('label');
        const check = checkbox(accountName(account), isChecked(account), checked => {
            onToggle(account, checked);
        });
        check.disabled = locked;
        const text = element('span');
        text.append(
            element('span', accountName(account), 'account-name'),
            element('span', accountSubtitle(account), 'account-sub'),
        );
        item.append(check, text);
        return item;
    });
    const grid = element('div', null, 'special-accounts');
    grid.append(...items);
    return {grid, items};
}

function renderHeadActions(headActions, {busy, action, locked, startLabel, onStart, onStop}) {
    if (busy) {
        const link = element('a', '查看当前运行 →', 'text-link');
        link.href = '#/run';
        const stopBtn = element('button', '立即停止', 'danger');
        stopBtn.type = 'button';
        stopBtn.disabled = action;
        stopBtn.onclick = onStop;
        headActions.replaceChildren(link, stopBtn);
        return null;
    }
    const startBtn = element('button', startLabel, 'primary');
    startBtn.type = 'button';
    startBtn.disabled = locked;
    startBtn.onclick = onStart;
    headActions.replaceChildren(startBtn);
    return startBtn;
}

function renderCwlMedals(content, sub, headActions, ctx) {
    const {accounts, cwlIds, locked, busy, action, onLaunch, onStop} = ctx;
    sub.replaceChildren('每个账号查询一次，结果保存在「');
    const statsLink = element('a', '账号统计', 'text-link');
    statsLink.href = '#/statistics';
    sub.append(statsLink, '」。');

    const startBtn = renderHeadActions(headActions, {
        busy,
        action,
        locked: locked || !accounts.length,
        startLabel: '查看联赛奖章',
        onStart: () => onLaunch('cwl-medals', {
            account_ids: accounts.filter(a => cwlIds.has(a.id)).map(a => a.id),
        }),
        onStop,
    });

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const panel = element('section', null, 'panel');
    panel.setAttribute('aria-label', '查询账号');

    const toolbar = element('div', null, 'stats-toolbar');
    const allLabel = element('label');
    const allCheck = element('input');
    allCheck.type = 'checkbox';
    allLabel.append(allCheck, '全选账号');
    const countLabel = element('span', '', 'muted');
    toolbar.append(allLabel, countLabel);

    const {grid, items} = buildAccountGrid(
        accounts,
        account => cwlIds.has(account.id),
        locked,
        (account, checked) => {
            if (checked) cwlIds.add(account.id);
            else cwlIds.delete(account.id);
            sync();
        },
    );

    const foot = element('p', '依次切换账号，读取荣誉商店中的联赛奖章后返回家乡。查询不会购买商品或执行常规任务。', 'table-foot');
    panel.append(toolbar, grid, foot);

    function sync() {
        const count = accounts.filter(account => cwlIds.has(account.id)).length;
        allCheck.checked = count > 0 && count === accounts.length;
        allCheck.indeterminate = count > 0 && count < accounts.length;
        allCheck.disabled = locked || !accounts.length;
        countLabel.textContent = `已选 ${count} / ${accounts.length} 个账号`;
        if (startBtn) startBtn.disabled = locked || !count;
    }

    allCheck.onchange = () => {
        cwlIds.clear();
        accounts.forEach((account, index) => {
            if (allCheck.checked) cwlIds.add(account.id);
            items[index].querySelector('input').checked = allCheck.checked;
        });
        sync();
    };

    content.replaceChildren(panel);
    sync();
}

function renderDonate(content, sub, headActions, ctx) {
    const {accounts, device, locked, busy, action, onLaunch, onStop} = ctx;
    sub.textContent = '常驻捐兵，资源低于阈值时自动进攻补给，到达时长自动切换账号。';

    const startBtn = renderHeadActions(headActions, {
        busy,
        action,
        locked: locked || !accounts.length,
        startLabel: '启动捐兵模式',
        onStart: () => {
            const payload = buildPayload();
            if (payload) onLaunch('donate', payload);
        },
        onStop,
    });

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const cfg = loadDonateConfig(device.serial);
    const persist = () => saveDonateConfig(device.serial, cfg);

    for (const account of accounts) {
        if (!(account.name in cfg.selected)) cfg.selected[account.name] = Boolean(account.selected);
    }

    const panel = element('section', null, 'panel');
    panel.setAttribute('aria-label', '捐兵账号');

    const toolbar = element('div', null, 'stats-toolbar');
    const leftGroup = element('div', null, 'special-toolbar-left');
    const allLabel = element('label');
    const allCheck = element('input');
    allCheck.type = 'checkbox';
    allLabel.append(allCheck, '全选账号');
    const statusLabel = element('span', '', 'muted special-status');
    leftGroup.append(allLabel, statusLabel);

    const paramsGroup = element('div', null, 'special-toolbar-params');

    const durationWrap = element('label', null, 'special-inline-param');
    const durationInput = element('input');
    durationInput.type = 'number';
    durationInput.min = '1';
    durationInput.max = String(MAX_INT);
    durationInput.step = '1';
    durationInput.value = cfg.durationMinutes;
    durationInput.disabled = locked;
    durationInput.setAttribute('aria-label', '单号运行时长（分钟）');
    durationInput.oninput = () => {
        cfg.durationMinutes = durationInput.value.trim();
        persist();
        sync();
    };
    durationWrap.append(element('span', '单号时长'), durationInput, element('span', '分'));

    const thresholdWrap = element('label', null, 'special-inline-param');
    const thresholdInput = element('input');
    thresholdInput.type = 'number';
    thresholdInput.min = '1';
    thresholdInput.max = '100';
    thresholdInput.step = '1';
    thresholdInput.placeholder = '关';
    thresholdInput.value = cfg.resourceThreshold;
    thresholdInput.disabled = locked;
    thresholdInput.setAttribute('aria-label', '资源补给阈值百分比');
    thresholdInput.oninput = () => {
        cfg.resourceThreshold = thresholdInput.value.trim();
        persist();
        sync();
    };
    thresholdWrap.append(element('span', '资源低于'), thresholdInput, element('span', '% 进攻'));

    paramsGroup.append(durationWrap, thresholdWrap);
    toolbar.append(leftGroup, paramsGroup);

    const {grid, items} = buildAccountGrid(
        accounts,
        account => Boolean(cfg.selected[account.name]),
        locked,
        (account, checked) => {
            cfg.selected[account.name] = checked;
            persist();
            sync();
        },
    );

    const foot = element('p', '常驻捐兵页，圣水或黑油低于阈值时自动进攻补给，到达时长自动切换下一账号。', 'table-foot');
    panel.append(toolbar, grid, foot);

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
        allCheck.checked = count > 0 && count === accounts.length;
        allCheck.indeterminate = count > 0 && count < accounts.length;
        allCheck.disabled = locked || !accounts.length;

        const duration = parsePositiveInt(cfg.durationMinutes);
        const threshold = parseThreshold(cfg.resourceThreshold);

        let warn = false;
        let text = `已选 ${count} / ${accounts.length} 个账号`;
        if (count && !duration) {
            text = '单号时长需为正整数';
            warn = true;
        } else if (count && !threshold.ok) {
            text = threshold.error;
            warn = true;
        }
        statusLabel.textContent = text;
        statusLabel.classList.toggle('warn', warn);

        if (startBtn) startBtn.disabled = locked || !buildPayload();
    }

    allCheck.onchange = () => {
        accounts.forEach((account, index) => {
            cfg.selected[account.name] = allCheck.checked;
            items[index].querySelector('input').checked = allCheck.checked;
        });
        persist();
        sync();
    };

    content.replaceChildren(panel);
    sync();
}

function renderComingSoon(content, sub, headActions, _ctx, mode) {
    headActions.replaceChildren();
    sub.textContent = mode.description;
    const panel = element('section', null, 'panel placeholder special-coming-soon');
    panel.append(
        element('strong', `${mode.label} · 即将支持`),
        element('p', '后续将在此接入部落战相关自动化能力。', 'muted'),
    );
    content.replaceChildren(panel);
}

export const SPECIAL_MODES = [
    {
        id: 'cwl-medals',
        label: '联赛奖章',
        description: '批量查看荣誉商店联赛奖章余额',
        render: renderCwlMedals,
    },
    {
        id: 'donate',
        label: '捐兵专用',
        description: '常驻捐兵 · 缺资源自动进攻 · 定时切号',
        render: renderDonate,
    },
    {
        id: 'clan-war',
        label: '部落战',
        description: '部落战辅助与自动进攻（预留扩展）',
        comingSoon: true,
        render: renderComingSoon,
    },
];

export const DEFAULT_SPECIAL_MODE = SPECIAL_MODES[0].id;

export function resolveSpecialMode(modeId) {
    return SPECIAL_MODES.find(mode => mode.id === modeId) || SPECIAL_MODES[0];
}

export function renderSpecialView(ctx) {
    const mode = resolveSpecialMode(ctx.mode);
    const select = byId('special-mode');
    const content = byId('special-content');
    const sub = byId('special-sub');
    const headActions = byId('special-head-actions');

    if (select.options.length !== SPECIAL_MODES.length) {
        select.replaceChildren(...SPECIAL_MODES.map(item => {
            const option = element('option', item.comingSoon ? `${item.label}（即将支持）` : item.label);
            option.value = item.id;
            return option;
        }));
    }
    select.value = mode.id;
    select.onchange = () => ctx.onSelectMode?.(select.value);

    mode.render(content, sub, headActions, ctx, mode);
}
