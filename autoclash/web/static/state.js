import {accountName} from './account_names.js';

export const TASKS = {sell: '出售', buy: '购买', capital: '都城', home: '家乡'};
export const TASK_LABELS = {
    ...TASKS,
    clan_games: '部落竞赛',
    clan_war: '部落战',
    cwl_medals: '联赛奖章',
    donate: '捐兵专用',
    scan: '检测账号',
    account: '识别账号',
    switch: '切换账号',
};
export const RUN_STATES = {
    running: '运行中',
    done: '完成',
    full: '满仓跳过',
    queued: '排队中',
    failed: '失败',
    skipped: '已跳过',
    unverified: '未核实',
    partial: '部分完成',
    limit: '换人上限',
    interrupted: '已中断',
    cancelled: '已取消',
};
export const ACCOUNT_THRESHOLDS = ['skip_storage_ratio', 'capital_donate_threshold'];
export const NUMBERS = {
    skip_storage_ratio: {label: '满仓跳过 (%)', min: 1, max: 100, required: false, placeholder: '关闭'},
    capital_donate_threshold: {label: '都城币捐献阈值', min: 1, required: false, placeholder: '不捐献'},
    ranked_battles: {label: '排位场数', min: 1, required: true},
    battles: {label: '目标场数', min: 1, required: true},
    max_skips: {label: '每场最大换人', min: 0, required: true},
    wall_threshold: {label: '城墙升级阈值 (%)', min: 1, max: 100, required: false, placeholder: '关闭'},
    wall_spend_percent: {label: '城墙资源消耗上限 (%)', min: 1, max: 100, required: true},
    gold: {label: '最低金币', min: 0, required: false},
    elixir: {label: '最低圣水', min: 0, required: false},
    dark_elixir: {label: '最低黑油', min: 0, required: false},
};
export const RESOURCES = ['gold', 'elixir', 'dark_elixir'];
export const HOME_MODE_SWITCHES = ['ranked_enabled', 'regular_enabled'];
export const HOME_SWITCH_DEFS = [
    {key: 'event_rewards', label: '自动领取活动奖励'},
    {key: 'donate_reinforcements', label: '自动捐献'},
    {key: 'request_reinforcements', label: '自动请求增援'},
    {key: 'restart_after_deploy', label: '进攻后重进'},
];
export const MAX_INT = 2147483647;
export const ARMY_CATEGORY_ORDER = [
    ['troop', '兵种'],
    ['spell', '法术'],
    ['hero', '英雄'],
    ['siege', '攻城机器'],
    ['limited_troop', '限时兵种'],
];
const DEPLOY_ENTRY_CATEGORIES = new Set(['troop', 'limited_troop', 'hero', 'siege']);

let magicItemCatalog = {sell: [], buy: []};
let clanGamesCatalog = [];
let armyCatalog = [];

export function setMagicItemCatalog(catalog) {
    if (catalog && Array.isArray(catalog.sell) && Array.isArray(catalog.buy)) {
        magicItemCatalog = catalog;
    }
}

export function getMagicItemCatalog() {
    return magicItemCatalog;
}

export function setClanGamesCatalog(tasks) {
    if (Array.isArray(tasks)) {
        clanGamesCatalog = tasks;
    }
}

export function getClanGamesCatalog() {
    return clanGamesCatalog;
}

export function setArmyCatalog(units) {
    if (Array.isArray(units)) {
        armyCatalog = units;
    }
}

export function getArmyCatalog() {
    return armyCatalog;
}

export function defaultArmyUnits() {
    return armyCatalog.filter(item => item.default !== false).map(item => item.id);
}

export function normalizeArmyUnits(raw) {
    const catalogIds = armyCatalog.map(item => item.id);
    if (Array.isArray(raw)) {
        const seen = new Set(raw.filter(id => typeof id === 'string'));
        return catalogIds.length
            ? catalogIds.filter(id => seen.has(id))
            : [...seen];
    }
    return defaultArmyUnits();
}

export function armyUnitsIssue(raw) {
    if (!armyCatalog.length) return '';
    const selected = normalizeArmyUnits(raw);
    if (!selected.length) {
        return '请至少选择一项要放置的兵种、英雄或攻城机器';
    }
    const byId = new Map(armyCatalog.map(item => [item.id, item]));
    if (!selected.some(id => DEPLOY_ENTRY_CATEGORIES.has(byId.get(id)?.category))) {
        return '请至少选择一项要放置的兵种、英雄或攻城机器（不能仅勾选法术）';
    }
    return '';
}

export function armyStylesIssue(styles = []) {
    const names = new Set();
    const troops = new Set(armyCatalog.filter(item => item.category === 'troop').map(item => item.id));
    for (const [index, style] of styles.entries()) {
        const name = style.name.trim();
        if (!name || names.has(name)) return `第 ${index + 1} 个流派名称为空或重复`;
        names.add(name);
        if (!style.match_troops.length || style.match_troops.some(id => !troops.has(id))) {
            return `流派「${name}」请选择有效的识别兵种`;
        }
        if (normalizeArmyUnits(style.deploy_units).length !== style.deploy_units.length) {
            return `流派「${name}」包含已失效的放置单位，请重新选择`;
        }
        const issue = armyUnitsIssue(style.deploy_units);
        if (issue) return `流派「${name}」${issue}`;
    }
    return '';
}

export function armyUnitsSummary(raw, styles = []) {
    if (styles.length) return `${styles.length} 个流派 · ${styles.map(style => style.name).join(' → ')} · 默认方案`;
    const selected = normalizeArmyUnits(raw);
    if (!armyCatalog.length) {
        return selected.length ? `已选 ${selected.length} 项` : '默认配置';
    }
    if (!selected.length) return '未选择单位';
    const selectedSet = new Set(selected);
    const groups = new Map();
    for (const [key, label] of ARMY_CATEGORY_ORDER) {
        groups.set(key, {label, selected: 0, total: 0});
    }
    for (const unit of armyCatalog) {
        const key = String(unit.category || 'other').trim() || 'other';
        const label = String(unit.category_label || '').trim() || '其他';
        if (!groups.has(key)) groups.set(key, {label, selected: 0, total: 0});
        const entry = groups.get(key);
        entry.total += 1;
        if (selectedSet.has(unit.id)) entry.selected += 1;
    }
    const parts = [];
    for (const entry of groups.values()) {
        if (entry.total > 0) parts.push(`${entry.label} ${entry.selected}/${entry.total}`);
    }
    return parts.join(' · ');
}

export function defaultClanGamesTasks() {
    return clanGamesCatalog.filter(item => item.default !== false).map(item => item.id);
}

export function normalizeClanGames(raw) {
    const data = raw && typeof raw === 'object' ? raw : {};
    const mode = data.mode === 'abandon_only' ? 'abandon_only' : 'accept';
    const afterMax = data.after_max_score === 'abandon_only' ? 'abandon_only' : 'stop';
    const maxScore = cleanNonNegNumber(data.max_score, false);
    const catalogIds = clanGamesCatalog.map(item => item.id);
    let tasks;
    if (Array.isArray(data.tasks)) {
        const seen = new Set(data.tasks.filter(id => typeof id === 'string'));
        tasks = catalogIds.length
            ? catalogIds.filter(id => seen.has(id))
            : [...seen];
    } else {
        tasks = defaultClanGamesTasks();
    }
    return {
        enabled: Boolean(data.enabled),
        mode,
        max_score: maxScore,
        after_max_score: afterMax,
        tasks,
    };
}

export function clanGamesIssue(raw) {
    const cfg = normalizeClanGames(raw);
    if (!cfg.enabled) return '';
    if (cfg.mode === 'accept' && !cfg.tasks.length) {
        return '已启用部落竞赛，请至少选择一项要接收的任务';
    }
    return '';
}

export function clanGamesSummary(raw, {forDetails = false} = {}) {
    const cfg = normalizeClanGames(raw);
    const labels = new Map(clanGamesCatalog.map(item => [item.id, item.label]));
    const taskNames = cfg.tasks.map(id => labels.get(id) || id);
    const parts = [];
    if (cfg.mode === 'abandon_only') {
        parts.push('仅放弃不在范围的任务');
        parts.push(taskNames.length ? `保留 ${taskNames.length} 项` : '全部可放弃');
    } else {
        if (cfg.max_score != null) {
            const afterText = cfg.after_max_score === 'abandon_only' ? '后转为仅放弃' : '分后不接收';
            parts.push(`${cfg.max_score.toLocaleString('zh-CN')}${cfg.after_max_score === 'abandon_only' ? ' 分' : ' '}${afterText}`);
        } else {
            parts.push('不限积分');
        }
        if (taskNames.length) {
            const preview = taskNames.length <= 2
                ? taskNames.join('、')
                : `${taskNames.slice(0, 2).join('、')}等 ${taskNames.length} 项`;
            parts.push(preview);
        } else {
            parts.push('未选任务');
        }
    }
    if (cfg.enabled) return parts.join(' · ');
    if (forDetails) return '关闭';
    return `未启用（${parts.join(' · ')}）`;
}

export function magicItemSummary(kind, ids) {
    const list = magicItemCatalog[kind] || [];
    const labels = new Map(list.map(item => [item.id, item.label]));
    const selected = (ids || []).map(id => labels.get(id) || id);
    return selected.length ? selected.join('、') : '未选择';
}

export function stateTone(status) {
    if (status === 'done' || status === 'full') return 'online';
    if (status === 'running') return 'busy';
    if (['failed', 'unverified', 'interrupted'].includes(status)) return 'error';
    if (['partial', 'limit', 'skipped'].includes(status)) return 'warn';
    return '';
}

export const runKindLabel = kind => ({
    scan: '检测账号',
    cwl_medals: '查看联赛奖章',
    donate: '捐兵专用',
    clan_war: '部落战',
}[kind] || '任务运行');

export function formatResolution(device) {
    return device?.resolution_width && device?.resolution_height
        ? `${device.resolution_width} × ${device.resolution_height}`
        : '';
}

export function getField(account, key) {
    if (key === 'home') return Boolean(account.home.enabled);
    if (key === 'regular_enabled') return account.home.regular_enabled !== false;
    if (HOME_MODE_SWITCHES.includes(key) || HOME_SWITCH_DEFS.some(def => def.key === key)) {
        return Boolean(account.home[key]);
    }
    return Boolean(account[key]);
}

export function makeChange(key, value) {
    if (key === 'home') return {home: {enabled: value}};
    if (HOME_MODE_SWITCHES.includes(key) || HOME_SWITCH_DEFS.some(def => def.key === key)) {
        return {home: {[key]: value}};
    }
    return {[key]: value};
}

export function buildToggleOps(targets, key, mode) {
    if (!targets.length) return [];
    const on = targets.filter(account => getField(account, key));
    const off = targets.filter(account => !getField(account, key));
    if (mode === 'all') {
        if (off.length) return [{targets: off, changes: makeChange(key, true)}];
        if (on.length) return [{targets: on, changes: makeChange(key, false)}];
        return [];
    }
    if (mode === 'none') {
        return on.length ? [{targets: on, changes: makeChange(key, false)}] : [];
    }
    if (mode === 'invert') {
        const ops = [];
        if (on.length) ops.push({targets: on, changes: makeChange(key, false)});
        if (off.length) ops.push({targets: off, changes: makeChange(key, true)});
        return ops;
    }
    return [];
}

function cleanNonNegNumber(value, allowFloat = false) {
    if (value == null || typeof value === 'boolean' || value === '') return null;
    const num = Number(value);
    if (!Number.isFinite(num) || num < 0 || num > MAX_INT) return null;
    if (!allowFloat && !Number.isInteger(num)) return null;
    return num;
}

export function normalizeAdvancedSearch(raw) {
    const data = raw && typeof raw === 'object' ? raw : {};
    const weighted = data.weighted && typeof data.weighted === 'object' ? data.weighted : {};
    const combo = data.combo && typeof data.combo === 'object' ? data.combo : {};
    return {
        enabled: Boolean(data.enabled),
        weighted: {
            enabled: Boolean(weighted.enabled),
            dark_weight: cleanNonNegNumber(weighted.dark_weight, true),
            threshold: cleanNonNegNumber(weighted.threshold, false),
        },
        combo: {
            enabled: Boolean(combo.enabled),
            gold_elixir_threshold: cleanNonNegNumber(combo.gold_elixir_threshold, false),
            dark_elixir_threshold: cleanNonNegNumber(combo.dark_elixir_threshold, false),
        },
    };
}

export function hasConfiguredAdvancedRules(raw) {
    const adv = normalizeAdvancedSearch(raw);
    const weightedOk = adv.weighted.enabled && adv.weighted.dark_weight != null && adv.weighted.threshold != null;
    const comboOk = adv.combo.enabled && adv.combo.gold_elixir_threshold != null && adv.combo.dark_elixir_threshold != null;
    return weightedOk || comboOk;
}

export function hasActiveAdvancedSearch(raw) {
    const adv = normalizeAdvancedSearch(raw);
    return adv.enabled && hasConfiguredAdvancedRules(adv);
}

export function advancedSearchIssue(raw) {
    const adv = normalizeAdvancedSearch(raw);
    if (!adv.enabled) return '';
    if (adv.weighted.enabled && (adv.weighted.dark_weight == null || adv.weighted.threshold == null)) {
        return '高级条件 1 参数不完整';
    }
    if (adv.combo.enabled && (adv.combo.gold_elixir_threshold == null || adv.combo.dark_elixir_threshold == null)) {
        return '高级条件 2 参数不完整';
    }
    if (!adv.weighted.enabled && !adv.combo.enabled) {
        return '已启用高级条件，请至少勾选并填写一项高级条件';
    }
    return '';
}

export function formatAdvancedRules(raw) {
    const adv = normalizeAdvancedSearch(raw);
    const rules = [];
    if (adv.weighted.enabled && adv.weighted.dark_weight != null && adv.weighted.threshold != null) {
        rules.push(`金+水+黑×${adv.weighted.dark_weight} > ${adv.weighted.threshold.toLocaleString('zh-CN')}`);
    }
    if (adv.combo.enabled && adv.combo.gold_elixir_threshold != null && adv.combo.dark_elixir_threshold != null) {
        const ge = adv.combo.gold_elixir_threshold.toLocaleString('zh-CN');
        const de = adv.combo.dark_elixir_threshold.toLocaleString('zh-CN');
        rules.push(`金+水 > ${ge} 且 黑 > ${de}`);
    }
    return rules;
}

export function advancedSearchSummary(raw, {forDetails = false} = {}) {
    const adv = normalizeAdvancedSearch(raw);
    const rules = formatAdvancedRules(adv);
    if (adv.enabled) {
        return rules.length ? rules.join('；') : '已启用（未配置规则）';
    }
    if (forDetails) return '关闭';
    return rules.length ? `未启用（已配置 ${rules.length} 项）` : '未配置';
}

export function accountIssue(account) {
    const home = account.home;
    if (account.selected && !account.sell && !account.buy && !account.capital && !home.enabled) {
        return '尚未开启任务，请勾选至少一项任务';
    }
    if (account.sell && !(account.sell_items?.length)) {
        return '已开启出售，请至少选择一种要出售的魔法物品';
    }
    if (account.buy && !(account.buy_items?.length)) {
        return '已开启购买，请至少选择一种要购买的魔法物品';
    }
    if (home.enabled) {
        const regularEnabled = home.regular_enabled !== false;
        const rankedEnabled = Boolean(home.ranked_enabled);
        if (!regularEnabled && !rankedEnabled) {
            return '已开启家乡，请至少开启排位战或普通家乡进攻';
        }
        const cgError = clanGamesIssue(home.clan_games);
        if (cgError) return cgError;
        const armyError = armyUnitsIssue(home.deploy_units) || armyStylesIssue(home.army_styles);
        if (armyError) return armyError;
        if (regularEnabled) {
            const advError = advancedSearchIssue(home.advanced_search);
            if (advError) return advError;
            if (RESOURCES.every(key => home[key] == null) && !hasActiveAdvancedSearch(home.advanced_search)) {
                return '已开启普通家乡进攻，请至少填写一项资源门槛或启用高级条件';
            }
        }
    }
    return '';
}

export function firstIssue(accounts) {
    for (const account of accounts) {
        if (!account.selected) continue;
        const detail = accountIssue(account);
        if (detail) {
            return {account, message: `${accountName(account)}：${detail}`};
        }
    }
    return null;
}

// Routes:
//   #/config                → 运行配置
//   #/config/account/<id>   → 运行配置 + 单账号抽屉
//   #/config/batch          → 运行配置 + 批量编辑抽屉
//   #/special[/<mode>]      → 特殊功能
//   #/run                   → 当前运行
//   #/history[/<runId>]     → 历史记录
// Legacy: #/tasks, #/batch, #/account/<id>, #/records/<id>
const RUN_ID = /^[A-Za-z0-9_-]+$/;
const ACCOUNT_ID = /^\d+$/;
const SPECIAL_MODE = /^[a-z0-9-]+$/;

export function parseHash() {
    const raw = window.location.hash.replace(/^#\/?/, '').trim();
    const [head, first, second, third] = raw.split('/').filter(Boolean);
    const base = {page: 'config', drawer: null, accountId: null, runId: null, specialMode: null};
    const accountId = value => (ACCOUNT_ID.test(value || '') ? Number(value) : null);

    if (head === 'config') {
        if (first === 'batch') {
            return {...base, drawer: 'batch', openClanGames: second === 'clan-games'};
        }
        if (first === 'account') {
            const id = accountId(second);
            return {...base, drawer: 'account', accountId: id, openClanGames: third === 'clan-games'};
        }
        return base;
    }
    if (head === 'batch') return {...base, drawer: 'batch'};
    if (head === 'account') return {...base, drawer: 'account', accountId: accountId(first)};
    if (head === 'special') {
        return {...base, page: 'special', specialMode: SPECIAL_MODE.test(first || '') ? first : null};
    }
    if (head === 'run') return {...base, page: 'run'};
    if (head === 'statistics') return {...base, page: 'statistics'};
    if (head === 'history' || head === 'records') {
        return {...base, page: 'history', runId: RUN_ID.test(first || '') ? first : null};
    }
    return base;
}

export function routeHash(route) {
    if (route.page === 'special') {
        return route.specialMode ? `#/special/${route.specialMode}` : '#/special';
    }
    if (route.page === 'run') return '#/run';
    if (route.page === 'statistics') return '#/statistics';
    if (route.page === 'history') return route.runId ? `#/history/${route.runId}` : '#/history';
    if (route.drawer === 'batch') return '#/config/batch';
    if (route.drawer === 'account') {
        return route.accountId != null ? `#/config/account/${route.accountId}` : '#/config/account';
    }
    return '#/config';
}

export function navigate(route, replace = false) {
    const target = routeHash({
        page: 'config', drawer: null, accountId: null, runId: null, specialMode: null, ...route,
    });
    if (window.location.hash === target) return false;
    if (replace) {
        window.history.replaceState(null, '', target);
        return true;
    }
    window.location.hash = target;
    return true;
}
