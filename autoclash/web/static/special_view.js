import {byId, checkbox, element} from './api.js';
import {accountName, accountSubtitle} from './account_names.js';
import {MAX_INT} from './state.js';

const STORAGE_PREFIX = 'autoclash:special:donate:';
const CLAN_WAR_STORAGE_PREFIX = 'autoclash:special:clan-war:';
const CLAN_WAR_DIRECTIONS = ['上', '下', '左', '右', '左上', '右上', '左下', '右下'];

const DEFAULT_DONATE_CONFIG = () => ({
    durationMinutes: '30',
    resourceThreshold: '20',
    selected: {},
});

const DEFAULT_CLAN_WAR_CONFIG = () => ({
    target1Index: '1',
    target1Direction: '左上',
    target2Index: '2',
    target2Direction: '右下',
    selected: {},
});

const donateConfigs = new Map();
const clanWarConfigs = new Map();

function loadClanWarConfig(serial) {
    if (clanWarConfigs.has(serial)) return clanWarConfigs.get(serial);
    const cfg = DEFAULT_CLAN_WAR_CONFIG();
    try {
        const raw = localStorage.getItem(CLAN_WAR_STORAGE_PREFIX + serial);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object') {
                if (parsed.target1Index != null) cfg.target1Index = String(parsed.target1Index);
                if (CLAN_WAR_DIRECTIONS.includes(parsed.target1Direction)) cfg.target1Direction = parsed.target1Direction;
                if (parsed.target2Index != null) cfg.target2Index = String(parsed.target2Index);
                if (CLAN_WAR_DIRECTIONS.includes(parsed.target2Direction)) cfg.target2Direction = parsed.target2Direction;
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

function buildAccountsPanel({ariaLabel, accounts, isChecked, locked, footText, onToggle, onToggleAll}) {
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
    const foot = element('p', footText, 'table-foot');
    panel.append(toolbar, grid, foot);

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

function buildLaunchBar({busy, action, live, locked, startLabel, params = [], onStart, onStop}) {
    const bar = element('div', null, `launch-bar${busy ? ' is-busy' : ''}`);
    if (params.length) {
        const paramsWrap = element('div', null, 'launch-params');
        paramsWrap.append(...params);
        bar.append(paramsWrap);
    }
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
        status.append(element('i'), element('span', label), link);
        bar.append(status);
    }
    const hint = element('span', '', 'launch-hint');
    bar.append(hint);

    const startBtn = element('button', null, 'primary');
    startBtn.type = 'button';
    startBtn.hidden = busy;
    startBtn.disabled = locked;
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
    return {bar, hint, startBtn};
}

function renderCwlMedals(content, sub, ctx) {
    const {accounts, cwlIds, locked, busy, action, live, onLaunch, onStop} = ctx;
    sub.replaceChildren('每个账号查询一次，结果保存在「');
    const statsLink = element('a', '账号统计', 'text-link');
    statsLink.href = '#/statistics';
    sub.append(statsLink, '」。');

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const {panel, syncCount} = buildAccountsPanel({
        ariaLabel: '查询账号',
        accounts,
        isChecked: account => cwlIds.has(account.id),
        locked,
        footText: '依次切换账号，读取荣誉商店中的联赛奖章后返回家乡。查询不会购买商品或执行常规任务。',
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

    const launch = buildLaunchBar({
        busy,
        action,
        live,
        locked,
        startLabel: '查看联赛奖章',
        onStart: () => onLaunch('cwl-medals', {
            account_ids: accounts.filter(a => cwlIds.has(a.id)).map(a => a.id),
        }),
        onStop,
    });

    function sync() {
        const count = accounts.filter(account => cwlIds.has(account.id)).length;
        syncCount(count);
        launch.startBtn.disabled = locked || !count;
        if (!busy) {
            launch.hint.textContent = count ? `将查询 ${count} 个账号` : '请至少选择一个账号';
            launch.hint.classList.toggle('warn', !count);
        }
    }

    content.replaceChildren(panel, launch.bar);
    sync();
}

function renderDonate(content, sub, ctx) {
    const {accounts, device, locked, busy, action, live, onLaunch, onStop} = ctx;
    sub.textContent = '常驻捐兵，资源低于阈值时自动进攻补给，到达时长自动切换账号。';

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
        footText: '常驻捐兵页，圣水或黑油低于阈值时自动进攻补给，到达时长自动切换下一账号。',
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

    const durationParam = element('label', null, 'param');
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
    durationParam.append(element('span', '单号时长'), durationInput, element('span', '分'));

    const thresholdParam = element('label', null, 'param');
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
    thresholdParam.append(element('span', '资源低于'), thresholdInput, element('span', '% 进攻'));

    const launch = buildLaunchBar({
        busy,
        action,
        live,
        locked,
        startLabel: '启动捐兵模式',
        params: [durationParam, thresholdParam],
        onStart: () => {
            const payload = buildPayload();
            if (payload) onLaunch('donate', payload);
        },
        onStop,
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
        thresholdParam.classList.toggle('is-on', threshold.ok && threshold.value != null);

        const valid = Boolean(buildPayload());
        launch.startBtn.disabled = locked || !valid;
        if (!busy) {
            let warn = false;
            let text = `将运行 ${count} 个账号`;
            if (!count) {
                text = '请至少选择一个账号';
                warn = true;
            } else if (!duration) {
                text = '单号时长需为正整数';
                warn = true;
            } else if (!threshold.ok) {
                text = threshold.error;
                warn = true;
            }
            launch.hint.textContent = text;
            launch.hint.classList.toggle('warn', warn);
        }
    }

    content.replaceChildren(panel, launch.bar);
    sync();
}

function renderClanWar(content, sub, ctx) {
    const {accounts, device, locked, busy, action, live, onLaunch, onStop} = ctx;
    sub.textContent = '指定对方 2 个进攻序号与各自下兵位置，出现 1 星后自动结束战斗并继续下一次进攻。';

    if (!accounts.length) {
        content.replaceChildren(buildEmptyPanel());
        return;
    }

    const cfg = loadClanWarConfig(device.serial);
    const persist = () => saveClanWarConfig(device.serial, cfg);

    for (const account of accounts) {
        if (!(account.name in cfg.selected)) cfg.selected[account.name] = Boolean(account.selected);
    }

    const {panel, syncCount} = buildAccountsPanel({
        ariaLabel: '部落战账号',
        accounts,
        isChecked: account => Boolean(cfg.selected[account.name]),
        locked,
        footText: '依次切换所选账号，从家乡进入部落战并按设定序号与方向进攻（使用各账号家乡配置中的出兵设置），1 星后退出并返回家乡。',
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

    function buildTargetParam(labelText, indexKey, dirKey) {
        const wrap = element('label', null, 'param');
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

        const dirSelect = element('select');
        dirSelect.disabled = locked;
        dirSelect.setAttribute('aria-label', `${labelText}下兵位置`);
        for (const dir of CLAN_WAR_DIRECTIONS) {
            const opt = element('option', dir);
            opt.value = dir;
            dirSelect.append(opt);
        }
        dirSelect.value = cfg[dirKey];
        dirSelect.onchange = () => {
            cfg[dirKey] = dirSelect.value;
            persist();
            sync();
        };

        wrap.append(element('span', labelText), idxInput, element('span', '号'), dirSelect);
        return wrap;
    }

    const target1Param = buildTargetParam('第1次', 'target1Index', 'target1Direction');
    const target2Param = buildTargetParam('第2次', 'target2Index', 'target2Direction');

    function parseTargets() {
        const idx1 = parseWarIndex(cfg.target1Index);
        const idx2 = parseWarIndex(cfg.target2Index);
        if (idx1 === null) return {ok: false, error: '请填写第 1 次进攻的对方序号（1~50）'};
        if (Number.isNaN(idx1)) return {ok: false, error: '第 1 次序号需为 1~50 的整数'};
        if (Number.isNaN(idx2)) return {ok: false, error: '第 2 次序号需为 1~50 的整数或留空'};
        if (idx2 !== null && idx1 === idx2) return {ok: false, error: '两次进攻的对方序号不能相同'};
        const targets = [{index: idx1, direction: cfg.target1Direction}];
        if (idx2 !== null) targets.push({index: idx2, direction: cfg.target2Direction});
        return {ok: true, targets};
    }

    function buildPayload() {
        const parsed = parseTargets();
        if (!parsed.ok) return null;
        const accountIds = accounts
            .filter(account => cfg.selected[account.name])
            .map(account => account.id);
        if (!accountIds.length) return null;
        return {account_ids: accountIds, targets: parsed.targets};
    }

    const launch = buildLaunchBar({
        busy,
        action,
        live,
        locked,
        startLabel: '开始部落战',
        params: [target1Param, target2Param],
        onStart: () => {
            const payload = buildPayload();
            if (payload) onLaunch('clan-war', payload);
        },
        onStop,
    });

    function sync() {
        const count = accounts.filter(account => cfg.selected[account.name]).length;
        syncCount(count);
        const parsed = parseTargets();
        const valid = Boolean(count && parsed.ok);
        launch.startBtn.disabled = locked || !valid;
        if (!busy) {
            let warn = false;
            let text = '';
            if (!count) {
                text = '请至少选择一个账号';
                warn = true;
            } else if (!parsed.ok) {
                text = parsed.error;
                warn = true;
            } else {
                const desc = parsed.targets.map(t => `${t.index}号(${t.direction})`).join('、');
                text = `将执行 ${count} 个账号 · 目标 ${desc}`;
            }
            launch.hint.textContent = text;
            launch.hint.classList.toggle('warn', warn);
        }
    }

    content.replaceChildren(panel, launch.bar);
    sync();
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
        description: '指定对方 2 个序号与下兵方向自动进攻，1 星结束',
        render: renderClanWar,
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

    if (select.options.length !== SPECIAL_MODES.length) {
        select.replaceChildren(...SPECIAL_MODES.map(item => {
            const option = element('option', item.comingSoon ? `${item.label}（即将支持）` : item.label);
            option.value = item.id;
            return option;
        }));
    }
    select.value = mode.id;
    select.onchange = () => ctx.onSelectMode?.(select.value);

    mode.render(content, sub, ctx, mode);
}
