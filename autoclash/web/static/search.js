import {api, byId, checkbox, copyText, element} from './api.js';
import {bindSyncLogs, loadSyncLogs} from './search_logs.js';
import {initSidebarToggle} from './sidebar.js';
import {exportTrendsCsv, renderTrendCard} from './search_charts.js';

const STATIC_TABS = new Set(['lookup', 'history', 'clans', 'clan_history', 'config']);
const STORAGE_COL_PREFIX = 'autoclash:search:cols:';
const HIDDEN_GROUP_COLUMNS_BY_DEFAULT = new Set(['capital_gold', 'donations', 'received', 'email']);
const STORAGE_TREND_METRICS = 'autoclash:search:trend_metrics';
const STORAGE_RECENT_LOOKUPS = 'autoclash:search:recent_lookups';
const STORAGE_HISTORY_IMPORTED = 'autoclash:search:history_imported';
const STORAGE_HISTORY_TIME_COLS = 'autoclash:search:history_time_cols_v1';
const STORAGE_CLAN_VIEW = 'autoclash:search:clan_view';
const HISTORY_TIME_COLS = ['created_at', 'updated_at'];

const SIEGE_MACHINE_SET = new Set([
    'Wall Wrecker', 'Battle Blimp', 'Stone Slammer', 'Siege Barracks',
    'Log Launcher', 'Flame Flinger', 'Battle Drill', 'Troop Launcher', 'Sky Wagon',
]);

let catalog = null;
let appState = null;
let groupsList = [
    {key: 'my_player', name: '我的玩家', is_system: true, count: 0},
    {key: 'focus_player', name: '关注玩家', is_system: true, count: 0},
];
let activeTab = 'lookup';
const lookupPages = {player: createLookupPage('player'), clan: createLookupPage('clan')};
let lookupPage = lookupPages.player;
let authMode = 'developer';
let clanViewMode = loadClanViewMode();
let pollTimer = null;
let scheduleDirty = false;

// Per-group players cache & UI state (dynamic keys)
const playersCache = {};
const playerPicked = {};
const playerSort = {};

function getGroupObj(key) {
    return groupsList.find(g => g.key === key) || null;
}

function isGroupTab(tab) {
    return Boolean(getGroupObj(tab));
}

function isPlayerTab(tab) {
    return tab === 'history' || isGroupTab(tab);
}

function groupTitle(key) {
    if (key === 'history') return '历史玩家';
    return getGroupObj(key)?.name || key;
}

function ensureGroupState(key) {
    if (!playersCache[key]) playersCache[key] = [];
    if (!playerPicked[key]) playerPicked[key] = new Set();
    if (!playerSort[key]) {
        playerSort[key] = key === 'history' ? {key: 'updated_at', asc: false} : {key: 'id', asc: true};
    }
}

// Clans cache & UI state
let clansCache = [];
const clanPicked = new Set();
const clanSort = {key: 'id', asc: true};
let clanListTab = '';
let clanListRequest = 0;

// Current clan detail state
let activeClanDetail = null;
let clanDetailRequest = 0;
const clanMemberSort = {key: 'trophies', asc: false};

// Warlog dialog state
let activeWarLogClanTag = '';
let activeWarLogTab = 'regular';
let warLogCache = [];
let cwlWarsCache = [];
let warLogRequest = 0;

// Trends state
const TREND_LIMIT = 30; // TrendsBody limits both players and metrics.
let trendSelection = null;
let trendRequest = 0;
let trendMetrics = loadSavedTrendMetrics();
let lastTrendResult = null;

// Column picker modal context
let colPickerContext = null;

// Player form & group form modal contexts
let playerFormCtx = {mode: 'add', group: 'my_player', oldTag: null};
let groupFormCtx = {mode: 'create', key: null};

// ---------- Helpers ----------
function assetUrl(remoteUrl) {
    if (!remoteUrl) return '';
    return `/api/search/asset?url=${encodeURIComponent(remoteUrl)}`;
}

function imgEl(src, cls = '', alt = '') {
    const img = document.createElement('img');
    img.src = src;
    img.alt = alt;
    img.loading = 'lazy';
    if (cls) img.className = cls;
    img.onerror = () => { img.hidden = true; };
    return img;
}

function setHeaderNotice(kind, message) {
    const banner = byId('cs-banner-' + kind);
    const text = byId('cs-' + kind + '-text');
    const value = message || '';
    if (text.textContent === value) return;
    text.textContent = text.title = value;
    banner.hidden = !value;

    const current = byId('cs-error-text').textContent || byId('cs-job-text').textContent;
    byId('notice-message').textContent = current;
    if (!current) byId('notice-details').hidePopover?.();
}

function showBannerError(msg) {
    setHeaderNotice('error', msg);
}

function fmtNum(n) {
    if (n == null || n === '') return '—';
    return Number(n).toLocaleString('zh-CN');
}

function roleLabel(role) {
    return catalog?.roles?.[role] || role || '';
}

function clanTypeLabel(t) {
    return catalog?.clan_types?.[t] || t || '';
}

function clanTypeChip(clanType) {
    const label = clanTypeLabel(clanType);
    if (!label) return null;
    const tone = clanType === 'open' || clanType === 'inviteOnly' || clanType === 'closed'
        ? ` cs-clan-type-${clanType}`
        : '';
    const chip = element('span', label, `cs-meta-chip cs-clan-type${tone}`);
    chip.title = `加入类型：${label}`;
    return chip;
}

function warFreqLabel(f) {
    return catalog?.war_frequencies?.[f] || f || '';
}

function translated(group, name) {
    return catalog?.translations?.[group]?.[name] || name || '';
}

function playerLeague(player) {
    const name = player.league_name;
    const icons = catalog?.icons || {};
    return {
        label: translated('league_tier', name),
        icon: icons.league_tier?.[name] || assetUrl(player.league_icon_url)
            || icons.league_tier?.Unranked || '/search_icons/league/noLeague.png',
    };
}

function clanRequiredLeague(clan) {
    const tier = clan?.payload?.required_league_tier;
    if (!tier || typeof tier !== 'object' || !tier.name) return null;
    const icons = catalog?.icons || {};
    return {
        id: typeof tier.id === 'number' ? tier.id : null,
        name: tier.name,
        label: translated('league_tier', tier.name),
        icon: icons.league_tier?.[tier.name] || assetUrl(tier.icon) || '',
    };
}

function clanSortValue(clan, key) {
    if (key === 'required_league') {
        const tier = clanRequiredLeague(clan);
        if (!tier) return -1;
        if (tier.id != null) return tier.id;
        const keys = Object.keys(catalog?.translations?.league_tier || {});
        const idx = keys.indexOf(tier.name);
        return idx >= 0 ? idx : 0;
    }
    return clan[key];
}

function clanRequirementSummary(clan) {
    const reqLeague = clanRequiredLeague(clan);
    const parts = [`TH${clan.required_townhall || 1}`];
    if (reqLeague) {
        parts.push(reqLeague.label);
    } else if (clan.required_trophies > 0) {
        parts.push(`${fmtNum(clan.required_trophies)}杯`);
    }
    const bb = Number(clan.required_builder_base_trophies || 0);
    const sub = bb > 0 ? `夜世界 ${fmtNum(bb)}杯` : '夜世界不限';
    const icon = (reqLeague && reqLeague.name !== 'Unranked' && reqLeague.icon)
        || '/search_icons/clan/info/required.png';
    return {
        main: parts.join(' · '),
        sub,
        full: `${parts.join(' · ')} · ${sub}`,
        icon,
    };
}

function catalogChip(group, name, fallbackIcon = '') {
    const chip = element('span', null, 'cs-meta-chip');
    const src = catalog?.icons?.[group]?.[name] || fallbackIcon;
    if (src) chip.append(imgEl(src));
    chip.append(document.createTextNode(translated(group, name)));
    return chip;
}

function appendLabels(parent, group, labels) {
    for (const label of labels || []) {
        if (label.name) parent.append(catalogChip(group, label.name, assetUrl(label.icon)));
    }
}

function appendClanMeta(parent, clan) {
    if (clan.location && clan.location !== '未设置') {
        parent.append(catalogChip('locations', clan.location));
    }
    appendLabels(parent, 'clan_labels', clan.payload?.labels);
}

function splitMetric(metric) {
    // Unit names such as P.E.K.K.A and L.A.S.S.I contain periods too.
    const dot = metric.indexOf('.');
    return [metric.slice(0, dot), metric.slice(dot + 1)];
}

function metricLabel(metric) {
    if (!catalog) return metric;
    if (!metric.includes('.')) {
        const f = catalog.player_info_fields.find(x => x.key === metric);
        return f ? f.label : metric;
    }
    const [cat, name] = splitMetric(metric);
    const list = catalog[cat];
    if (Array.isArray(list)) {
        const found = list.find(x => x.key === name);
        if (found) return found.label;
    }
    return name;
}

function metricEntry(player, metric) {
    if (!metric.includes('.')) return null;
    const [cat, name] = splitMetric(metric);
    const sec = player.payload?.[cat];
    if (!sec) return null;
    const item = sec[name];
    return item && typeof item === 'object' ? item : null;
}

function metricValue(player, metric) {
    if (!metric.includes('.')) return player[metric];
    const [cat, name] = splitMetric(metric);
    const sec = player.payload?.[cat];
    if (!sec) return 0;
    const item = sec[name];
    if (item == null) return 0;
    if (typeof item === 'object') {
        return cat === 'achievements' ? (item.value ?? 0) : (item.level ?? 0);
    }
    return item;
}

function formatDateTime(iso, withSeconds = false) {
    if (!iso) return '—';
    const text = String(iso).trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text;
    const d = new Date(text);
    if (Number.isNaN(d.getTime())) return text;
    const pad = n => String(n).padStart(2, '0');
    const date = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const time = `${pad(d.getHours())}:${pad(d.getMinutes())}${withSeconds ? `:${pad(d.getSeconds())}` : ''}`;
    return `${date} ${time}`;
}

function compareSortValues(key, va, vb, asc) {
    if (key === 'created_at' || key === 'updated_at') {
        if (!va && !vb) return 0;
        if (!va) return 1;
        if (!vb) return -1;
        const ta = Date.parse(va);
        const tb = Date.parse(vb);
        const cmp = (!Number.isNaN(ta) && !Number.isNaN(tb))
            ? ta - tb
            : String(va).localeCompare(String(vb));
        return asc ? cmp : -cmp;
    }
    let cmp = 0;
    if (typeof va === 'number' || typeof vb === 'number') {
        cmp = Number(va || 0) - Number(vb || 0);
    } else {
        cmp = String(va || '').localeCompare(String(vb || ''), 'zh-CN', {numeric: true});
    }
    return asc ? cmp : -cmp;
}

function defaultColumnsFor(scope) {
    if (!catalog) return ['name', 'tag', 'town_hall', 'league_name', 'trophies'];
    const playerGroup = isPlayerTab(scope);
    return catalog.player_info_fields
        .filter(f => f.default
            && (!f.my_only || scope === 'my_player')
            && (!f.history_only || scope === 'history'))
        .filter(f => !playerGroup || !HIDDEN_GROUP_COLUMNS_BY_DEFAULT.has(f.key))
        .map(f => f.key);
}

function withHistoryTimeCols(cols) {
    const out = [...cols];
    for (const key of HISTORY_TIME_COLS) {
        if (!out.includes(key)) out.push(key);
    }
    return out;
}

function getColumns(scope) {
    try {
        const raw = localStorage.getItem(STORAGE_COL_PREFIX + scope);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed) && parsed.length) {
                let cols = parsed.includes('name') ? parsed : ['name', ...parsed];
                if (scope === 'history' && !localStorage.getItem(STORAGE_HISTORY_TIME_COLS)) {
                    cols = withHistoryTimeCols(cols);
                    localStorage.setItem(STORAGE_COL_PREFIX + scope, JSON.stringify(cols));
                    localStorage.setItem(STORAGE_HISTORY_TIME_COLS, '1');
                }
                return cols;
            }
        }
    } catch {}
    if (scope === 'history') {
        return withHistoryTimeCols(getColumns('focus_player'));
    }
    return defaultColumnsFor(scope);
}

function saveColumns(scope, cols) {
    const clean = cols.includes('name') ? cols : ['name', ...cols];
    try {
        localStorage.setItem(STORAGE_COL_PREFIX + scope, JSON.stringify(clean));
        if (scope === 'history') localStorage.setItem(STORAGE_HISTORY_TIME_COLS, '1');
    } catch {}
}

function loadSavedTrendMetrics() {
    try {
        const raw = localStorage.getItem(STORAGE_TREND_METRICS);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed) && parsed.length) return parsed;
        }
    } catch {}
    return ['trophies', 'war_stars', 'home_heroes_sum'];
}

function saveTrendMetrics(metrics) {
    trendMetrics = metrics.length ? metrics : ['trophies'];
    try { localStorage.setItem(STORAGE_TREND_METRICS, JSON.stringify(trendMetrics)); } catch {}
}

function loadClanViewMode() {
    try {
        const saved = localStorage.getItem(STORAGE_CLAN_VIEW);
        if (saved === 'cards' || saved === 'table') return saved;
    } catch {}
    return 'cards';
}

function saveClanViewMode(mode) {
    clanViewMode = mode;
    try { localStorage.setItem(STORAGE_CLAN_VIEW, mode); } catch {}
}

function loadRecentLookups() {
    try {
        const raw = localStorage.getItem(STORAGE_RECENT_LOOKUPS);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed.filter(item => typeof item?.tag === 'string') : [];
    } catch {
        return [];
    }
}

function recordRecentLookup(kind, tag, name) {
    const list = loadRecentLookups().filter(item => !(item.kind === kind && item.tag === tag));
    list.unshift({kind, tag, name: name || tag});
    try { localStorage.setItem(STORAGE_RECENT_LOOKUPS, JSON.stringify(list.slice(0, 6))); } catch {}
    renderRecentLookups();
}

function renderRecentLookups() {
    const box = byId('lookup-recent');
    if (!box) return;
    const items = loadRecentLookups();
    box.replaceChildren();
    box.hidden = !items.length;
    if (!items.length) return;
    for (const item of items) {
        const btn = element('button', item.name, 'cs-tag-chip is-recent');
        btn.type = 'button';
        btn.title = item.tag;
        btn.onclick = () => triggerOnlineLookup(item.kind, item.tag);
        box.append(btn);
    }
}

function openDialog(id) {
    const dlg = byId(id);
    if (dlg.open) dlg.close();
    dlg.showModal();
}

function closeDialog(id) {
    const dlg = byId(id);
    if (dlg.open) dlg.close();
}

function formatCountdown(isoTime) {
    if (!isoTime) return '';
    const diff = Math.floor((new Date(isoTime).getTime() - Date.now()) / 1000);
    if (Number.isNaN(diff) || diff <= 0) return '已结束';
    const h = Math.floor(diff / 3600);
    const m = Math.floor((diff % 3600) / 60);
    const s = diff % 60;
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function progressBar(level, maxLevel, extraClass = '') {
    const track = element('div', null, 'cs-mini-bar');
    const fill = element('div', null, `cs-mini-bar-fill${extraClass ? ' ' + extraClass : ''}`);
    const pct = maxLevel > 0 ? Math.min(100, Math.round((level / maxLevel) * 100)) : 100;
    fill.style.width = `${pct}%`;
    track.append(fill);
    return track;
}

function copyTagButton(tag) {
    const btn = element('button', tag, 'cs-copy-tag');
    btn.type = 'button';
    btn.title = '点击复制标签';
    btn.onclick = () => copyText(btn, async () => tag);
    return btn;
}

// ---------- App State & Polling ----------
function renderGroupsNav() {
    const container = byId('cs-custom-group-tabs');
    container.replaceChildren();
    for (const g of groupsList) {
        ensureGroupState(g.key);
        if (g.is_system) {
            const cnt = byId('cnt-' + g.key);
            if (cnt) cnt.textContent = g.count ?? 0;
        } else {
            const link = byId('group-link-template').content.firstElementChild.cloneNode(true);
            link.href = `#${g.key}`;
            link.dataset.tab = g.key;
            link.title = g.name;
            link.querySelector('span').textContent = g.name;
            link.querySelector('small').textContent = g.count ?? 0;
            if (activeTab === g.key) link.setAttribute('aria-current', 'page');
            container.append(link);
        }
    }
    byId('cnt-history').textContent = appState?.counts?.history ?? '—';
    byId('cnt-clan_history').textContent = appState?.counts?.clan_history ?? '—';
    const clanCnt = byId('cnt-clans');
    if (clanCnt && appState?.counts) clanCnt.textContent = appState.counts.clans ?? 0;
}

function renderState(state) {
    const wasBusy = appState?.busy;
    const newResult = wasBusy || state.job?.id !== appState?.job?.id;
    byId('cfg-log-list').dataset.limit = state.sync_log_limit || '';
    if (activeTab === 'config' && (state.sync_log_limit !== appState?.sync_log_limit || (newResult && !state.busy))) {
        loadSyncLogs();
    }
    if (state.auth.configured !== appState?.auth.configured || state.auth.mode !== appState?.auth.mode) {
        byId('cfg-credentials').open = !state.auth.configured;
        setAuthModeUI(state.auth.mode === 'token' ? 'token' : 'developer');
        byId('cfg-test-result').hidden = true;
    }
    appState = state;
    if (Array.isArray(state.groups) && state.groups.length) {
        groupsList = state.groups;
    }
    renderGroupsNav();

    const sync = byId('cs-sync-all');
    sync.disabled = state.busy || !state.auth.configured;
    sync.querySelector('span').textContent = state.busy ? '正在更新…' : '全部更新快照';
    sync.title = state.auth.configured ? '' : '请先配置官方 API 凭证';

    if (state.job && (state.busy || state.job.status === 'running')) {
        setHeaderNotice('job', state.job.message);
    } else if (state.job && (state.job.status === 'error' || state.job.result === 'partial')) {
        setHeaderNotice('job', '');
        if (newResult) showBannerError(state.job.message);
        if (wasBusy && state.job.result === 'partial') refreshCurrentTab();
    } else if (state.job && state.job.status === 'done' && wasBusy) {
        setHeaderNotice('job', state.job.message);
        refreshCurrentTab();
    } else if (!state.job || state.job.status === 'cancelled') {
        setHeaderNotice('job', '');
    }

    renderConfigTab();

    if (state.busy && !pollTimer) {
        pollTimer = setInterval(() => loadState(false), 1200);
    } else if (!state.busy && pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
    }
}

async function loadState(autoSync = false) {
    try {
        const st = await api(`/search/state${autoSync ? '?auto_sync=1' : ''}`);
        renderState(st);
    } catch (err) {
        showBannerError(err.message);
    }
}

// ---------- Routing ----------
function setTabFromHash() {
    const raw = location.hash.replace(/^#\/?/, '').trim();
    const lookupKind = raw.match(/^lookup\/(player|clan)$/)?.[1];
    const tab = lookupKind || (!STATIC_TABS.has(raw) && !isGroupTab(raw)) ? 'lookup' : raw;
    if (activeTab === 'lookup' && (tab !== 'lookup' || lookupPage.kind !== (lookupKind || 'player'))) {
        if (lookupPage.error && byId('cs-error-text').textContent === lookupPage.error) showBannerError('');
        closeDialog('player-detail-dialog');
        closeDialog('clan-detail-dialog');
    }
    activeTab = tab;
    if (tab === 'lookup') {
        showLookupPage(lookupPages[lookupKind || 'player']);
    }
    renderLookupStatus();

    for (const link of document.querySelectorAll('.cs-nav a')) {
        if (link.dataset.tab === tab) {
            link.setAttribute('aria-current', 'page');
            byId('cs-title').textContent = link.title;
        } else link.removeAttribute('aria-current');
    }

    const groupActive = isPlayerTab(tab);
    if (groupActive) configurePlayerTable(tab);
    byId('tab-lookup').hidden = tab !== 'lookup';
    byId('tab-players').hidden = !groupActive;
    byId('tab-clans').hidden = tab !== 'clans' && tab !== 'clan_history';
    byId('tab-config').hidden = tab !== 'config';
    if (tab === 'config') loadSyncLogs();

    refreshCurrentTab();
}

async function refreshCurrentTab() {
    if (isPlayerTab(activeTab)) {
        await loadPlayers(activeTab);
    } else if (activeTab === 'clans' || activeTab === 'clan_history') {
        await loadClans();
    }
}

// ---------- Lookup Tab ----------
// Only the visible page is mounted. The other keeps its form, results and pending requests.
function createLookupPage(kind) {
    const root = document.importNode(byId('lookup-page-template').content.firstElementChild, true);
    const page = {
        kind, root, input: root.querySelector('#lookup-tag'), submit: root.querySelector('#lookup-submit'),
        box: root.querySelector('#lookup-result'), request: 0, query: '', detail: null, error: '',
    };
    const player = kind === 'player';
    root.setAttribute('aria-label', player ? '查玩家' : '查部落');
    page.input.setAttribute('aria-label', player ? '玩家名称或标签' : '部落名称或标签');
    page.input.placeholder = player ? '玩家名称（仅本地）或标签，如 #QRYU2892P' : '部落名称或标签，如 #Q2JV2JRL';
    for (const btn of root.querySelectorAll('[data-lookup-kind]')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.lookupKind === kind));
        btn.onclick = () => { location.hash = '#lookup/' + btn.dataset.lookupKind; };
    }
    page.input.oninput = () => resetLookup(page);
    root.querySelector('form').onsubmit = evt => {
        evt.preventDefault();
        handleLookup(page);
    };
    return page;
}

function showLookupPage(page) {
    lookupPage = page;
    const host = byId('tab-lookup');
    if (host.firstElementChild !== page.root) host.replaceChildren(page.root);
    document.querySelector('.cs-nav [data-tab="lookup"]').href = '#lookup/' + page.kind;
    if (page.error) showBannerError(page.error);
}

function renderLookupStatus() {
    const status = byId('lookup-status');
    const {kind, query} = lookupPage.detail || lookupPage;
    const message = activeTab === 'lookup' && query
        ? `正在查询${kind === 'player' ? '玩家' : '部落'} ${query}` : '';
    if (status.textContent !== message) status.textContent = message;
    status.hidden = !message;
}

function setLookupError(page, message) {
    page.error = message;
    if (activeTab === 'lookup' && page === lookupPage) showBannerError(message);
}

function resetLookup(page) {
    page.request++;
    page.box.hidden = true;
    page.box.replaceChildren();
    page.detail = null;
    page.query = '';
    page.submit.disabled = false;
    if (page.error) setLookupError(page, '');
    renderLookupStatus();
}

function triggerOnlineLookup(kind, tag) {
    closeDialog('player-detail-dialog');
    closeDialog('clan-detail-dialog');
    const page = lookupPages[kind];
    location.hash = '#lookup/' + kind;
    page.input.value = tag.startsWith('#') ? tag : '#' + tag;
    handleLookup(page);
}

async function lookupByTag(kind, tag) {
    const item = await api(`/search/lookup/${kind}?tag=${encodeURIComponent(tag)}`);
    recordRecentLookup(kind, item.tag, item.name);
    loadState();
    if (kind === 'player' && activeTab === 'history') loadPlayers('history');
    if (kind === 'clan' && activeTab === 'clan_history') loadClans();
    return item;
}

function experienceBadge(level) {
    const badge = element('span', null, 'cs-exp-badge');
    badge.title = `经验等级 ${level}`;
    badge.append(
        imgEl('/search_icons/player/info/exp_icon.png?v=2', '', '经验等级'),
        element('span', String(level)),
    );
    return badge;
}

// Accent colors follow the roofs and trim of the local town hall icons (TH1–19).
const TOWN_HALL_COLORS = [
    null, '#cc8e28', '#cf8726', '#d18a22', '#cb7b1d', '#c68024', '#ad801d', '#9b7725', '#ac6737',
    '#554b4a', '#c63a26', '#c36638', '#2675c5', '#078696', '#21825c', '#7548b8', '#ce5923',
    '#44535b', '#4056c4', '#ae7920',
];

function matchChip(text, icon = '', accent = '') {
    const chip = element('span', null, 'cs-meta-chip');
    if (icon) chip.append(imgEl(icon));
    chip.append(document.createTextNode(text));
    if (accent) {
        chip.classList.add('cs-match-level');
        chip.style.setProperty('--level-color', accent);
    }
    return chip;
}

function buildMatchStats(kind, item) {
    const stats = element('span', null, 'cs-profile-meta-pills cs-match-stats');
    if (kind === 'clan') {
        const color = `hsl(${195 + item.level * 7} 68% 45%)`;
        const members = matchChip(`${item.member_count}/50`);
        members.title = '部落成员数';
        stats.append(
            matchChip(`${item.level}级`, '', color),
            members,
            matchChip(`奖杯 ${item.points}`, '/search_icons/clan/info/trophy.png?v=2'),
            matchChip(translated('locations', item.location) || '未设置'),
        );
        const typeChip = clanTypeChip(item.clan_type);
        if (typeChip) stats.append(typeChip);
    } else {
        if (item.town_hall) {
            stats.append(matchChip(`${item.town_hall}本`, '', TOWN_HALL_COLORS[item.town_hall]));
        }
        if (item.league_name != null || item.league_icon_url) {
            const league = playerLeague(item);
            stats.append(matchChip(league.label || '未进入联赛', league.icon));
        }
        if (item.clan_name) stats.append(matchChip(item.clan_name));
        if (!stats.childElementCount) stats.append(matchChip('仅有名称和标签'));
    }
    return stats;
}

function buildLookupMatch(kind, item) {
    const player = kind === 'player';
    const card = element('button', null, 'cs-lookup-match');
    card.type = 'button';
    const icon = player ? catalog?.icons?.town_hall?.[item.town_hall] : assetUrl(item.badge_url);
    if (icon) card.append(imgEl(icon, 'cs-clan-badge'));
    const body = element('span', null, 'cs-match-body');
    const title = element('span', null, 'cs-match-title');
    const name = element('span', null, 'cs-match-name');
    if (player && item.exp_level) name.append(experienceBadge(item.exp_level));
    name.append(element('strong', item.name));
    title.append(name, element('code', item.tag, 'cs-code-pill'));
    body.append(title, buildMatchStats(kind, item));
    const arrow = element('span', '›', 'cs-match-arrow');
    arrow.setAttribute('aria-hidden', 'true');
    card.append(body, arrow);
    card.onclick = () => showLookupDetail(lookupPages[kind], kind, item, card);
    return card;
}

async function showLookupDetail(page, kind, item, card = null) {
    if (page.detail) return;
    const detail = {kind, query: item.name || item.tag};
    page.detail = detail;
    setLookupError(page, '');
    renderLookupStatus();
    try {
        const fresh = await lookupByTag(kind, item.tag);
        if (page.detail !== detail) return;
        const updated = card && buildLookupMatch(kind, fresh);
        if (card) card.replaceWith(updated);
        if (activeTab !== 'lookup' || lookupPage !== page) return;
        updated?.focus({preventScroll: true});
        if (kind === 'player') {
            openPlayerDetailDialog(fresh);
        } else {
            byId('clan-detail-dialog').setAttribute('aria-label', `部落详情 · ${fresh.name || fresh.tag}`);
            byId('cd-body').replaceChildren(buildOnlineClanCard(fresh, {inline: false}));
            openDialog('clan-detail-dialog');
        }
    } catch (err) {
        if (page.detail === detail) setLookupError(page, err.message);
    } finally {
        if (page.detail === detail) {
            page.detail = null;
            renderLookupStatus();
        }
    }
}

async function showLookupMatches(view, name, request) {
    const {kind, box} = view;
    const player = kind === 'player';
    const head = buildSectionHead(player ? '本地玩家' : '部落', 0);
    const count = head.querySelector('.cs-section-badge');
    count.setAttribute('role', 'status');
    head.append(element('span', '点击查看详情', 'muted'));
    const grid = element('div', null, 'cs-lookup-grid');
    const params = new URLSearchParams({name});
    const tags = new Set();
    const cursors = new Set();
    while (true) {
        const page = await api(`/search/lookup/${kind}/matches?${params}`);
        if (request !== view.request) return;
        for (const item of page.items) {
            if (tags.has(item.tag)) continue;
            tags.add(item.tag);
            grid.append(buildLookupMatch(kind, item));
        }
        if (tags.size) {
            count.textContent = `${tags.size} 项`;
            if (box.hidden) {
                box.replaceChildren(head, grid);
                box.hidden = false;
            }
        }
        if (!page.after || !page.items.length) break;
        if (cursors.has(page.after)) throw new Error('部落查询分页重复，结果可能不完整。');
        cursors.add(page.after);
        params.set('after', page.after);
    }
    if (!tags.size) {
        const empty = element('div', null, 'panel cs-empty-state');
        empty.setAttribute('role', 'status');
        empty.append(element('strong', player ? '本地没有匹配的玩家' : '没有匹配的部落'),
            element('p', player ? '输入带 # 的玩家标签在线查询，成功后就能按名称找到该玩家。'
                : '请换个名称，或输入带 # 的部落标签。', 'muted'));
        box.replaceChildren(empty);
        box.hidden = false;
    }
}

async function handleLookup(page) {
    resetLookup(page);
    const query = page.input.value.trim();
    if (!query) return;
    const {kind, box, request} = page;
    page.query = query;
    page.submit.disabled = true;
    renderLookupStatus();
    try {
        if (!query.startsWith('#')) {
            await showLookupMatches(page, query, request);
            return;
        }
        const item = await lookupByTag(kind, query);
        if (request !== page.request) return;
        box.replaceChildren(kind === 'player' ? buildPlayerDetailNode(item, {inline: true}) : buildOnlineClanCard(item));
        box.hidden = false;
    } catch (err) {
        if (request === page.request) setLookupError(page, err.message);
    } finally {
        if (request === page.request) {
            page.query = '';
            page.submit.disabled = false;
            renderLookupStatus();
        }
    }
}

function localProfileBadge(item) {
    return element('span', `本地资料 · ${formatDateTime(item.updated_at)}`, 'cs-count-pill');
}

function buildOnlineClanCard(clan, {inline = true} = {}) {
    const card = element('div', null, inline ? 'cs-detail-card' : '');

    const banner = element('div', null, 'cs-profile-banner cs-clan-banner');
    const title = element('div', null, 'cs-detail-title');

    const emblem = element('div', null, 'cs-emblem-frame');
    if (clan.badge_url) emblem.append(imgEl(assetUrl(clan.badge_url), '', clan.name));
    emblem.append(element('span', `Lv.${clan.level}`, 'cs-emblem-badge'));
    title.append(emblem);

    const idCol = element('div', null, 'cs-profile-id');
    const nameRow = element('div', null, 'cs-profile-name-row cs-clan-name-row');
    const nameMain = element('div', null, 'cs-clan-name-main');
    nameMain.append(element('h3', clan.name || clan.tag), copyTagButton(clan.tag));
    if (clan.source === 'database') nameMain.append(localProfileBadge(clan));

    const actions = element('div', null, 'cs-detail-actions cs-clan-top-actions');
    const followBtn = element('button', clan.followed ? '已关注此部落' : '+ 加入关注部落', clan.followed ? '' : 'primary');
    followBtn.type = 'button';
    followBtn.disabled = Boolean(clan.followed);
    followBtn.onclick = async () => {
        followBtn.disabled = true;
        try {
            await api('/search/clans', 'POST', {tag: clan.tag, fetch_now: true});
            followBtn.textContent = '已关注此部落';
            followBtn.className = '';
            loadState(false);
        } catch (err) {
            showBannerError(err.message);
            followBtn.disabled = false;
        }
    };
    actions.append(followBtn);
    nameRow.append(nameMain, actions);

    const metaPills = element('div', null, 'cs-profile-meta-pills');
    appendClanMeta(metaPills, clan);
    idCol.append(nameRow);
    if (metaPills.childElementCount) idCol.append(metaPills);
    title.append(idCol);

    banner.append(title);
    card.append(banner);

    const body = element('div', null, inline ? 'cs-detail-body-pad' : '');
    body.append(buildClanStatsGrid(clan));
    if (clan.description) body.append(element('p', clan.description, 'cs-desc'));
    body.append(
        buildClanRequirementRow(clan),
        buildClanWarInfoRow(clan, {showWarLog: Boolean(clan.followed)}),
        buildCapitalSection(clan),
    );

    const members = clan.payload?.member_summary || [];
    if (members.length) {
        const sec = element('section', null, 'cs-section');
        const sHead = element('div', null, 'cs-section-head');
        const h4 = element('h4', '部落成员预览');
        h4.append(element('span', `${members.length} 人`, 'cs-section-badge'));
        sHead.append(h4);
        sec.append(sHead);

        const icons = catalog?.icons || {};
        const wrap = element('div', null, 'table-wrap cs-modal-table-wrap');
        const tbl = element('table', null, 'data-table cs-table');
        const thead = element('thead');
        const tr = element('tr');
        for (const [label, cls] of [
            ['#', ''], ['名称', 'align-left'], ['标签', ''], ['大本', ''],
            ['职位', ''], ['联赛等级', 'align-left'], ['奖杯', ''], ['捐兵', ''], ['收兵', ''], ['操作', ''],
        ]) {
            tr.append(element('th', label, cls));
        }
        thead.append(tr);
        const tbody = element('tbody');
        for (const m of members) {
            const r = element('tr');
            r.append(element('td', String(m.clan_rank)));

            const nameTd = element('td', null, 'align-left');
            const nameBtn = element('button', m.name, 'cs-row-link');
            nameBtn.type = 'button';
            nameBtn.onclick = () => showLookupDetail(lookupPages.clan, 'player', m);
            nameTd.append(nameBtn);
            r.append(nameTd);

            r.append(element('td', null));
            r.lastChild.append(element('code', m.tag));

            const thTd = element('td');
            const thWrap = element('span', null, 'cell-inline');
            const thSrc = icons.town_hall?.[String(m.town_hall)];
            if (thSrc) thWrap.append(imgEl(thSrc, 'cell-icon', `TH${m.town_hall}`));
            thWrap.append(document.createTextNode(String(m.town_hall || 0)));
            thTd.append(thWrap);
            r.append(thTd);

            const roleTd = element('td');
            roleTd.append(element('span', roleLabel(m.role) || '—', `cs-role-pill ${m.role || ''}`));
            r.append(roleTd);

            r.append(
                buildLeagueCell(m),
                element('td', fmtNum(m.trophies)),
                element('td', fmtNum(m.donations)),
                element('td', fmtNum(m.received)),
            );
            const opTd = element('td');
            const detailBtn = element('button', '查看档案', 'plain op-detail');
            detailBtn.type = 'button';
            detailBtn.onclick = () => showLookupDetail(lookupPages.clan, 'player', m);
            opTd.append(detailBtn);
            r.append(opTd);
            tbody.append(r);
        }
        tbl.append(thead, tbody);
        wrap.append(tbl);
        sec.append(wrap);
        body.append(sec);
    }
    card.append(body);
    return card;
}

async function importRecentLookups() {
    const recent = loadRecentLookups();
    let imported = false;
    for (const kind of ['player', 'clan']) {
        const key = kind === 'player' ? 'history' : 'clan_history';
        if (appState?.counts?.[key] == null) continue;
        const marker = kind === 'player' ? STORAGE_HISTORY_IMPORTED : STORAGE_HISTORY_IMPORTED + ':clans';
        try { if (localStorage.getItem(marker)) continue; } catch { return; }
        const items = recent
            .filter(item => item.kind === kind && /^#?[0-9a-z]{3,16}$/i.test(item.tag))
            .slice(0, 6)
            .map(({tag, name}) => ({tag, name: String(name || tag).slice(0, 200)}));
        if (items.length) {
            await api(`/search/history/${kind}s/import`, 'POST', {[`${kind}s`]: items});
            imported = true;
        }
        try { localStorage.setItem(marker, '1'); } catch {}
    }
    if (imported) await loadState();
}

// ---------- Player Detail Renderer (shared by Lookup & Modal) ----------
function unitTile(label, level, maxLevel, iconUrl, extraClass = '') {
    const isMax = maxLevel > 0 && level >= maxLevel;
    const tile = element('div', null, `cs-unit-tile${isMax ? ' is-max' : ''} ${extraClass}`.trim());
    tile.title = `${label} · Lv.${level}${maxLevel > 0 ? ` / ${maxLevel}` : ''}`;
    if (iconUrl) tile.append(imgEl(iconUrl, '', label));
    tile.append(element('span', label, 'cs-unit-tile-name'));
    const lvlText = maxLevel > 0 ? `${level}/${maxLevel}` : `Lv.${level}`;
    tile.append(element('span', lvlText, 'cs-unit-tile-lvl'));
    if (maxLevel > 0) {
        tile.append(progressBar(level, maxLevel, isMax ? 'is-max' : ''));
    }
    return tile;
}

function buildSectionHead(title, count, maxCount = null) {
    const head = element('div', null, 'cs-section-head');
    const h4 = element('h4', title);
    h4.append(element('span', `${count} 项`, 'cs-section-badge'));
    if (maxCount != null && count > 0) {
        const allMax = maxCount === count;
        h4.append(element('span', `满级 ${maxCount} / ${count}`, `cs-section-badge${allMax ? ' is-max' : ''}`));
    }
    head.append(h4);
    return head;
}

function buildPlayerClanHistorySection(player) {
    const sec = element('section', null, 'cs-section cs-clan-history-section');
    const initial = Array.isArray(player.clan_history) ? player.clan_history : null;
    const head = buildSectionHead('历史部落', initial ? initial.length : 0);
    const badge = head.querySelector('.cs-section-badge');
    if (!initial && badge) badge.textContent = '读取中…';
    head.append(element('span', '本地追踪记录', 'muted'));
    sec.append(head);

    const bodyWrap = element('div', null, 'cs-clan-history-body');
    sec.append(bodyWrap);

    const renderItems = (items) => {
        if (badge) badge.textContent = `${items.length} 条`;
        if (!items.length) {
            bodyWrap.replaceChildren(element('p', '暂无本地追踪到的历史部落记录。', 'muted cs-clan-history-empty'));
            return;
        }
        const list = element('div', null, 'cs-clan-history-list');
        for (const item of items) {
            const row = element('div', null, `cs-clan-history-row${item.is_current ? ' is-current' : ''}`);

            const main = element('div', null, 'cs-clan-history-main');
            if (item.clan_badge_url) {
                main.append(imgEl(assetUrl(item.clan_badge_url), 'cs-clan-history-badge', item.clan_name || item.clan_tag));
            } else {
                const ph = element('span', (item.clan_name || item.clan_tag || '?').slice(0, 1), 'cs-clan-history-badge is-placeholder');
                ph.setAttribute('aria-hidden', 'true');
                main.append(ph);
            }

            const info = element('div', null, 'cs-clan-history-info');
            const titleRow = element('div', null, 'cs-clan-history-title');
            const openClan = () => openClanByTag(item.clan_tag, {
                clanName: item.clan_name || item.clan_tag,
                inDb: Boolean(item.clan_in_db),
            });
            const nameBtn = element('button', item.clan_name || item.clan_tag, 'cs-row-link');
            nameBtn.type = 'button';
            nameBtn.title = item.clan_in_db
                ? `点击查看部落详情 ${item.clan_tag}（已关联本地数据库）`
                : `点击查看部落详情 ${item.clan_tag}`;
            nameBtn.onclick = openClan;
            titleRow.append(nameBtn, element('code', item.clan_tag, 'cs-code-pill'));
            if (item.clan_level != null) {
                titleRow.append(element('span', `Lv.${item.clan_level}`, 'cs-lv-pill'));
            }
            titleRow.append(element('span', item.is_current ? '当前所在' : '已离开', `cs-pill ${item.is_current ? 'win' : 'tie'}`));
            if (item.role) {
                titleRow.append(element('span', roleLabel(item.role), `cs-role-pill ${item.role}`));
            }
            info.append(titleRow);

            const meta = element('div', null, 'cs-clan-history-meta');
            const addTime = (label, iso) => {
                if (!iso) return;
                const sp = element('span');
                sp.append(document.createTextNode(`${label} `), element('time', formatDateTime(iso)));
                sp.title = formatDateTime(iso, true);
                meta.append(sp);
            };
            addTime('首次记录', item.first_seen_at);
            if (item.is_current) {
                if (item.last_seen_at && item.last_seen_at !== item.first_seen_at) {
                    addTime('最近确认', item.last_seen_at);
                }
            } else {
                if (item.last_seen_at && item.last_seen_at !== item.first_seen_at) {
                    addTime('最后在队', item.last_seen_at);
                }
                addTime('离开记录', item.left_at);
            }
            if (item.clan_in_db) {
                meta.append(element('span', '本地已收录', 'cs-clan-history-local'));
            }
            info.append(meta);
            main.append(info);

            const actions = element('div', null, 'cs-clan-history-actions');
            const viewBtn = element('button', '查看部落', 'plain op-detail');
            viewBtn.type = 'button';
            viewBtn.onclick = openClan;
            actions.append(viewBtn);

            row.append(main, actions);
            list.append(row);
        }
        bodyWrap.replaceChildren(list);
    };

    if (initial) {
        renderItems(initial);
    } else if (player.tag) {
        bodyWrap.replaceChildren(element('p', '正在读取本地历史部落记录…', 'muted cs-clan-history-empty'));
        api(`/search/history/players/${encodeURIComponent(player.tag)}/clans`)
            .then(res => {
                if (!sec.isConnected) return;
                renderItems(res.clans || []);
            })
            .catch(err => {
                if (!sec.isConnected) return;
                if (badge) badge.textContent = '0 条';
                bodyWrap.replaceChildren(element('p', `读取历史部落失败：${err.message}`, 'muted cs-clan-history-empty'));
            });
    } else {
        renderItems([]);
    }
    return sec;
}

function buildPlayerDetailNode(player, {inline = false} = {}) {
    const card = element('div', null, inline ? 'cs-detail-card' : '');
    const icons = catalog?.icons || {};
    const payload = player.payload || {};

    // Profile Banner Header
    const banner = element('div', null, 'cs-profile-banner cs-player-banner');
    const title = element('div', null, 'cs-detail-title');

    const emblem = element('div', null, 'cs-emblem-frame');
    const thIcon = icons.town_hall?.[String(player.town_hall)];
    if (thIcon) emblem.append(imgEl(thIcon, '', `TH${player.town_hall}`));
    if (player.town_hall) {
        const thBadge = player.town_hall_weapon ? `TH${player.town_hall} ★${player.town_hall_weapon}` : `TH${player.town_hall}`;
        emblem.append(element('span', thBadge, 'cs-emblem-badge'));
        title.append(emblem);
    }

    const idCol = element('div', null, 'cs-profile-id');
    const nameRow = element('div', null, 'cs-profile-name-row cs-player-name-row');
    const nameMain = element('div', null, 'cs-player-name-main');
    if (player.exp_level) nameMain.append(experienceBadge(player.exp_level));
    nameMain.append(element('h3', player.name || player.tag), copyTagButton(player.tag));

    // Group membership action buttons (kept right-aligned on the player name row without wrapping)
    const actions = element('div', null, 'cs-detail-actions cs-player-actions');
    const inGroups = new Set(player.in_groups || []);
    for (const grpObj of groupsList) {
        const grp = grpObj.key;
        const label = grpObj.name;
        const exists = inGroups.has(grp);
        const btn = element('button', exists ? `已在${label}` : `+ ${label}`, exists ? 'plain' : 'accent-outline');
        btn.type = 'button';
        btn.disabled = exists;
        btn.onclick = async () => {
            btn.disabled = true;
            try {
                await api(`/search/players/${grp}`, 'POST', {tag: player.tag, fetch_now: true});
                btn.textContent = `已在${label}`;
                btn.className = 'plain';
                inGroups.add(grp);
                loadState(false);
                if (activeTab === grp || activeTab === 'history') loadPlayers(activeTab);
            } catch (err) {
                showBannerError(err.message);
                btn.disabled = false;
            }
        };
        actions.append(btn);
    }
    nameRow.append(nameMain, actions);

    const metaPills = element('div', null, 'cs-profile-meta-pills');
    if (player.clan_name) {
        const clanChip = element('button', null, 'cs-meta-chip is-clickable');
        clanChip.type = 'button';
        clanChip.title = player.clan_tag
            ? (player.clan_in_db
                ? `点击查看部落详情 ${player.clan_tag}（已关联本地数据库）`
                : `点击查看部落详情 ${player.clan_tag}`)
            : player.clan_name;
        if (player.clan_badge_url) clanChip.append(imgEl(assetUrl(player.clan_badge_url), '', player.clan_name));
        clanChip.append(document.createTextNode(`${player.clan_name}${player.role ? ` · ${roleLabel(player.role)}` : ''}`));
        if (player.clan_tag) {
            clanChip.onclick = () => openClanByTag(player.clan_tag, {
                clanName: player.clan_name,
                inDb: Boolean(player.clan_in_db),
            });
        }
        metaPills.append(clanChip);
    }
    if (player.builder_hall) {
        const bhChip = element('span', null, 'cs-meta-chip');
        const bhIcon = icons.builder_hall?.[String(player.builder_hall)];
        if (bhIcon) bhChip.append(imgEl(bhIcon, '', `BH${player.builder_hall}`));
        bhChip.append(document.createTextNode(`夜本 ${player.builder_hall}`));
        metaPills.append(bhChip);
    }
    if (payload.war_preference) {
        const warIn = payload.war_preference === 'in';
        metaPills.append(element('span', warIn ? '部落战：参战' : '部落战：休战', `cs-meta-chip ${warIn ? 'war-in' : 'war-out'}`));
    }
    appendLabels(metaPills, 'player_labels', payload.labels);
    if (player.source === 'database') metaPills.append(localProfileBadge(player));
    if (player.email) metaPills.append(element('span', `邮箱：${player.email}`, 'cs-meta-chip'));
    if (player.bind_date) metaPills.append(element('span', `绑定：${player.bind_date}`, 'cs-meta-chip'));
    if (player.note) metaPills.append(element('span', `备注：${player.note}`, 'cs-meta-chip'));

    idCol.append(nameRow, metaPills);
    title.append(idCol);
    banner.append(title);
    card.append(banner);

    const body = element('div', null, inline ? 'cs-detail-body-pad' : '');

    if (player.partial) {
        body.append(element('p', '这条旧记录只保存了部分资料。', 'muted'));
        if (player.trophies != null) body.append(element('p', '奖杯 ' + fmtNum(player.trophies)));
        body.append(buildPlayerClanHistorySection(player));
        card.append(body);
        return card;
    }

    // Core Stat Cards (6 primary stats in one row + 3 all-time best stats below)
    const buildStatBox = (s) => {
        const box = element('div', null, 'cs-stat-box');
        if (s.icon) {
            const ic = element('div', null, 'cs-stat-icon');
            ic.append(imgEl(s.icon, '', ''));
            box.append(ic);
        }
        const inner = element('div', null, 'cs-stat-content');
        inner.append(element('span', s.label));
        const valRow = element('div', null, 'cs-stat-val-row');
        const valEl = element('strong', null, s.valIcon ? 'cs-stat-val-with-icon' : '');
        if (s.valIcon) valEl.append(imgEl(s.valIcon, 'cs-stat-inline-icon', ''));
        valEl.append(document.createTextNode(String(s.val ?? '—')));
        valRow.append(valEl);
        if (s.badge) valRow.append(element('span', s.badge, 'cs-stat-rank-pill'));
        inner.append(valRow);
        if (s.sub) inner.append(element('small', s.sub, 'cs-stat-sub'));
        box.append(inner);
        return box;
    };

    const league = playerLeague(player);
    const bbLeagueIcon = icons.builder_league?.[payload.builder_league];
    const primaryStats = [
        {
            label: league.label || '未进入联赛',
            val: fmtNum(player.trophies),
            icon: league.icon,
            valIcon: '/search_icons/clan/info/trophy.png?v=2',
        },
        {
            label: '战星',
            val: fmtNum(player.war_stars),
            icon: '/search_icons/player/info/war_star_icon.svg',
        },
        {
            label: '增援 / 接收',
            val: `${fmtNum(player.donations)} / ${fmtNum(player.received)}`,
            icon: '/search_icons/player/info/donation_icon.svg',
        },
        {
            label: '进攻 / 防守',
            val: `${fmtNum(player.attack_wins)} / ${fmtNum(player.defense_wins)}`,
            icon: '/search_icons/player/info/attack_icon.svg',
        },
        {
            label: translated('builder_league', payload.builder_league) || '夜世界联赛',
            val: fmtNum(player.builder_base_trophies),
            icon: bbLeagueIcon || '/search_icons/player/info/builder_base_icon.png?v=2',
            valIcon: bbLeagueIcon ? '/search_icons/player/info/builder_base_icon.png?v=2' : '',
        },
        {
            label: '都城贡献',
            val: fmtNum(player.capital_gold),
            icon: '/search_icons/player/info/capital_gold.png?v=2',
        },
    ];
    const primaryGrid = element('div', null, 'cs-stat-grid cs-player-stats-primary');
    for (const s of primaryStats) primaryGrid.append(buildStatBox(s));
    body.append(primaryGrid);

    const legendStats = payload.legend_statistics || {};
    const bestSeason = legendStats.best_season || null;
    const bestBbSeason = legendStats.best_builder_base_season || null;
    const formatBestSeasonSub = (season) => {
        if (!season) return '';
        const parts = [];
        if (season.id) parts.push(`${season.id} 赛季`);
        if (season.trophies != null) parts.push(`${fmtNum(season.trophies)} 杯`);
        return parts.join(' · ');
    };
    const bestStats = [
        {
            label: '家乡历史最佳',
            val: fmtNum(player.best_trophies),
            icon: '/search_icons/clan/info/trophy.png?v=2',
            badge: bestSeason?.rank != null ? `排名 #${fmtNum(bestSeason.rank)}` : '',
            sub: formatBestSeasonSub(bestSeason),
        },
        {
            label: '传奇奖杯',
            val: fmtNum(player.legend_trophies || 0),
            icon: '/search_icons/player/info/legend_trophies.png?v=2',
        },
        {
            label: '夜世界历史最佳',
            val: fmtNum(player.best_builder_base_trophies),
            icon: '/search_icons/player/info/builder_base_icon.png?v=2',
            badge: bestBbSeason?.rank != null ? `排名 #${fmtNum(bestBbSeason.rank)}` : '',
            sub: formatBestSeasonSub(bestBbSeason),
        },
    ];
    const bestWrap = element('div', null, 'cs-best-stats-wrap');
    bestWrap.append(element('div', '历史最佳', 'cs-stat-row-title'));
    const bestGrid = element('div', null, 'cs-stat-grid cs-player-stats-best');
    for (const s of bestStats) bestGrid.append(buildStatBox(s));
    bestWrap.append(bestGrid);
    body.append(bestWrap);

    // Home Heroes Showcase Cards (with currently equipped gear)
    const heroesMap = payload.heroes || {};
    const equipMap = payload.equipments || {};
    const equippedByHero = payload.equipped || {};
    const heroNames = [...new Set([...(catalog?.heroes || []).map(h => h.key), ...Object.keys(heroesMap)])];
    const heroItems = heroNames.filter(k => heroesMap[k]?.level > 0);
    if (heroItems.length) {
        const sec = element('section', null, 'cs-section');
        const maxHeroes = heroItems.filter(k => heroesMap[k].max_level > 0 && heroesMap[k].level >= heroesMap[k].max_level).length;
        const head = buildSectionHead(`家乡英雄 · 总等级 ${player.home_heroes_sum || 0}`, heroItems.length, maxHeroes);
        sec.append(head);

        const grid = element('div', null, 'cs-hero-grid');
        for (const name of heroItems) {
            const h = heroesMap[name];
            const isMax = h.max_level > 0 && h.level >= h.max_level;
            const hCard = element('div', null, `cs-hero-card${isMax ? ' is-max' : ''}`);
            const top = element('div', null, 'cs-hero-top');
            if (icons.heroes?.[name]) top.append(imgEl(icons.heroes[name], 'cs-hero-portrait', metricLabel(`heroes.${name}`)));
            const meta = element('div', null, 'cs-hero-meta');
            const nRow = element('div', null, 'cs-hero-name-row');
            nRow.append(
                element('strong', metricLabel(`heroes.${name}`)),
                element('span', h.max_level > 0 ? `${h.level}/${h.max_level}` : `Lv.${h.level}`, 'cs-lvl-tag'),
            );
            meta.append(nRow, progressBar(h.level, h.max_level, isMax ? 'is-max' : ''));
            top.append(meta);
            hCard.append(top);

            const gears = equippedByHero[name] || [];
            if (gears.length) {
                const gRow = element('div', null, 'cs-hero-gears');
                for (const gName of gears) {
                    const gData = equipMap[gName];
                    const gChip = element('span', null, 'cs-hero-gear-chip');
                    const gLabel = metricLabel(`equipments.${gName}`);
                    if (icons.equipments?.[gName]) gChip.append(imgEl(icons.equipments[gName], '', gLabel));
                    gChip.append(document.createTextNode(gData ? `${gLabel} ${gData.level}` : gLabel));
                    gRow.append(gChip);
                }
                hCard.append(gRow);
            }
            grid.append(hCard);
        }
        sec.append(grid);
        body.append(sec);
    }

    // Hero Equipment grouped by hero
    const equippedSet = new Set(Object.values(equippedByHero).flat());
    const unlockedEquips = Object.entries(equipMap).filter(([, e]) => e?.level > 0);
    if (unlockedEquips.length) {
        const sec = element('section', null, 'cs-section');
        const maxEquips = unlockedEquips.filter(([, e]) => e.max_level > 0 && e.level >= e.max_level).length;
        sec.append(buildSectionHead('英雄装备', unlockedEquips.length, maxEquips));

        const groupsWrap = element('div', null, 'cs-equip-groups');
        const usedKeys = new Set();

        const makeEquipItem = (key, label, e) => {
            const isEq = equippedSet.has(key);
            const isMax = e.max_level > 0 && e.level >= e.max_level;
            const item = element('div', null, `cs-equip-item${isEq ? ' is-equipped' : isMax ? ' is-max' : ''}`);
            item.title = `${label} · ${e.level}/${e.max_level || '?'}${isEq ? '（当前佩戴）' : ''}`;
            if (icons.equipments?.[key]) item.append(imgEl(icons.equipments[key], '', label));
            const info = element('div', null, 'cs-equip-info');
            info.append(element('span', label, 'cs-equip-name'));
            const lvl = element('span', `${e.level}/${e.max_level || '?'}${isEq ? ' · 佩戴中' : ''}`, 'cs-equip-lvl');
            info.append(lvl);
            item.append(info);
            return item;
        };

        for (const group of (catalog?.equipment_by_hero || [])) {
            const owned = group.items.filter(it => equipMap[it.key]?.level > 0);
            if (!owned.length) continue;
            const gBox = element('div', null, 'cs-equip-group');
            const h5 = element('h5');
            if (icons.heroes?.[group.hero]) h5.append(imgEl(icons.heroes[group.hero], '', group.hero_label));
            h5.append(document.createTextNode(group.hero_label));
            gBox.append(h5);
            const gGrid = element('div', null, 'cs-equip-list');
            for (const it of owned) {
                usedKeys.add(it.key);
                gGrid.append(makeEquipItem(it.key, it.label, equipMap[it.key]));
            }
            gBox.append(gGrid);
            groupsWrap.append(gBox);
        }
        const extra = Object.keys(equipMap).filter(k => !usedKeys.has(k) && equipMap[k]?.level > 0);
        if (extra.length) {
            const gBox = element('div', null, 'cs-equip-group');
            gBox.append(element('h5', '其他 / 新增装备'));
            const gGrid = element('div', null, 'cs-equip-list');
            for (const k of extra) gGrid.append(makeEquipItem(k, k, equipMap[k]));
            gBox.append(gGrid);
            groupsWrap.append(gBox);
        }
        sec.append(groupsWrap);
        body.append(sec);
    }

    // Pets
    const petsMap = payload.pets || {};
    const petNames = [...new Set([...(catalog?.pets || []).map(p => p.key), ...Object.keys(petsMap)])]
        .filter(k => petsMap[k]?.level > 0);
    if (petNames.length) {
        const sec = element('section', null, 'cs-section');
        const maxCnt = petNames.filter(k => petsMap[k].max_level > 0 && petsMap[k].level >= petsMap[k].max_level).length;
        sec.append(buildSectionHead('战宠', petNames.length, maxCnt));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const name of petNames) {
            const p = petsMap[name];
            grid.append(unitTile(metricLabel(`pets.${name}`), p.level, p.max_level, icons.pets?.[name]));
        }
        sec.append(grid);
        body.append(sec);
    }

    // Active Super Troops (if any)
    const superMap = payload.super_troops || {};
    const activeSupers = Object.entries(superMap).filter(([, s]) => s?.active);
    if (activeSupers.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(buildSectionHead('当前已强化超级兵', activeSupers.length));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const [name, s] of activeSupers) {
            grid.append(unitTile(metricLabel(`super_troops.${name}`), s.level, s.max_level, icons.super_troops?.[name], 'is-super'));
        }
        sec.append(grid);
        body.append(sec);
    }

    // Home Troops & Siege Machines
    const troopsMap = payload.troops || {};
    const allTroopNames = [...new Set([...(catalog?.troops || []).map(t => t.key), ...Object.keys(troopsMap)])]
        .filter(k => troopsMap[k]?.level > 0);
    const regularTroops = allTroopNames.filter(k => !SIEGE_MACHINE_SET.has(k));
    const siegeTroops = allTroopNames.filter(k => SIEGE_MACHINE_SET.has(k));

    if (regularTroops.length) {
        const sec = element('section', null, 'cs-section');
        const maxCnt = regularTroops.filter(k => troopsMap[k].max_level > 0 && troopsMap[k].level >= troopsMap[k].max_level).length;
        sec.append(buildSectionHead('家乡兵种', regularTroops.length, maxCnt));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const name of regularTroops) {
            const t = troopsMap[name];
            grid.append(unitTile(metricLabel(`troops.${name}`), t.level, t.max_level, icons.troops?.[name]));
        }
        sec.append(grid);
        body.append(sec);
    }

    if (siegeTroops.length) {
        const sec = element('section', null, 'cs-section');
        const maxCnt = siegeTroops.filter(k => troopsMap[k].max_level > 0 && troopsMap[k].level >= troopsMap[k].max_level).length;
        sec.append(buildSectionHead('攻城机器', siegeTroops.length, maxCnt));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const name of siegeTroops) {
            const t = troopsMap[name];
            grid.append(unitTile(metricLabel(`troops.${name}`), t.level, t.max_level, icons.troops?.[name]));
        }
        sec.append(grid);
        body.append(sec);
    }

    // Spells
    const spellsMap = payload.spells || {};
    const spellNames = [...new Set([...(catalog?.spells || []).map(s => s.key), ...Object.keys(spellsMap)])]
        .filter(k => spellsMap[k]?.level > 0);
    if (spellNames.length) {
        const sec = element('section', null, 'cs-section');
        const maxCnt = spellNames.filter(k => spellsMap[k].max_level > 0 && spellsMap[k].level >= spellsMap[k].max_level).length;
        sec.append(buildSectionHead('法术', spellNames.length, maxCnt));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const name of spellNames) {
            const s = spellsMap[name];
            grid.append(unitTile(metricLabel(`spells.${name}`), s.level, s.max_level, icons.spells?.[name]));
        }
        sec.append(grid);
        body.append(sec);
    }

    // Builder Base
    const bhMap = payload.builder_heroes || {};
    const btMap = payload.builder_troops || {};
    const bhNames = Object.keys(bhMap).filter(k => bhMap[k]?.level > 0);
    const btNames = [...new Set([...(catalog?.builder_troops || []).map(t => t.key), ...Object.keys(btMap)])]
        .filter(k => btMap[k]?.level > 0);
    if (bhNames.length || btNames.length) {
        const sec = element('section', null, 'cs-section');
        const total = bhNames.length + btNames.length;
        const maxCnt =
            bhNames.filter(k => bhMap[k].max_level > 0 && bhMap[k].level >= bhMap[k].max_level).length
            + btNames.filter(k => btMap[k].max_level > 0 && btMap[k].level >= btMap[k].max_level).length;
        sec.append(buildSectionHead(`夜世界 · 英雄总和 ${player.builder_heroes_sum || 0}`, total, maxCnt));
        const grid = element('div', null, 'cs-unit-tiles');
        for (const name of bhNames) {
            const h = bhMap[name];
            grid.append(unitTile(metricLabel(`builder_heroes.${name}`), h.level, h.max_level, icons.builder_heroes?.[name]));
        }
        for (const name of btNames) {
            const t = btMap[name];
            grid.append(unitTile(metricLabel(`builder_troops.${name}`), t.level, t.max_level, icons.builder_troops?.[name]));
        }
        sec.append(grid);
        body.append(sec);
    }

    // Achievements
    const achMap = payload.achievements || {};
    const achEntries = Object.entries(achMap);
    if (achEntries.length) {
        const sec = element('section', null, 'cs-section');
        const det = document.createElement('details');
        det.className = 'cs-ach-details';
        const fullStarCount = achEntries.filter(([, v]) => (v.stars || 0) >= 3).length;
        const sum = element('summary');
        sum.append(
            document.createTextNode('玩家成就'),
            element('span', `${achEntries.length} 项`, 'cs-section-badge'),
            element('span', `三星达成 ${fullStarCount}`, 'cs-section-badge is-max'),
        );
        det.append(sum);

        const grid = element('div', null, 'cs-ach-grid');
        for (const [k, v] of achEntries) {
            const item = element('div', null, 'cs-ach-item');
            const left = element('div', null, 'cs-ach-left');
            left.append(element('span', metricLabel(`achievements.${k}`), 'cs-ach-name'));
            const starsCount = Math.max(0, Math.min(3, Number(v.stars || 0)));
            const stars = element('span', null, 'cs-ach-stars');
            if (starsCount > 0) stars.append(element('b', '★'.repeat(starsCount)));
            if (starsCount < 3) stars.append(document.createTextNode('★'.repeat(3 - starsCount)));
            left.append(stars);
            item.append(left, element('strong', fmtNum(v.value)));
            grid.append(item);
        }
        det.append(grid);
        sec.append(det);
        body.append(sec);
    }

    // Tracked Clan History (local database records)
    body.append(buildPlayerClanHistorySection(player));

    card.append(body);
    return card;
}

function openPlayerDetailDialog(player) {
    byId('player-detail-dialog').setAttribute('aria-label', `玩家详情 · ${player.name || player.tag}`);
    byId('pd-body').replaceChildren(buildPlayerDetailNode(player));
    openDialog('player-detail-dialog');
}

// ---------- Players Table (all built-in & custom groups) ----------
async function loadPlayers(group) {
    ensureGroupState(group);
    try {
        const path = group === 'history' ? '/search/history/players' : `/search/players/${encodeURIComponent(group)}`;
        const res = await api(path);
        playersCache[group] = res.players || [];
        const tags = new Set(playersCache[group].map(p => p.tag));
        for (const tag of playerPicked[group]) {
            if (!tags.has(tag)) playerPicked[group].delete(tag);
        }
        if (group === 'history') {
            byId('cnt-history').textContent = playersCache[group].length;
            if (playersCache[group].some(p => !p.payload)) {
                showBannerError('请重启本机控制台服务并刷新页面，加载已保存的玩家详情。');
                for (const p of playersCache[group]) if (!p.payload) p.partial = true;
            }
        }
        renderPlayersTable(group);
    } catch (err) {
        showBannerError(err.message);
    }
}

function configurePlayerTable(group) {
    ensureGroupState(group);
    byId('btn-player-trends').disabled = true;
    byId('players-table').hidden = true;
    byId('players-empty').hidden = true;
    const groupObj = getGroupObj(group);
    byId('cs-title').textContent = groupTitle(group);
    const isCustom = Boolean(groupObj && !groupObj.is_system);
    byId('btn-rename-group').hidden = !isCustom;
    byId('btn-delete-group').hidden = !isCustom;
    const isHistory = group === 'history';
    for (const id of ['btn-player-wars', 'btn-import-players', 'btn-update-players', 'btn-player-trends', 'btn-add-player']) {
        byId(id).hidden = isHistory;
    }
    byId('players-empty').querySelector('.cs-empty-actions').hidden = isHistory;
    const isMyPlayer = group === 'my_player';
    byId('btn-import-workbench').hidden = !isMyPlayer;
    byId('empty-import-workbench').hidden = !isMyPlayer;
}

function renderPlayersTable(group) {
    if (group !== activeTab) return;
    const isHistory = group === 'history';
    const query = byId('players-search').value.trim().toLowerCase();
    const list = playersCache[group] || [];

    const visible = list.filter(p => {
        if (!query) return true;
        return [p.name, p.tag, p.clan_name, p.clan_tag, p.email, p.note].some(v => String(v || '').toLowerCase().includes(query));
    });

    const sortState = playerSort[group];
    visible.sort((a, b) => compareSortValues(
        sortState.key,
        metricValue(a, sortState.key),
        metricValue(b, sortState.key),
        sortState.asc,
    ));

    const cols = getColumns(group);
    const extraCols = cols.filter(c => c !== 'name');
    const icons = catalog?.icons || {};
    const picked = playerPicked[group];

    // Header
    const headRow = element('tr');
    const thPick = element('th', null, 'col-pick');
    const allChecked = visible.length > 0 && visible.every(p => picked.has(p.tag));
    thPick.append(checkbox('全选玩家', allChecked, checked => {
        for (const p of visible) {
            if (checked) picked.add(p.tag);
            else picked.delete(p.tag);
        }
        renderPlayersTable(group);
    }));
    headRow.append(thPick);

    const thName = element('th', '玩家', `align-left col-sticky-name sortable${sortState.key === 'name' ? ' is-sorted' : ''}`);
    if (sortState.key === 'name') thName.append(document.createTextNode(sortState.asc ? ' ↑' : ' ↓'));
    thName.onclick = () => {
        if (sortState.key === 'name') sortState.asc = !sortState.asc;
        else { sortState.key = 'name'; sortState.asc = true; }
        renderPlayersTable(group);
    };
    headRow.append(thName);

    for (const col of extraCols) {
        const isSorted = sortState.key === col;
        const th = element('th', null, `sortable${isSorted ? ' is-sorted' : ''}${col === 'clan_name' || col === 'league_name' || col === 'email' || col === 'note' ? ' align-left' : ''}`);
        const label = metricLabel(col);
        const iconSrc = colIconSrc(col, icons);
        if (iconSrc) {
            th.append(imgEl(iconSrc, 'col-icon', label));
            th.title = label;
        } else {
            th.textContent = label;
        }
        if (isSorted) {
            th.append(document.createTextNode(sortState.asc ? ' ↑' : ' ↓'));
        }
        th.onclick = () => {
            if (sortState.key === col) sortState.asc = !sortState.asc;
            else { sortState.key = col; sortState.asc = col === 'tag' || col === 'clan_name' || col === 'league_name'; }
            renderPlayersTable(group);
        };
        headRow.append(th);
    }
    headRow.append(element('th', '操作'));
    byId('players-thead').replaceChildren(headRow);

    // Body
    const frag = document.createDocumentFragment();
    for (const p of visible) {
        const tr = element('tr', null, picked.has(p.tag) ? 'chosen' : '');

        const pickTd = element('td', null, 'col-pick');
        pickTd.append(checkbox(`勾选 ${p.name || p.tag}`, picked.has(p.tag), checked => {
            if (checked) picked.add(p.tag);
            else picked.delete(p.tag);
            renderPlayersTable(group);
        }));
        tr.append(pickTd);

        // Sticky Identity Cell
        const nameTd = element('td', null, 'align-left col-sticky-name');
        const idWrap = element('div', null, 'cs-row-identity');
        const thSrc = icons.town_hall?.[String(p.town_hall)];
        if (thSrc) idWrap.append(imgEl(thSrc, '', ''));
        const nameBtn = element('button', p.name || '(未同步)', 'cs-row-link');
        nameBtn.type = 'button';
        nameBtn.onclick = () => openPlayerDetailDialog(isHistory ? p : {...p, in_groups: [group]});
        idWrap.append(nameBtn);
        nameTd.append(idWrap);
        tr.append(nameTd);

        for (const col of extraCols) {
            tr.append(buildPlayerCell(p, col, icons));
        }

        const opTd = element('td');
        const ops = element('div', null, 'row-ops');
        const btnDetail = element('button', '详情', 'plain op-detail');
        btnDetail.type = 'button';
        btnDetail.onclick = nameBtn.onclick;
        ops.append(btnDetail);

        if (group === 'my_player') {
            const btnEdit = element('button', '编辑', 'plain');
            btnEdit.type = 'button';
            btnEdit.onclick = () => openPlayerForm('edit', group, p);
            ops.append(btnEdit);
        }

        if (!isHistory) {
            const btnDel = element('button', '删除', 'plain op-del');
            btnDel.type = 'button';
            btnDel.onclick = async () => {
                if (!confirm(`确定删除 ${p.name || p.tag} (${p.tag}) 吗？`)) return;
                try {
                    await api(`/search/players/${group}/${encodeURIComponent(p.tag)}`, 'DELETE');
                    picked.delete(p.tag);
                    await loadPlayers(group);
                    loadState(false);
                } catch (err) {
                    showBannerError(err.message);
                }
            };
            ops.append(btnDel);
        }
        opTd.append(ops);
        tr.append(opTd);

        frag.append(tr);
    }
    byId('players-tbody').replaceChildren(frag);

    const hasRows = visible.length > 0;
    byId('players-table').hidden = !hasRows;
    byId('players-empty').hidden = hasRows;
    if (!hasRows) {
        byId('players-empty-title').textContent = list.length ? '没有匹配的玩家' : '暂无玩家';
    }
    byId('players-count-meta').textContent = list.length === visible.length
        ? `${list.length} 人`
        : `${visible.length} / ${list.length} 人`;

    const foot = byId('players-foot');
    foot.classList.toggle('has-selection', picked.size > 0);
    const overLimit = !isHistory && picked.size > TREND_LIMIT;
    byId('players-selected-meta').textContent = `已选 ${picked.size} 个`
        + (overLimit ? `，趋势图最多支持 ${TREND_LIMIT} 名玩家` : '');
    byId('btn-player-trends').disabled = isHistory || !picked.size || overLimit;
    byId('players-clear-pick').disabled = picked.size === 0;
}

function colIconSrc(col, icons) {
    if (!col.includes('.')) return '';
    const [cat, name] = splitMetric(col);
    return icons?.[cat]?.[name] || '';
}

function buildLeagueCell(item) {
    const td = element('td', null, 'align-left');
    const {label: name, icon: iconSrc} = playerLeague(item);
    const wrap = element('span', null, `cell-inline${name ? '' : ' muted'}`);
    wrap.append(imgEl(iconSrc, 'cell-icon', name || '未排名'));
    wrap.append(document.createTextNode(name || '未排名'));
    td.append(wrap);
    return td;
}

function buildPlayerCell(p, col, icons) {
    const td = element('td');
    if (p.partial && p[col] == null) return element('td', '—');
    if (col === 'name') {
        td.className = 'align-left';
        td.append(element('strong', p.name || '(未同步)'));
        return td;
    }
    if (col === 'tag') {
        const val = p.tag;
        if (!val) { td.textContent = '—'; return td; }
        td.append(element('code', val));
        return td;
    }
    if (col === 'clan_tag') {
        const val = p.clan_tag;
        if (!val) { td.textContent = '—'; return td; }
        const btn = element('button', null, 'cs-row-link cs-clan-tag-link');
        btn.type = 'button';
        btn.title = p.clan_in_db
            ? `点击查看部落详情 ${val}（已关联本地数据库）`
            : `点击查看部落详情 ${val}`;
        btn.append(element('code', val));
        btn.onclick = () => openClanByTag(val, {clanName: p.clan_name || '', inDb: Boolean(p.clan_in_db)});
        td.append(btn);
        return td;
    }
    if (col === 'town_hall') {
        const wrap = element('span', null, 'cell-inline');
        const src = icons.town_hall?.[String(p.town_hall)];
        if (src) wrap.append(imgEl(src, 'cell-icon', ''));
        wrap.append(document.createTextNode(String(p.town_hall || 0)));
        td.append(wrap);
        return td;
    }
    if (col === 'builder_hall') {
        const wrap = element('span', null, 'cell-inline');
        const src = icons.builder_hall?.[String(p.builder_hall)];
        if (src) wrap.append(imgEl(src, 'cell-icon', ''));
        wrap.append(document.createTextNode(String(p.builder_hall || 0)));
        td.append(wrap);
        return td;
    }
    if (col === 'clan_name') {
        td.className = 'align-left';
        if (!p.clan_name) { td.textContent = '—'; return td; }
        if (p.clan_tag) {
            const btn = element('button', null, 'cs-row-link cs-clan-link');
            btn.type = 'button';
            btn.title = p.clan_in_db
                ? `点击查看部落详情 ${p.clan_tag}（已关联本地数据库）`
                : `点击查看部落详情 ${p.clan_tag}`;
            if (p.clan_badge_url) btn.append(imgEl(assetUrl(p.clan_badge_url), 'cell-icon', ''));
            btn.append(element('span', p.clan_name));
            btn.onclick = () => openClanByTag(p.clan_tag, {clanName: p.clan_name, inDb: Boolean(p.clan_in_db)});
            td.append(btn);
            return td;
        }
        const wrap = element('span', null, 'cell-inline');
        if (p.clan_badge_url) wrap.append(imgEl(assetUrl(p.clan_badge_url), 'cell-icon', ''));
        wrap.append(document.createTextNode(p.clan_name));
        td.append(wrap);
        return td;
    }
    if (col === 'role') {
        if (!p.role) { td.textContent = '—'; return td; }
        td.append(element('span', roleLabel(p.role), `cs-role-pill ${p.role}`));
        return td;
    }
    if (col === 'league_name') {
        return buildLeagueCell(p);
    }
    if (col === 'email' || col === 'note') {
        td.className = 'align-left';
        td.textContent = p[col] || '—';
        return td;
    }
    if (col === 'created_at' || col === 'updated_at') {
        const val = p[col];
        td.className = 'cs-time-cell';
        td.textContent = formatDateTime(val);
        if (val) td.title = formatDateTime(val, true);
        return td;
    }
    const entry = metricEntry(p, col);
    if (entry && !col.startsWith('achievements.')) {
        const lvl = entry.level ?? 0;
        const max = entry.max_level ?? 0;
        if (lvl === 0) {
            td.append(element('span', '—', 'cs-cell-zero'));
        } else if (max > 0 && lvl >= max) {
            const sp = element('span', String(lvl), 'cs-cell-max');
            sp.title = `已满级 (${lvl}/${max})`;
            td.append(sp);
        } else {
            td.textContent = String(lvl);
            if (max > 0) td.title = `${lvl}/${max}`;
        }
        return td;
    }
    const val = metricValue(p, col);
    td.textContent = typeof val === 'number' ? fmtNum(val) : (val || '—');
    return td;
}

// ---------- Add/Edit Player Form ----------
function openPlayerForm(mode, group, player = null) {
    playerFormCtx = {mode, group, oldTag: player?.tag || null};
    byId('pf-title').textContent = mode === 'edit' ? '编辑玩家信息' : `添加到「${groupTitle(group)}」`;
    byId('pf-tag').value = player?.tag || '';
    byId('pf-email').value = player?.email || '';
    byId('pf-bind-date').value = player?.bind_date || '';
    byId('pf-note').value = player?.note || '';
    byId('pf-my-extra').hidden = group !== 'my_player';
    byId('pf-fetch-row').hidden = mode === 'edit';
    byId('pf-feedback').hidden = true;
    openDialog('player-form-dialog');
}

async function submitPlayerForm(evt) {
    evt.preventDefault();
    const fb = byId('pf-feedback');
    fb.hidden = true;
    const submit = byId('pf-submit');
    submit.disabled = true;
    const tag = byId('pf-tag').value.trim();
    const email = byId('pf-email').value.trim() || null;
    const bind_date = byId('pf-bind-date').value.trim() || null;
    const note = byId('pf-note').value.trim() || null;

    try {
        if (playerFormCtx.mode === 'add') {
            const res = await api(`/search/players/${playerFormCtx.group}`, 'POST', {
                tag,
                email: playerFormCtx.group === 'my_player' ? email : null,
                bind_date: playerFormCtx.group === 'my_player' ? bind_date : null,
                note: playerFormCtx.group === 'my_player' ? note : null,
                fetch_now: byId('pf-fetch-now').checked,
            });
            if (res.warning) showBannerError(res.warning);
        } else {
            const res = await api(`/search/players/${playerFormCtx.group}/${encodeURIComponent(playerFormCtx.oldTag)}`, 'PUT', {
                new_tag: tag,
                email,
                bind_date,
                note,
            });
            if (res.warning) showBannerError(res.warning);
        }
        closeDialog('player-form-dialog');
        await loadPlayers(playerFormCtx.group);
        loadState(false);
    } catch (err) {
        fb.textContent = err.message;
        fb.hidden = false;
    } finally {
        submit.disabled = false;
    }
}

// ---------- Custom Group Form ----------
function openGroupForm(mode, key = null) {
    groupFormCtx = {mode, key};
    byId('gf-title').textContent = mode === 'rename' ? '重命名自定义分组' : '新建自定义分组';
    byId('gf-name').value = mode === 'rename' ? groupTitle(key) : '';
    byId('gf-feedback').hidden = true;
    openDialog('group-form-dialog');
    byId('gf-name').focus();
}

async function submitGroupForm(evt) {
    evt.preventDefault();
    const fb = byId('gf-feedback');
    fb.hidden = true;
    const name = byId('gf-name').value.trim();
    if (!name) return;
    byId('gf-submit').disabled = true;
    try {
        if (groupFormCtx.mode === 'create') {
            const res = await api('/search/groups', 'POST', {name});
            renderState(res.state);
            closeDialog('group-form-dialog');
            location.hash = `#${res.group.key}`;
        } else {
            const res = await api(`/search/groups/${encodeURIComponent(groupFormCtx.key)}`, 'PATCH', {name});
            renderState(res.state);
            closeDialog('group-form-dialog');
            if (activeTab === groupFormCtx.key) renderPlayersTable(activeTab);
        }
    } catch (err) {
        fb.textContent = err.message;
        fb.hidden = false;
    } finally {
        byId('gf-submit').disabled = false;
    }
}

async function handleDeleteGroup() {
    const group = activeTab;
    const obj = getGroupObj(group);
    if (!obj || obj.is_system) return;
    if (!confirm(`确定删除自定义分组「${obj.name}」吗？该分组下的玩家列表和历史快照也会一并清除。`)) return;
    showBannerError('');
    try {
        const res = await api(`/search/groups/${encodeURIComponent(group)}`, 'DELETE');
        delete playersCache[group];
        delete playerPicked[group];
        delete playerSort[group];
        renderState(res.state);
        location.hash = '#my_player';
    } catch (err) {
        showBannerError(err.message);
    }
}

// ---------- Bulk Import Players ----------
function updateBulkImportPreview() {
    const text = byId('ir-text').value;
    const matches = new Set((text.match(/#[0-9A-Za-z]{3,16}/g) || []).map(t => t.toUpperCase()));
    byId('ir-preview').textContent = `已识别 ${matches.size} 个`;
}

async function submitImportPlayers(evt) {
    evt.preventDefault();
    if (!isGroupTab(activeTab)) return;
    const targetGroup = activeTab;
    const text = byId('ir-text').value.trim();
    const fb = byId('ir-feedback');
    fb.hidden = true;
    if (!text) {
        fb.textContent = '请先选择文件或粘贴玩家标签。';
        fb.className = 'dialog-feedback error';
        fb.hidden = false;
        return;
    }
    byId('ir-submit').disabled = true;
    try {
        const res = await api(`/search/players/${encodeURIComponent(targetGroup)}/import`, 'POST', {text});
        fb.textContent = `导入到「${groupTitle(targetGroup)}」完成：新增 ${res.added} 个，跳过重复/无效 ${res.skipped} 个。`;
        fb.className = 'dialog-feedback ok';
        fb.hidden = false;
        await loadPlayers(targetGroup);
        loadState(false);
    } catch (err) {
        fb.textContent = err.message;
        fb.className = 'dialog-feedback error';
        fb.hidden = false;
    } finally {
        byId('ir-submit').disabled = false;
    }
}

// ---------- Import from Workbench Devices ----------
let wbDevices = [];
let wbPicked = new Map();

function wbFilterValue() {
    return byId('wb-device-filter').value || '__all__';
}

function wbVisibleDevices() {
    const f = wbFilterValue();
    return f === '__all__' ? wbDevices : wbDevices.filter(d => d.serial === f);
}

function wbAccountNote(dev, acc) {
    const label = acc.name || acc.village || '';
    const devLabel = dev.model || dev.serial;
    if (label && devLabel && label !== devLabel) return `${devLabel} · ${label}`;
    return label || devLabel || '';
}

function updateWorkbenchPickedSummary() {
    const n = wbPicked.size;
    byId('wb-picked-count').textContent = `已选 ${n} 个`;
    const btn = byId('wb-submit');
    btn.disabled = n === 0;
    btn.textContent = n > 0 ? `导入到我的玩家 (${n})` : '导入到我的玩家';
}

function renderWorkbenchDevices() {
    const listEl = byId('wb-device-list');
    const devices = wbVisibleDevices();
    if (!devices.length) {
        listEl.replaceChildren(element('div', '工作台暂无已登记的设备。请先在工作台连接并扫描设备账号。', 'cs-wb-empty'));
        updateWorkbenchPickedSummary();
        return;
    }

    const icons = catalog?.icons || {};
    const frag = document.createDocumentFragment();
    for (const dev of devices) {
        const card = element('div', null, 'cs-wb-device');
        const head = element('div', null, 'cs-wb-device-head');

        const importable = dev.accounts.filter(a => a.valid_tag && !a.already_in_group);
        const pickedInDev = importable.filter(a => wbPicked.has(a.tag));
        const allPicked = importable.length > 0 && pickedInDev.length === importable.length;
        const somePicked = pickedInDev.length > 0 && pickedInDev.length < importable.length;

        const devCb = document.createElement('input');
        devCb.type = 'checkbox';
        devCb.checked = allPicked;
        devCb.indeterminate = somePicked;
        devCb.disabled = importable.length === 0;
        devCb.setAttribute('aria-label', `全选设备 ${dev.model || dev.serial}`);
        devCb.onchange = () => {
            for (const acc of importable) {
                if (devCb.checked) wbPicked.set(acc.tag, {tag: acc.tag, note: wbAccountNote(dev, acc)});
                else wbPicked.delete(acc.tag);
            }
            renderWorkbenchDevices();
        };

        const titleWrap = element('div', null, 'cs-wb-device-title');
        titleWrap.append(element('strong', dev.model || dev.serial));
        if (dev.model && dev.model !== dev.serial) {
            titleWrap.append(element('code', dev.serial));
        }

        const metaParts = [`${dev.account_count} 个账号`];
        if (dev.new_count > 0) metaParts.push(`${dev.new_count} 个可导入`);
        else if (dev.valid_count > 0) metaParts.push('均已导入');
        const meta = element('span', metaParts.join(' · '), 'cs-wb-device-meta');

        head.append(devCb, titleWrap, meta);
        card.append(head);

        if (!dev.accounts.length) {
            card.append(element('div', '该设备尚未扫描账号', 'cs-wb-empty'));
            frag.append(card);
            continue;
        }

        const rows = element('div', null, 'cs-wb-accounts');
        for (const acc of dev.accounts) {
            const canPick = acc.valid_tag && !acc.already_in_group;
            const row = element('label', null, `cs-wb-acc-row${canPick ? '' : ' is-disabled'}`);

            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.disabled = !canPick;
            cb.checked = canPick && wbPicked.has(acc.tag);
            if (canPick) {
                cb.onchange = () => {
                    if (cb.checked) wbPicked.set(acc.tag, {tag: acc.tag, note: wbAccountNote(dev, acc)});
                    else wbPicked.delete(acc.tag);
                    renderWorkbenchDevices();
                };
            }

            const main = element('div', null, 'cs-wb-acc-main');
            if (acc.town_hall) {
                const thSrc = icons.town_hall?.[String(acc.town_hall)];
                if (thSrc) main.append(imgEl(thSrc, 'cs-wb-acc-th', `TH${acc.town_hall}`));
            }
            const displayName = acc.name || acc.village || '(未命名)';
            main.append(element('span', displayName, 'cs-wb-acc-name'));
            if (acc.village && acc.name && acc.village !== acc.name) {
                main.append(element('span', acc.village, 'cs-wb-acc-sub'));
            }

            row.append(cb, main);
            if (acc.tag) {
                row.append(element('code', acc.tag, 'cs-wb-acc-tag'));
            }
            if (acc.already_in_group) {
                row.append(element('span', '已在我的玩家', 'cs-wb-acc-badge is-exists'));
            } else if (!acc.valid_tag) {
                row.append(element('span', '无有效标签', 'cs-wb-acc-badge'));
            }
            rows.append(row);
        }
        card.append(rows);
        frag.append(card);
    }

    listEl.replaceChildren(frag);
    updateWorkbenchPickedSummary();
}

async function openWorkbenchImportDialog() {
    const fb = byId('wb-feedback');
    fb.hidden = true;
    wbDevices = [];
    wbPicked = new Map();
    const filterEl = byId('wb-device-filter');
    filterEl.replaceChildren(new Option('全部设备', '__all__'));
    byId('wb-device-list').replaceChildren(element('div', '正在读取工作台设备与账号…', 'cs-wb-empty'));

    const apiReady = Boolean(appState?.auth?.configured);
    const syncCb = byId('wb-sync-after');
    syncCb.disabled = !apiReady;
    syncCb.checked = apiReady;
    updateWorkbenchPickedSummary();

    openDialog('import-workbench-dialog');
    try {
        const res = await api('/search/workbench/devices?group=my_player');
        wbDevices = res.devices || [];
        filterEl.replaceChildren(new Option(`全部设备 (${wbDevices.length})`, '__all__'));
        for (const dev of wbDevices) {
            const title = dev.model && dev.model !== dev.serial ? `${dev.model} (${dev.serial})` : dev.serial;
            filterEl.append(new Option(`${title} · ${dev.new_count} 可导入`, dev.serial));
            for (const acc of dev.accounts) {
                if (acc.valid_tag && !acc.already_in_group && !wbPicked.has(acc.tag)) {
                    wbPicked.set(acc.tag, {tag: acc.tag, note: wbAccountNote(dev, acc)});
                }
            }
        }
        renderWorkbenchDevices();
    } catch (err) {
        fb.textContent = err.message;
        fb.className = 'dialog-feedback error';
        fb.hidden = false;
        byId('wb-device-list').replaceChildren();
    }
}

async function submitWorkbenchImport(evt) {
    evt.preventDefault();
    const fb = byId('wb-feedback');
    fb.hidden = true;
    if (!wbPicked.size) return;

    const writeNote = byId('wb-write-note').checked;
    const syncAfter = byId('wb-sync-after').checked && !byId('wb-sync-after').disabled;
    const items = [...wbPicked.values()].map(it => ({
        tag: it.tag,
        note: writeNote ? it.note : null,
    }));

    const submitBtn = byId('wb-submit');
    submitBtn.disabled = true;
    try {
        const res = await api('/search/players/my_player/import-workbench', 'POST', {items});
        const importedTags = new Set(items.map(i => i.tag));
        for (const dev of wbDevices) {
            let newCount = 0;
            for (const acc of dev.accounts) {
                if (acc.valid_tag && importedTags.has(acc.tag)) acc.already_in_group = true;
                if (acc.valid_tag && !acc.already_in_group) newCount += 1;
            }
            dev.new_count = newCount;
        }
        wbPicked.clear();
        renderWorkbenchDevices();

        await loadPlayers('my_player');
        loadState(false);

        if (syncAfter && res.added > 0) {
            closeDialog('import-workbench-dialog');
            startSync('my_player');
        } else {
            fb.textContent = `导入到「我的玩家」完成：新增 ${res.added} 个，跳过重复/无效 ${res.skipped} 个。`;
            fb.className = 'dialog-feedback ok';
            fb.hidden = false;
        }
    } catch (err) {
        fb.textContent = err.message;
        fb.className = 'dialog-feedback error';
        fb.hidden = false;
        updateWorkbenchPickedSummary();
    }
}

// ---------- Clans Tab & Clan Detail ----------
async function loadClans() {
    const tab = activeTab;
    const history = tab === 'clan_history';
    if (!history && tab !== 'clans') return;
    const request = ++clanListRequest;
    if (clanListTab !== tab) {
        clanListTab = tab;
        clansCache = [];
        clanPicked.clear();
        clanSort.key = history ? 'updated_at' : 'id';
        clanSort.asc = !history;
        byId('clans-search').value = '';
        byId('btn-add-clan').hidden = history;
        byId('btn-update-clans').hidden = history;
        byId('clans-empty').querySelector('.cs-empty-actions').hidden = history;
        renderClansView();
    }
    try {
        if (history && appState?.counts?.clan_history == null) {
            throw new Error('请重启本机控制台服务并刷新页面，以启用历史部落。');
        }
        const res = await api(history ? '/search/history/clans' : '/search/clans');
        if (request !== clanListRequest || activeTab !== tab) return;
        clansCache = res.clans || [];
        if (history) byId('cnt-clan_history').textContent = clansCache.length;
        renderClansView();
    } catch (err) {
        if (request === clanListRequest && activeTab === tab) showBannerError(err.message);
    }
}

function setClanViewUI(mode) {
    saveClanViewMode(mode);
    for (const btn of document.querySelectorAll('[data-clan-view]')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.clanView === mode));
    }
    renderClansView();
}

function renderClansView() {
    const query = byId('clans-search').value.trim().toLowerCase();
    const visible = clansCache.filter(c => {
        if (!query) return true;
        const reqLeague = clanRequiredLeague(c);
        return (c.name || '').toLowerCase().includes(query)
            || (c.tag || '').toLowerCase().includes(query)
            || (c.war_league || '').toLowerCase().includes(query)
            || translated('war_league', c.war_league).toLowerCase().includes(query)
            || (reqLeague?.name || '').toLowerCase().includes(query)
            || (reqLeague?.label || '').toLowerCase().includes(query)
            || clanTypeLabel(c.clan_type).toLowerCase().includes(query);
    });
    visible.sort((a, b) => compareSortValues(
        clanSort.key,
        clanSortValue(a, clanSort.key),
        clanSortValue(b, clanSort.key),
        clanSort.asc,
    ));

    const hasRows = visible.length > 0;
    byId('clans-empty').hidden = hasRows;
    byId('clans-cards-wrap').hidden = !hasRows || clanViewMode !== 'cards';
    byId('clans-table-wrap').hidden = !hasRows || clanViewMode !== 'table';

    if (!hasRows) {
        byId('clans-empty-title').textContent = clansCache.length ? '没有匹配的部落' : (activeTab === 'clan_history' ? '暂无历史部落' : '暂无关注部落');
    } else if (clanViewMode === 'cards') {
        renderClansCards(visible);
    } else {
        renderClansTable(visible);
    }

    byId('clans-count-meta').textContent = clansCache.length === visible.length
        ? `${clansCache.length} 个`
        : `${visible.length} / ${clansCache.length} 个`;

    const foot = byId('clans-foot');
    foot.classList.toggle('has-selection', clanPicked.size > 0);
    byId('clans-selected-meta').textContent = `已选 ${clanPicked.size} 个`;
    byId('clans-clear-pick').hidden = clanPicked.size === 0;
}

async function deleteFollowedClan(c) {
    if (!confirm(`确定取消关注部落 ${c.name || c.tag} (${c.tag}) 吗？`)) return;
    try {
        await api(`/search/clans/${encodeURIComponent(c.tag)}`, 'DELETE');
        clanPicked.delete(c.tag);
        await loadClans();
        loadState(false);
    } catch (err) {
        showBannerError(err.message);
    }
}

function clanFollowButton(clan) {
    if (activeTab !== 'clan_history') {
        const remove = element('button', '删除', 'plain op-del');
        remove.type = 'button';
        remove.onclick = () => deleteFollowedClan(clan);
        return remove;
    }
    const follow = element('button', clan.followed ? '已关注' : '+ 关注', 'plain');
    follow.type = 'button';
    follow.disabled = clan.followed;
    follow.onclick = async () => {
        follow.disabled = true;
        try {
            await api('/search/clans', 'POST', {tag: clan.tag, fetch_now: false});
            clan.followed = true;
            renderClansView();
            loadState();
        } catch (err) {
            showBannerError(err.message);
            follow.disabled = false;
        }
    };
    return follow;
}

function renderClansCards(visible) {
    const frag = document.createDocumentFragment();
    for (const c of visible) {
        const chosen = clanPicked.has(c.tag);
        const card = element('article', null, `cs-clan-card${chosen ? ' chosen' : ''}`);

        const top = element('div', null, 'cs-clan-card-top');
        top.append(checkbox(`勾选 ${c.name || c.tag}`, chosen, checked => {
            if (checked) clanPicked.add(c.tag);
            else clanPicked.delete(c.tag);
            renderClansView();
        }));
        if (c.badge_url) {
            top.append(imgEl(assetUrl(c.badge_url), 'cs-clan-badge', c.name));
        }
        const idCol = element('div', null, 'cs-clan-card-id');
        const nameRow = element('div', null, 'cs-clan-card-name-row');
        const nameBtn = element('button', c.name || '(未同步)', 'cs-row-link');
        nameBtn.type = 'button';
        nameBtn.onclick = () => openClanDetailDialog(c.tag);
        nameRow.append(nameBtn);
        if (c.updated_at) nameRow.append(element('span', `Lv.${c.level}`, 'cs-lv-pill'));

        const subRow = element('div', null, 'cs-clan-card-sub');
        subRow.append(element('code', c.tag));
        if (c.war_league) subRow.append(catalogChip('war_league', c.war_league));
        idCol.append(nameRow, subRow);
        top.append(idCol);
        card.append(top);

        // Mini 4-col stats
        const mini = element('div', null, 'cs-clan-mini-stats');
        const reqInfo = clanRequirementSummary(c);
        for (const [k, v, tip] of [
            ['成员', `${c.member_count || 0}/50`, ''],
            ['部落积分', fmtNum(c.points), ''],
            ['都城之巅', `Lv.${c.capital_peak_level || 0}`, ''],
            ['加入门槛', `TH${c.required_townhall || 1}`, reqInfo.full],
        ]) {
            const cell = element('div', null, 'cs-clan-mini-stat');
            if (tip) cell.title = tip;
            cell.append(element('span', k), element('strong', v));
            mini.append(cell);
        }
        if (c.updated_at) card.append(mini);
        else card.append(element('p', '仅保存了部落名称和标签', 'muted'));

        if (activeTab === 'clan_history') {
            const times = element('div', null, 'cs-clan-card-times');
            const firstItem = element('span');
            firstItem.append(document.createTextNode('首次收录 '), element('time', formatDateTime(c.created_at)));
            if (c.created_at) firstItem.title = formatDateTime(c.created_at, true);
            const lastItem = element('span');
            lastItem.append(document.createTextNode('最近更新 '), element('time', formatDateTime(c.updated_at)));
            if (c.updated_at) lastItem.title = formatDateTime(c.updated_at, true);
            times.append(firstItem, lastItem);
            card.append(times);
        }

        // War record badges + actions
        const foot = element('div', null, 'cs-clan-card-foot');
        const badges = element('div', null, 'cs-war-badges');
        badges.append(
            element('span', `胜 ${c.war_wins || 0}`, 'cs-pill win'),
            element('span', `连胜 ${c.war_win_streak || 0}`, 'cs-pill streak'),
        );
        if (c.public_war_log) {
            badges.append(element('span', `负 ${c.war_losses || 0}`, 'cs-pill lose'));
        }

        const btns = element('div', null, 'cs-clan-card-btns');
        const bDet = element('button', '详情', 'plain op-detail');
        bDet.type = 'button';
        bDet.onclick = () => openClanDetailDialog(c.tag);
        const bWar = element('button', '对战', 'plain');
        bWar.type = 'button';
        bWar.onclick = () => openWarDialogForClans([c.tag], `${c.name || c.tag} 当前对战`);
        btns.append(bDet, bWar);
        if (c.public_war_log) {
            const bLog = element('button', '战绩', 'plain');
            bLog.type = 'button';
            bLog.onclick = () => openWarLogDialog(c.tag, c.name);
            btns.append(bLog);
        }
        btns.append(clanFollowButton(c));

        badges.hidden = !c.updated_at;
        foot.append(badges, btns);
        card.append(foot);
        frag.append(card);
    }
    byId('clans-cards-wrap').replaceChildren(frag);
}

function renderClansTable(visible) {
    const isHistory = activeTab === 'clan_history';
    const cols = (catalog?.clan_info_fields || [])
        .filter(f => f.key !== 'name' && (!f.history_only || isHistory));
    const headRow = element('tr');
    const thPick = element('th', null, 'col-pick');
    const allChecked = visible.length > 0 && visible.every(c => clanPicked.has(c.tag));
    thPick.append(checkbox('全选部落', allChecked, checked => {
        for (const c of visible) {
            if (checked) clanPicked.add(c.tag);
            else clanPicked.delete(c.tag);
        }
        renderClansView();
    }));
    headRow.append(thPick);

    const thName = element('th', '部落', `align-left col-sticky-name sortable${clanSort.key === 'name' ? ' is-sorted' : ''}`);
    if (clanSort.key === 'name') thName.append(document.createTextNode(clanSort.asc ? ' ↑' : ' ↓'));
    thName.onclick = () => {
        if (clanSort.key === 'name') clanSort.asc = !clanSort.asc;
        else { clanSort.key = 'name'; clanSort.asc = true; }
        renderClansView();
    };
    headRow.append(thName);

    for (const f of cols) {
        const isSorted = clanSort.key === f.key;
        const th = element('th', f.label, `sortable${isSorted ? ' is-sorted' : ''}`);
        if (isSorted) th.textContent += clanSort.asc ? ' ↑' : ' ↓';
        th.onclick = () => {
            if (clanSort.key === f.key) clanSort.asc = !clanSort.asc;
            else {
                clanSort.key = f.key;
                clanSort.asc = f.type === 'str'
                    && f.key !== 'created_at'
                    && f.key !== 'updated_at'
                    && f.key !== 'required_league';
            }
            renderClansView();
        };
        headRow.append(th);
    }
    headRow.append(element('th', '操作'));
    byId('clans-thead').replaceChildren(headRow);

    const frag = document.createDocumentFragment();
    for (const c of visible) {
        const tr = element('tr', null, clanPicked.has(c.tag) ? 'chosen' : '');
        const pickTd = element('td', null, 'col-pick');
        pickTd.append(checkbox(`勾选 ${c.name || c.tag}`, clanPicked.has(c.tag), checked => {
            if (checked) clanPicked.add(c.tag);
            else clanPicked.delete(c.tag);
            renderClansView();
        }));
        tr.append(pickTd);

        const nameTd = element('td', null, 'align-left col-sticky-name');
        const idWrap = element('div', null, 'cs-row-identity');
        if (c.badge_url) idWrap.append(imgEl(assetUrl(c.badge_url), '', ''));
        const nameBtn = element('button', c.name || '(未同步)', 'cs-row-link');
        nameBtn.type = 'button';
        nameBtn.onclick = () => openClanDetailDialog(c.tag);
        idWrap.append(nameBtn);
        nameTd.append(idWrap);
        tr.append(nameTd);

        for (const f of cols) {
            const td = element('td');
            const val = c[f.key];
            if (f.key === 'tag') {
                td.append(element('code', val || '—'));
            } else if (f.key === 'created_at' || f.key === 'updated_at') {
                td.className = 'cs-time-cell';
                td.textContent = formatDateTime(val);
                if (val) td.title = formatDateTime(val, true);
            } else if (!c.updated_at) {
                td.textContent = '—';
            } else if (f.key === 'public_war_log') {
                td.append(element('span', val ? '公开' : '私密', `cs-bool-pill ${val ? 'yes' : 'no'}`));
            } else if (f.key === 'war_league' && val) {
                td.append(catalogChip('war_league', val));
            } else if (f.key === 'required_league') {
                const tier = clanRequiredLeague(c);
                if (tier) {
                    td.append(catalogChip('league_tier', tier.name, tier.icon));
                } else {
                    td.textContent = '—';
                    if (c.required_trophies > 0) {
                        td.title = `旧版奖杯门槛 ${fmtNum(c.required_trophies)}，刷新部落资料后更新联赛门槛`;
                    }
                }
            } else if (f.key === 'location') {
                td.textContent = translated('locations', val) || '—';
            } else if (f.key === 'clan_type') {
                const typeChip = clanTypeChip(val);
                if (typeChip) td.append(typeChip);
                else td.textContent = '—';
            } else if (f.key === 'war_frequency') {
                td.textContent = warFreqLabel(val);
            } else if (f.key === 'war_win_streak' && val > 0) {
                td.append(element('span', `${val} 连胜`, 'cs-pill streak'));
            } else {
                td.textContent = f.type === 'int' ? fmtNum(val) : (val || '—');
            }
            tr.append(td);
        }

        const opTd = element('td');
        const ops = element('div', null, 'row-ops');
        const btnDetail = element('button', '详情', 'plain op-detail');
        btnDetail.type = 'button';
        btnDetail.onclick = () => openClanDetailDialog(c.tag);
        ops.append(btnDetail, clanFollowButton(c));
        opTd.append(ops);
        tr.append(opTd);
        frag.append(tr);
    }
    byId('clans-tbody').replaceChildren(frag);
}

function buildClanStatsGrid(clan) {
    const grid = element('div', null, 'cs-stat-grid cs-clan-stats');
    const icons = catalog?.icons || {};
    const warLeague = clan.war_league;
    const items = [
        {label: '成员数', val: `${clan.member_count}/50`, icon: '/search_icons/clan/info/memberCount.png'},
        {label: '部落战联赛', val: translated('war_league', warLeague) || '未排名',
            icon: icons.war_league?.[warLeague] || icons.war_league?.Unranked || '/search_icons/clan/info/trophy.png'},
        {label: '部落积分', val: fmtNum(clan.points), icon: icons.ui_icons?.Trophy || '/search_icons/player/info/legend_trophies.png'},
        {label: '夜世界积分', val: fmtNum(clan.builder_base_points), icon: '/search_icons/player/info/builder_base_icon.png'},
    ];
    for (const it of items) {
        const box = element('div', null, 'cs-stat-box');
        if (it.icon) {
            const ic = element('div', null, 'cs-stat-icon');
            ic.append(imgEl(it.icon, '', ''));
            box.append(ic);
        }
        const inner = element('div', null, 'cs-stat-content');
        inner.append(element('span', it.label), element('strong', it.val));
        box.append(inner);
        grid.append(box);
    }
    return grid;
}

function buildClanIconItem(text, iconSrc = '', title = '') {
    const chip = element('span', null, 'cs-clan-icon-item');
    if (title) chip.title = title;
    if (iconSrc) chip.append(imgEl(iconSrc, '', ''));
    chip.append(element('strong', text));
    return chip;
}

function buildClanRequirementRow(clan) {
    const row = element('div', null, 'cs-clan-strip cs-clan-req-strip');
    row.append(element('span', '加入门槛', 'cs-clan-strip-label'));
    const items = element('div', null, 'cs-clan-strip-items');
    const icons = catalog?.icons || {};

    const th = clan.required_townhall || 1;
    items.append(buildClanIconItem(`TH${th}`, icons.town_hall?.[String(th)] || '', `需要 ${th} 级大本营`));

    const reqLeague = clanRequiredLeague(clan);
    if (reqLeague && reqLeague.name !== 'Unranked') {
        items.append(buildClanIconItem(reqLeague.label, reqLeague.icon, reqLeague.label));
    } else {
        items.append(buildClanIconItem(
            '未排名',
            icons.league_tier?.Unranked || '/search_icons/league/noLeague.png',
            '联赛无要求',
        ));
    }

    const bb = Number(clan.required_builder_base_trophies || 0);
    items.append(buildClanIconItem(
        bb > 0 ? fmtNum(bb) : '未排名',
        '/search_icons/player/info/builder_base_icon.png',
        bb > 0 ? `夜世界 ${fmtNum(bb)} 杯` : '夜世界无要求',
    ));

    row.append(items);

    const typeChip = clanTypeChip(clan.clan_type);
    if (typeChip) {
        const typeGroup = element('div', null, 'cs-clan-strip-group');
        typeGroup.append(element('span', '加入类型', 'cs-clan-strip-label'), typeChip);
        row.append(typeGroup);
    }
    return row;
}

function buildClanWarInfoRow(clan, {showWarLog = false, warLogCount = 0} = {}) {
    const row = element('div', null, 'cs-clan-strip cs-clan-war-strip');
    row.append(element('span', '部落战信息', 'cs-clan-strip-label'));

    const icons = catalog?.icons || {};
    const items = element('div', null, 'cs-clan-strip-items');
    items.append(buildClanIconItem(
        warFreqLabel(clan.war_frequency) || '未设置',
        icons.ui_icons?.['Clan War'] || '/search_icons/clan/info/warFrequency.png',
        '对战频率',
    ));
    items.append(element('span', `胜 ${clan.war_wins || 0}`, 'cs-pill win'));
    if (clan.public_war_log) {
        items.append(
            element('span', `平 ${clan.war_ties || 0}`, 'cs-pill tie'),
            element('span', `负 ${clan.war_losses || 0}`, 'cs-pill lose'),
        );
    } else {
        const tieHidden = element('span', '平 —', 'cs-pill tie');
        tieHidden.title = '对战日志已设为私密';
        const loseHidden = element('span', '负 —', 'cs-pill lose');
        loseHidden.title = '对战日志已设为私密';
        items.append(tieHidden, loseHidden);
    }
    items.append(element('span', `连胜 ${clan.war_win_streak || 0}`, 'cs-pill streak'));
    row.append(items);

    const actions = element('div', null, 'cs-clan-strip-actions');
    const warBtn = element('button', '查看当前对战', 'primary');
    warBtn.type = 'button';
    warBtn.onclick = () => openWarDialogForClans([clan.tag], `${clan.name || clan.tag} 当前对战`);
    actions.append(warBtn);

    if (showWarLog && clan.public_war_log) {
        const logBtn = element('button', warLogCount > 0 ? `历史对战 (${warLogCount})` : '历史对战', 'accent-outline');
        logBtn.type = 'button';
        logBtn.onclick = () => openWarLogDialog(clan.tag, clan.name);
        actions.append(logBtn);
    }
    row.append(actions);
    return row;
}

function buildCapitalSection(clan) {
    const sec = element('section', null, 'cs-section cs-capital-section');
    const icons = catalog?.icons || {};
    const head = element('div', null, 'cs-section-head cs-capital-head');
    const headMain = element('div', null, 'cs-capital-head-main');
    headMain.append(element('h4', '都城信息'));

    const capitalLeague = clan.payload?.capital_league;
    const leagueLabel = capitalLeague ? translated('capital_league', capitalLeague) : '未排名';
    const leagueIcon = icons.capital_league?.[capitalLeague] || icons.capital_league?.Unranked || '';
    headMain.append(buildClanIconItem(leagueLabel, leagueIcon, leagueLabel));

    const trophyIcon = icons.ui_icons?.Trophy || '/search_icons/clan/info/trophy.png';
    headMain.append(buildClanIconItem(fmtNum(clan.capital_points || 0), trophyIcon, '都城积分'));

    head.append(headMain);
    sec.append(head);

    const rawDistricts = clan.payload?.districts || [];
    const districts = rawDistricts.length
        ? rawDistricts
        : (clan.capital_peak_level > 0 ? [{name: 'Capital Peak', level: clan.capital_peak_level}] : []);

    if (districts.length) {
        const grid = element('div', null, 'cs-district-grid');
        for (const d of districts) {
            const card = element('div', null, 'cs-district-card');
            const left = element('div', null, 'cs-district-name');
            const dIcon = d.name === 'Capital Peak'
                ? icons.capital_peak?.[String(d.level)]
                : icons.district_hall?.[String(d.level)];
            if (dIcon) left.append(imgEl(dIcon, 'cs-district-icon', ''));
            left.append(element('span', translated('districts', d.name)));
            card.append(left, element('strong', `Lv.${d.level}`));
            grid.append(card);
        }
        sec.append(grid);
    }
    return sec;
}

function markClanInDb(clanTag) {
    if (!clanTag) return;
    let changed = false;
    for (const list of Object.values(playersCache)) {
        for (const p of list) {
            if (p.clan_tag === clanTag && !p.clan_in_db) {
                p.clan_in_db = true;
                changed = true;
            }
        }
    }
    if (changed && isPlayerTab(activeTab)) {
        renderPlayersTable(activeTab);
    }
}

async function openClanDetailDialog(tag) {
    const reqId = ++clanDetailRequest;
    showBannerError('');
    try {
        const tab = activeTab;
        const path = tab === 'clan_history' ? '/search/history/clans' : '/search/clans';
        const detail = await api(`${path}/${encodeURIComponent(tag)}`);
        if (reqId !== clanDetailRequest || activeTab !== tab) return;
        activeClanDetail = detail;
        renderClanDetailBody();
        openDialog('clan-detail-dialog');
    } catch (err) {
        showBannerError(err.message);
    }
}

async function openClanByTag(tag, {clanName = '', inDb = false, refresh = false} = {}) {
    if (!tag) return false;
    const reqId = ++clanDetailRequest;
    showBannerError('');
    const showLoadingModal = !inDb && !refresh;
    if (showLoadingModal) {
        byId('clan-detail-dialog').setAttribute('aria-label', `部落详情 · ${clanName || tag}`);
        byId('cd-body').replaceChildren(
            element('p', '本地数据库暂无此部落，正在通过官方 API 查询…', 'placeholder'),
        );
        openDialog('clan-detail-dialog');
    }
    try {
        const qs = refresh ? '?refresh=1' : '';
        const detail = await api(`/search/clans/${encodeURIComponent(tag)}/resolve${qs}`);
        if (reqId !== clanDetailRequest) return false;
        if (showLoadingModal) {
            if (byId('clan-detail-dialog').open) {
                activeClanDetail = detail;
                renderClanDetailBody();
            }
        } else {
            activeClanDetail = detail;
            renderClanDetailBody();
            if (!refresh || !byId('clan-detail-dialog').open) {
                openDialog('clan-detail-dialog');
            }
        }
        if (detail.source === 'api') {
            markClanInDb(detail.clan.tag);
            loadState(false);
            if (activeTab === 'clans' || activeTab === 'clan_history') loadClans();
        }
        return true;
    } catch (err) {
        if (reqId !== clanDetailRequest) return false;
        if (showLoadingModal && byId('clan-detail-dialog').open) {
            byId('cd-body').replaceChildren(element('p', err.message, 'placeholder'));
        }
        showBannerError(err.message);
        return false;
    }
}

function renderClanDetailBody() {
    if (!activeClanDetail) return;
    const {clan, members, war_log_count, focus_tags} = activeClanDetail;
    const focusSet = new Set(focus_tags || []);
    byId('clan-detail-dialog').setAttribute('aria-label', `部落详情 · ${clan.name || clan.tag}`);

    const root = element('div');
    if (!clan.updated_at && !clan.followed) {
        const summary = element('div', null, 'cs-profile-name-row cs-profile-summary');
        summary.append(element('h3', clan.name || '部落详情'), copyTagButton(clan.tag));
        root.append(summary, element('p', '这条旧记录只保存了部落名称和标签。', 'muted'));
        byId('cd-body').replaceChildren(root);
        return;
    }

    // Profile Banner
    const banner = element('div', null, 'cs-profile-banner cs-clan-banner');
    const title = element('div', null, 'cs-detail-title');
    const emblem = element('div', null, 'cs-emblem-frame');
    if (clan.badge_url) emblem.append(imgEl(assetUrl(clan.badge_url), '', clan.name));
    emblem.append(element('span', `Lv.${clan.level}`, 'cs-emblem-badge'));
    title.append(emblem);

    const idCol = element('div', null, 'cs-profile-id');
    const nameRow = element('div', null, 'cs-profile-name-row cs-clan-name-row');
    const nameMain = element('div', null, 'cs-clan-name-main');
    nameMain.append(element('h3', clan.name || clan.tag), copyTagButton(clan.tag));
    if (activeClanDetail.source === 'database') nameMain.append(localProfileBadge(clan));

    const topActions = element('div', null, 'cs-detail-actions cs-clan-top-actions');
    if (!clan.followed) {
        const followBtn = element('button', '+ 关注部落', 'accent-outline');
        followBtn.type = 'button';
        followBtn.onclick = async () => {
            followBtn.disabled = true;
            try {
                await api('/search/clans', 'POST', {tag: clan.tag, fetch_now: false});
                clan.followed = true;
                followBtn.textContent = '已关注';
                followBtn.className = '';
                loadState(false);
                if (activeTab === 'clans' || activeTab === 'clan_history') loadClans();
            } catch (err) {
                showBannerError(err.message);
                followBtn.disabled = false;
            }
        };
        topActions.append(followBtn);
    }

    const refreshBtn = element('button', '刷新数据');
    refreshBtn.type = 'button';
    refreshBtn.title = '更新部落资料，最小更新间隔内使用本地数据';
    refreshBtn.onclick = async () => {
        refreshBtn.disabled = true;
        refreshBtn.textContent = '刷新中…';
        const ok = await openClanByTag(clan.tag, {clanName: clan.name, inDb: true, refresh: true});
        if (!ok) {
            refreshBtn.disabled = false;
            refreshBtn.textContent = '刷新数据';
        }
    };
    topActions.append(refreshBtn);
    nameRow.append(nameMain, topActions);

    const metaPills = element('div', null, 'cs-profile-meta-pills');
    appendClanMeta(metaPills, clan);
    idCol.append(nameRow);
    if (metaPills.childElementCount) idCol.append(metaPills);
    title.append(idCol);

    banner.append(title);
    root.append(banner, buildClanStatsGrid(clan));
    if (clan.description) root.append(element('p', clan.description, 'cs-desc'));
    root.append(
        buildClanRequirementRow(clan),
        buildClanWarInfoRow(clan, {showWarLog: true, warLogCount: war_log_count}),
        buildCapitalSection(clan),
    );

    const sec = element('section', null, 'cs-section');
    const sHead = buildSectionHead(members.some(m => m.partial) ? '部落成员' : '部落成员完整数据', members.length);
    const sHeadRight = element('div', null, 'cs-section-head-actions');
    if (!members.length) {
        const message = !clan.followed ? '暂无本地成员资料' : '请先点击「更新部落与成员」同步';
        sHeadRight.append(element('span', message, 'muted'));
    }
    const colBtn = element('button', '成员筛选列');
    colBtn.type = 'button';
    colBtn.onclick = () => openColumnPicker('clan_members', '选择部落成员显示列', () => renderClanDetailBody());
    sHeadRight.append(colBtn);
    sHead.append(sHeadRight);
    sec.append(sHead);

    if (members.length) {
        const cols = getColumns('clan_members').filter(c => c !== 'name');
        const icons = catalog?.icons || {};
        const sorted = [...members].sort((a, b) => {
            const va = metricValue(a, clanMemberSort.key);
            const vb = metricValue(b, clanMemberSort.key);
            const cmp = (typeof va === 'number' || typeof vb === 'number')
                ? Number(va || 0) - Number(vb || 0)
                : String(va || '').localeCompare(String(vb || ''), 'zh-CN', {numeric: true});
            return clanMemberSort.asc ? cmp : -cmp;
        });

        const wrap = element('div', null, 'table-wrap cs-modal-table-wrap');
        const tbl = element('table', null, 'data-table cs-table');
        const thead = element('thead');
        const htr = element('tr');

        const thName = element('th', '成员', `align-left sortable${clanMemberSort.key === 'name' ? ' is-sorted' : ''}`);
        if (clanMemberSort.key === 'name') thName.append(document.createTextNode(clanMemberSort.asc ? ' ↑' : ' ↓'));
        thName.onclick = () => {
            if (clanMemberSort.key === 'name') clanMemberSort.asc = !clanMemberSort.asc;
            else { clanMemberSort.key = 'name'; clanMemberSort.asc = true; }
            renderClanDetailBody();
        };
        htr.append(thName);

        for (const col of cols) {
            const isSorted = clanMemberSort.key === col;
            const th = element('th', null, `sortable${isSorted ? ' is-sorted' : ''}${col === 'clan_name' || col === 'league_name' ? ' align-left' : ''}`);
            const label = metricLabel(col);
            const iconSrc = colIconSrc(col, icons);
            if (iconSrc) { th.append(imgEl(iconSrc, 'col-icon', label)); th.title = label; }
            else th.textContent = label;
            if (isSorted) th.append(document.createTextNode(clanMemberSort.asc ? ' ↑' : ' ↓'));
            th.onclick = () => {
                if (clanMemberSort.key === col) clanMemberSort.asc = !clanMemberSort.asc;
                else { clanMemberSort.key = col; clanMemberSort.asc = col === 'tag' || col === 'league_name'; }
                renderClanDetailBody();
            };
            htr.append(th);
        }
        htr.append(element('th', '操作'));
        thead.append(htr);

        const tbody = element('tbody');
        for (const m of sorted) {
            const tr = element('tr');

            const nameTd = element('td', null, 'align-left');
            const idWrap = element('div', null, 'cs-row-identity');
            const thSrc = icons.town_hall?.[String(m.town_hall)];
            if (thSrc) idWrap.append(imgEl(thSrc, '', ''));
            const bName = element('button', m.name || m.tag, 'cs-row-link');
            bName.type = 'button';
            bName.onclick = () => openPlayerDetailDialog({...m, in_groups: focusSet.has(m.tag) ? ['focus_player'] : []});
            idWrap.append(bName);
            nameTd.append(idWrap);
            tr.append(nameTd);

            for (const col of cols) tr.append(buildPlayerCell(m, col, icons));

            const opTd = element('td');
            const ops = element('div', null, 'row-ops');
            const bDet = element('button', '详情', 'plain op-detail');
            bDet.type = 'button';
            bDet.onclick = () => openPlayerDetailDialog({...m, in_groups: focusSet.has(m.tag) ? ['focus_player'] : []});
            ops.append(bDet);

            if (!focusSet.has(m.tag)) {
                const bFocus = element('button', '+ 关注', 'plain');
                bFocus.type = 'button';
                bFocus.onclick = async () => {
                    bFocus.disabled = true;
                    try {
                        await api('/search/players/focus_player', 'POST', {tag: m.tag, fetch_now: true});
                        focusSet.add(m.tag);
                        activeClanDetail.focus_tags.push(m.tag);
                        bFocus.textContent = '已关注';
                        loadState(false);
                    } catch (err) {
                        showBannerError(err.message);
                        bFocus.disabled = false;
                    }
                };
                ops.append(bFocus);
            }
            opTd.append(ops);
            tr.append(opTd);
            tbody.append(tr);
        }
        tbl.append(thead, tbody);
        wrap.append(tbl);
        sec.append(wrap);
    }
    root.append(sec);
    byId('cd-body').replaceChildren(root);
}

async function submitAddClan(evt) {
    evt.preventDefault();
    const fb = byId('cf-feedback');
    fb.hidden = true;
    byId('cf-submit').disabled = true;
    try {
        const res = await api('/search/clans', 'POST', {
            tag: byId('cf-tag').value.trim(),
            fetch_now: byId('cf-fetch-now').checked,
        });
        if (res.warning) showBannerError(res.warning);
        closeDialog('clan-form-dialog');
        byId('cf-tag').value = '';
        await loadClans();
        loadState(false);
    } catch (err) {
        fb.textContent = err.message;
        fb.hidden = false;
    } finally {
        byId('cf-submit').disabled = false;
    }
}

// ---------- War Tracker Dialog ----------
async function openWarDialogForGroup(group) {
    byId('war-title').textContent = `${groupTitle(group)} · 当前部落战`;
    byId('war-sub').textContent = '实时查询中…';
    byId('war-body').replaceChildren(element('p', '正在实时拉取官方 API 对战状态，请稍候…', 'placeholder'));
    openDialog('war-dialog');
    try {
        const res = await api(`/search/wars/group/${group}`, 'POST');
        renderWarResults(res, `已扫描 ${res.clan_count || 0} 个部落`);
    } catch (err) {
        byId('war-sub').textContent = '查询失败';
        byId('war-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

async function openWarDialogForClans(clanTags, title = '关注部落 · 当前对战') {
    byId('war-title').textContent = title;
    byId('war-sub').textContent = '实时查询中…';
    byId('war-body').replaceChildren(element('p', '正在实时拉取官方 API 对战状态，请稍候…', 'placeholder'));
    openDialog('war-dialog');
    try {
        const res = await api('/search/wars/clans', 'POST', {clan_tags: clanTags});
        renderWarResults(res, `已查询 ${clanTags.length} 个部落`);
    } catch (err) {
        byId('war-sub').textContent = '查询失败';
        byId('war-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

function buildWarMembersTable(war, members, icons) {
    if (!members.length) {
        return element('p', '暂无成员出刀数据', 'placeholder cs-war-empty');
    }
    const attackSlots = Math.max(
        1,
        Number(war.attacks_per_member || 0),
        ...members.map(m => (m.attacks || []).length),
    );
    const tableWrap = element('div', null, 'table-wrap cs-war-table-wrap');
    const tbl = element('table', null, 'data-table cs-table cs-war-table');
    tbl.classList.toggle('is-single-atk', attackSlots === 1);

    const colgroup = element('colgroup');
    colgroup.append(
        element('col', null, 'col-war-pos'),
        element('col', null, 'col-war-member'),
        element('col', null, 'col-war-count'),
    );
    for (let i = 0; i < attackSlots; i++) {
        colgroup.append(element('col', null, 'col-war-atk'));
    }
    tbl.append(colgroup);

    const thead = element('thead');
    const htr = element('tr');
    htr.append(
        element('th', '#', 'col-war-pos'),
        element('th', '成员', 'align-left col-war-member'),
        element('th', '出刀数', 'col-war-count'),
    );
    for (let i = 0; i < attackSlots; i++) {
        const label = i === 0 ? '第一刀' : i === 1 ? '第二刀' : `第${i + 1}刀`;
        htr.append(element('th', label, 'align-left col-war-atk'));
    }
    thead.append(htr);

    const tbody = element('tbody');
    for (const m of members) {
        const tr = element('tr');

        const posTd = element('td', null, 'col-war-pos');
        posTd.append(element('span', `#${m.map_position}`, 'cs-war-pos'));
        tr.append(posTd);

        const memberTd = element('td', null, 'align-left col-war-member');
        const who = element('div', null, 'cs-war-member-cell');
        const thSrc = icons.town_hall?.[String(m.town_hall)];
        if (thSrc) who.append(imgEl(thSrc, 'th-sm', `TH${m.town_hall}`));
        const nameEl = element('strong', m.name, 'cs-war-member-name');
        nameEl.title = m.name;
        who.append(nameEl);
        memberTd.append(who);
        tr.append(memberTd);

        const used = (m.attacks || []).length;
        const statusCls = used >= war.attacks_per_member ? 'win' : used > 0 ? 'streak' : 'tie';
        const countTd = element('td', null, 'col-war-count');
        countTd.append(element('span', `${used}/${war.attacks_per_member} 刀`, `cs-pill ${statusCls}`));
        tr.append(countTd);

        for (let i = 0; i < attackSlots; i++) {
            const atkTd = element('td', null, 'align-left col-war-atk');
            const atk = (m.attacks || [])[i];
            if (!atk) {
                atkTd.append(element('span', '—', 'muted cs-war-atk-empty'));
            } else {
                const chip = element('div', null, `cs-war-atk${atk.stars >= 3 ? ' stars-3' : ''}`);
                chip.append(element('span', `#${atk.defender_position}`, 'cs-war-atk-pos'));
                const dTh = icons.town_hall?.[String(atk.defender_town_hall)];
                if (dTh) chip.append(imgEl(dTh, 'th-sm', `TH${atk.defender_town_hall}`));
                const defName = element('span', atk.defender_name, 'cs-war-atk-name');
                defName.title = atk.defender_name;
                chip.append(defName);
                const result = element('span', null, 'cs-war-atk-result');
                result.append(
                    imgEl(`/search_icons/war/${Math.min(3, Math.max(0, atk.stars))}star.png`, 'star-img', `${atk.stars}星`),
                    element('strong', `${atk.destruction}%`, 'cs-war-atk-pct'),
                );
                chip.append(result);
                atkTd.append(chip);
            }
            tr.append(atkTd);
        }

        tbody.append(tr);
    }

    tbl.append(thead, tbody);
    tableWrap.append(tbl);
    return tableWrap;
}

function renderWarResults(res, subText) {
    const wars = res.wars || [];
    byId('war-sub').textContent = `${subText} · ${wars.length} 场对战`;
    const body = byId('war-body');
    if (!wars.length) {
        body.replaceChildren(element('p', '当前没有正在进行、准备中或刚结束的公开部落战或联赛。', 'placeholder'));
        return;
    }
    const icons = catalog?.icons || {};
    const frag = document.createDocumentFragment();
    for (const war of wars) {
        const card = element('article', null, 'cs-war-card');
        const banner = element('div', null, 'cs-war-banner');

        const totalAtks = war.team_size * war.attacks_per_member;
        const makeSide = (side, right = false) => {
            const box = element('div', null, `cs-war-side${right ? ' right' : ''}`);
            if (side.badge_url) box.append(imgEl(assetUrl(side.badge_url), 'clan-badge', side.name));
            const info = element('div', null, 'cs-war-side-info');
            info.append(element('div', `${side.name} (Lv.${side.level})`, 'cs-war-side-name'));
            const metrics = element('div', null, 'cs-war-metrics');
            const s1 = element('span'); s1.append(imgEl('/search_icons/war/star.png'), document.createTextNode(String(side.stars)));
            const s2 = element('span'); s2.append(imgEl('/search_icons/war/percent.png'), document.createTextNode(`${side.destruction}%`));
            const s3 = element('span'); s3.append(imgEl('/search_icons/war/attack.png'), document.createTextNode(`${war.state === 'preparation' ? 0 : side.attacks}/${totalAtks}`));
            metrics.append(s1, s2, s3);
            const bar = element('div', null, 'cs-war-destr-bar');
            const fill = element('div', null, 'cs-war-destr-fill');
            fill.style.width = `${Math.min(100, Math.max(0, Number(side.destruction || 0)))}%`;
            bar.append(fill);
            info.append(metrics, bar);
            box.append(info);
            return box;
        };

        const center = element('div', null, 'cs-war-center');
        const stateText = war.is_cwl ? `联赛第 ${war.cwl_round || '?'} 轮 · ${war.state_label}` : war.state_label;
        const badgeCls = war.state === 'inWar' ? 'badge online' : war.state === 'preparation' ? 'badge busy' : 'badge';
        center.append(element('span', stateText, badgeCls));
        center.append(element('div', `${war.team_size} VS ${war.team_size}`, 'cs-war-size'));
        if (war.state === 'inWar' && war.end_time) {
            center.append(element('div', `距结束 ${formatCountdown(war.end_time)}`, 'cs-war-timer'));
        } else if (war.state === 'preparation' && war.start_time) {
            center.append(element('div', `距开战 ${formatCountdown(war.start_time)}`, 'cs-war-timer'));
        }

        banner.append(makeSide(war.clan, false), center, makeSide(war.opponent, true));
        card.append(banner);

        const clanMembers = war.matched_members || [];
        const allClanCount = (war.clan?.members || []).length;
        const oppMembers = war.opponent?.members || [];
        const clanAtks = war.state === 'preparation' ? 0 : (war.clan?.attacks || 0);
        const oppAtks = war.state === 'preparation' ? 0 : (war.opponent?.attacks || 0);

        const sideBar = element('div', null, 'cs-war-side-bar');
        const tabs = element('div', null, 'segmented segmented-sm cs-war-side-tabs');
        tabs.setAttribute('role', 'tablist');
        tabs.setAttribute('aria-label', '切换进攻方');

        const makeTab = (sideKey, label, countText) => {
            const btn = element('button', null, 'seg-btn');
            btn.type = 'button';
            btn.setAttribute('role', 'tab');
            btn.dataset.warSide = sideKey;
            btn.append(element('span', label), element('span', countText, 'cs-wl-tab-count'));
            return btn;
        };
        const clanTab = makeTab('clan', '我方进攻', `${clanAtks}/${totalAtks}`);
        const oppTab = makeTab('opponent', '对方进攻', `${oppAtks}/${totalAtks}`);
        tabs.append(clanTab, oppTab);

        const sideMeta = element('span', '', 'cs-war-side-meta muted');
        sideBar.append(tabs, sideMeta);
        card.append(sideBar);

        const tableHost = element('div', null, 'cs-war-table-host');
        const selectSide = (sideKey) => {
            const isOpp = sideKey === 'opponent';
            clanTab.setAttribute('aria-selected', String(!isOpp));
            clanTab.setAttribute('aria-pressed', String(!isOpp));
            oppTab.setAttribute('aria-selected', String(isOpp));
            oppTab.setAttribute('aria-pressed', String(isOpp));
            card.classList.toggle('is-opponent-view', isOpp);
            if (isOpp) {
                sideMeta.textContent = `${war.opponent?.name || '对方'} · ${oppMembers.length} 人`;
                tableHost.replaceChildren(buildWarMembersTable(war, oppMembers, icons));
            } else {
                const countDesc = allClanCount && clanMembers.length < allClanCount
                    ? `已筛选 ${clanMembers.length}/${allClanCount} 人`
                    : `${clanMembers.length} 人`;
                sideMeta.textContent = `${war.clan?.name || '我方'} · ${countDesc}`;
                tableHost.replaceChildren(buildWarMembersTable(war, clanMembers, icons));
            }
        };
        clanTab.onclick = () => selectSide('clan');
        oppTab.onclick = () => selectSide('opponent');
        selectSide('clan');
        card.append(tableHost);

        frag.append(card);
    }
    body.replaceChildren(frag);
}

// ---------- War Logs Dialog ----------
function isCwlWarLog(log) {
    return Number(log.attacks_per_member) === 1;
}

function classifyWarLogResult(log) {
    if (log.result === 'win') return {cls: 'win', label: '胜利', key: 'win'};
    if (log.result === 'lose') return {cls: 'lose', label: '失败', key: 'lose'};
    if (log.result === 'tie') return {cls: 'tie', label: '平局', key: 'tie'};
    if (log.state === 'inWar') return {cls: 'tie', label: '战斗中', key: 'live'};
    if (log.state === 'preparation') return {cls: 'tie', label: '准备中', key: 'live'};
    return {cls: 'tie', label: '已结束', key: 'unknown'};
}

function summarizeWarLogs(logs) {
    let wins = 0;
    let losses = 0;
    let ties = 0;
    let live = 0;
    let unknown = 0;
    for (const log of logs) {
        const key = classifyWarLogResult(log).key;
        if (key === 'win') wins++;
        else if (key === 'lose') losses++;
        else if (key === 'tie') ties++;
        else if (key === 'live') live++;
        else unknown++;
    }
    const total = logs.length;
    const decided = wins + losses + ties;
    return {
        total,
        wins,
        losses,
        ties,
        live,
        unknown,
        gray: ties + live + unknown,
        decided,
        winPct: decided ? Math.round((wins / decided) * 100) : null,
    };
}

function warLogMonthKey(item) {
    const season = String(item.season || '').trim();
    if (/^\d{4}-\d{2}$/.test(season)) return season;
    const raw = String(item.end_date || item.end_time || '');
    const m = raw.match(/^(\d{4})-(\d{2})/);
    return m ? `${m[1]}-${m[2]}` : 'unknown';
}

function formatWarLogMonthLabel(monthKey) {
    if (monthKey === 'unknown') return '未知月份';
    const [year, month] = monthKey.split('-');
    return `${year}年${Number(month)}月`;
}

function buildCwlMonthlyCollections(summaryLogs, roundWars) {
    const buckets = new Map();
    const ensure = key => {
        if (!buckets.has(key)) buckets.set(key, {key, label: formatWarLogMonthLabel(key), summaries: [], rounds: []});
        return buckets.get(key);
    };
    for (const log of summaryLogs) {
        ensure(warLogMonthKey(log)).summaries.push(log);
    }
    for (const war of roundWars) {
        ensure(warLogMonthKey(war)).rounds.push(war);
    }
    const list = [...buckets.values()].sort((a, b) => {
        if (a.key === 'unknown') return 1;
        if (b.key === 'unknown') return -1;
        return b.key.localeCompare(a.key);
    });
    for (const group of list) {
        group.rounds.sort((a, b) => (Number(a.round_num) || 0) - (Number(b.round_num) || 0)
            || String(a.end_time || '').localeCompare(String(b.end_time || '')));
    }
    return list;
}

function buildWarLogSummary(logs, {prefixPill = ''} = {}) {
    const stats = summarizeWarLogs(logs);
    const summary = element('div', null, 'cs-warlog-summary');
    const pills = element('div', null, 'cs-war-badges');
    if (prefixPill) pills.append(element('span', prefixPill, 'cs-pill streak'));
    pills.append(
        element('span', `胜 ${stats.wins}`, 'cs-pill win'),
        element('span', `平 ${stats.ties}`, 'cs-pill tie'),
        element('span', `负 ${stats.losses}`, 'cs-pill lose'),
    );
    if (stats.live > 0) {
        pills.append(element('span', `进行中 ${stats.live}`, 'cs-pill tie'));
    }
    if (stats.unknown > 0) {
        pills.append(element('span', `未定 ${stats.unknown}`, 'cs-pill tie'));
    }
    if (stats.winPct !== null) {
        pills.append(element('span', `胜率 ${stats.winPct}%`, 'cs-pill streak'));
    }

    const bar = element('div', null, 'cs-winrate-bar');
    if (stats.total > 0) {
        const bWin = element('div', null, 'cs-winrate-win');
        bWin.style.width = `${(stats.wins / stats.total) * 100}%`;
        const bTie = element('div', null, 'cs-winrate-tie');
        bTie.style.width = `${(stats.gray / stats.total) * 100}%`;
        const bLose = element('div', null, 'cs-winrate-lose');
        bLose.style.width = `${(stats.losses / stats.total) * 100}%`;
        bar.append(bWin, bTie, bLose);
    }
    summary.append(pills, bar);
    return summary;
}

function buildMatchupCard(war, {isCwlRound = false} = {}) {
    const {cls, label} = classifyWarLogResult(war);
    const card = element('article', null, `cs-warlog-card ${cls}${isCwlRound ? ' is-cwl' : ''}`);

    const top = element('div', null, 'cs-warlog-top');
    const metaText = isCwlRound
        ? `${war.round_num ? `第 ${war.round_num} 轮 · ` : ''}${war.team_size} VS ${war.team_size}`
        : `${war.team_size} VS ${war.team_size}`;
    top.append(
        element('span', metaText, 'cs-warlog-meta'),
        element('span', label, `cs-pill ${cls}`),
        element('span', war.end_date || '', 'cs-warlog-date'),
    );

    const vs = element('div', null, 'cs-warlog-vs');
    const left = element('div', null, 'cs-warlog-clan');
    if (war.clan_badge_url) left.append(imgEl(assetUrl(war.clan_badge_url), '', war.clan_name));
    const lInfo = element('div');
    lInfo.append(
        element('strong', war.clan_name || war.clan_tag),
        element('small', `Lv.${war.clan_level} · ★${war.stars} · ${war.destruction}%`),
    );
    left.append(lInfo);

    const right = element('div', null, 'cs-warlog-clan right');
    if (war.opponent_badge_url) right.append(imgEl(assetUrl(war.opponent_badge_url), '', war.opponent_name));
    const rInfo = element('div');
    rInfo.append(
        element('strong', war.opponent_name || war.opponent_tag || '未知对手'),
        element('small', `Lv.${war.opponent_level} · ★${war.opponent_stars} · ${war.opponent_destruction}%`),
    );
    right.append(rInfo);

    vs.append(left, element('span', 'VS', 'cs-warlog-vs-sep'), right);
    card.append(top, vs);

    const footItems = [];
    if (isCwlRound) {
        const cap = Number(war.team_size) || 0;
        if (war.attacks > 0 || cap > 0) {
            footItems.push(cap ? `我方出刀 ${war.attacks}/${cap}` : `我方出刀 ${war.attacks}`);
        }
        if (war.opponent_attacks > 0 || cap > 0) {
            footItems.push(cap ? `对手出刀 ${war.opponent_attacks}/${cap}` : `对手出刀 ${war.opponent_attacks}`);
        }
    } else {
        if (war.attacks > 0) {
            const maxAttacks = war.team_size > 0 ? war.team_size * (Number(war.attacks_per_member) || 2) : 0;
            footItems.push(maxAttacks ? `出刀 ${war.attacks}/${maxAttacks}` : `出刀 ${war.attacks}`);
        }
        if (war.exp_earned > 0) {
            footItems.push(`部落经验 +${war.exp_earned}`);
        }
    }
    if (footItems.length) {
        const foot = element('div', null, 'cs-warlog-foot');
        for (const text of footItems) foot.append(element('span', text));
        card.append(foot);
    }
    return card;
}

function buildCwlStatCell(label, value, sub = '') {
    const cell = element('div', null, 'cs-cwl-stat');
    cell.append(element('span', label), element('strong', value));
    if (sub) cell.append(element('small', sub));
    return cell;
}

function buildCwlMonthSection(group) {
    const hasRounds = group.rounds.length > 0;
    const summaryLog = group.summaries[0] || null;
    const clanSource = summaryLog || group.rounds[0] || null;
    const section = element('section', null, `cs-cwl-month${hasRounds ? ' has-rounds' : ''}`);

    const head = element('header', null, 'cs-cwl-month-head');
    const left = element('div', null, 'cs-cwl-month-left');

    const idBox = element('div', null, 'cs-cwl-month-id');
    idBox.append(element('span', group.label, 'cs-cwl-month-title'));
    if (summaryLog?.end_date) {
        idBox.append(element('span', `结束 ${summaryLog.end_date}`, 'cs-cwl-month-date'));
    } else if (hasRounds) {
        idBox.append(element('span', `已录 ${group.rounds.length} 轮`, 'cs-cwl-month-date'));
    }
    left.append(idBox);

    if (clanSource) {
        const clanBox = element('div', null, 'cs-cwl-month-clan');
        if (clanSource.clan_badge_url) {
            clanBox.append(imgEl(assetUrl(clanSource.clan_badge_url), '', clanSource.clan_name));
        }
        const clanInfo = element('div');
        clanInfo.append(
            element('strong', clanSource.clan_name || clanSource.clan_tag),
            element('small', `Lv.${clanSource.clan_level || 0}`),
        );
        clanBox.append(clanInfo);
        left.append(clanBox);
    }

    const right = element('div', null, 'cs-cwl-month-right');
    const stats = element('div', null, 'cs-cwl-stats');
    const teamSize = summaryLog?.team_size || group.rounds[0]?.team_size || 0;
    if (teamSize > 0) {
        stats.append(buildCwlStatCell('人数', `${teamSize} 人`));
    }
    if (summaryLog) {
        const destrVal = Number(summaryLog.destruction) || 0;
        const avgText = destrVal > 100 ? `场均 ${(destrVal / 7).toFixed(2)}%` : '';
        stats.append(
            buildCwlStatCell('总星数', `★ ${summaryLog.stars}`),
            buildCwlStatCell('摧毁度', `${destrVal}%`, avgText),
        );
    } else if (hasRounds) {
        const totalStars = group.rounds.reduce((acc, w) => acc + (Number(w.stars) || 0), 0);
        const totalDestr = group.rounds.reduce((acc, w) => acc + (Number(w.destruction) || 0), 0);
        stats.append(
            buildCwlStatCell('总星数', `★ ${totalStars}`),
            buildCwlStatCell('摧毁度', `${totalDestr.toFixed(2)}%`),
        );
    }
    if (stats.childElementCount) right.append(stats);

    if (hasRounds) {
        const mStats = summarizeWarLogs(group.rounds);
        const pills = element('div', null, 'cs-war-badges');
        if (mStats.wins > 0) pills.append(element('span', `胜 ${mStats.wins}`, 'cs-pill win'));
        if (mStats.ties > 0) pills.append(element('span', `平 ${mStats.ties}`, 'cs-pill tie'));
        if (mStats.losses > 0) pills.append(element('span', `负 ${mStats.losses}`, 'cs-pill lose'));
        if (mStats.live > 0) pills.append(element('span', `进行中 ${mStats.live}`, 'cs-pill tie'));
        if (pills.childElementCount) right.append(pills);
    }

    head.append(left, right);
    section.append(head);

    if (hasRounds) {
        const roundsWrap = element('div', null, 'cs-cwl-month-rounds');
        const grid = element('div', null, `cs-warlog-grid${group.rounds.length === 1 ? ' is-single' : ''}`);
        for (const war of group.rounds) {
            grid.append(buildMatchupCard(war, {isCwlRound: true}));
        }
        roundsWrap.append(grid);
        section.append(roundsWrap);
    }
    return section;
}

function syncWarLogTabUI() {
    for (const btn of document.querySelectorAll('[data-wl-tab]')) {
        const active = btn.dataset.wlTab === activeWarLogTab;
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
    }
}

function setWarLogTab(tab) {
    activeWarLogTab = tab === 'cwl' ? 'cwl' : 'regular';
    syncWarLogTabUI();
    renderWarLogs();
}

function renderWarLogs() {
    const regularLogs = warLogCache.filter(l => !isCwlWarLog(l));
    const cwlSummaryLogs = warLogCache.filter(isCwlWarLog);
    const months = buildCwlMonthlyCollections(cwlSummaryLogs, cwlWarsCache);

    byId('wl-count-regular').textContent = String(regularLogs.length);
    byId('wl-count-cwl').textContent = String(months.length);
    byId('wl-sub').textContent = activeWarLogClanTag;

    if (!regularLogs.length && !months.length) {
        byId('wl-body').replaceChildren(element('p', '暂无已保存的历史战绩，请先同步关注部落。', 'placeholder'));
        return;
    }

    if (activeWarLogTab === 'regular') {
        if (!regularLogs.length) {
            byId('wl-body').replaceChildren(element('p', '暂无普通部落战历史记录。', 'placeholder'));
            return;
        }
        const summary = buildWarLogSummary(regularLogs);
        const grid = element('div', null, `cs-warlog-grid${regularLogs.length === 1 ? ' is-single' : ''}`);
        for (const log of regularLogs) {
            grid.append(buildMatchupCard(log, {isCwlRound: false}));
        }
        byId('wl-body').replaceChildren(summary, grid);
        return;
    }

    if (!months.length) {
        byId('wl-body').replaceChildren(element('p', '暂无部落对战联赛历史记录。', 'placeholder'));
        return;
    }

    const parts = [];
    if (cwlWarsCache.length) {
        parts.push(buildWarLogSummary(cwlWarsCache));
    }

    const list = element('div', null, 'cs-cwl-months');
    for (const group of months) {
        list.append(buildCwlMonthSection(group));
    }
    parts.push(list);
    if (months.some(g => !g.rounds.length)) {
        parts.push(element(
            'p',
            '历史月份仅包含官方 7 场汇总；在联赛期间同步关注部落后，各月将自动记录每轮单场对战。',
            'cs-warlog-hint',
        ));
    }
    byId('wl-body').replaceChildren(...parts);
}

async function openWarLogDialog(clanTag, clanName) {
    activeWarLogClanTag = clanTag;
    activeWarLogTab = 'regular';
    warLogCache = [];
    cwlWarsCache = [];
    syncWarLogTabUI();
    byId('wl-count-regular').textContent = '0';
    byId('wl-count-cwl').textContent = '0';
    byId('wl-title').textContent = clanName || clanTag;
    openDialog('warlog-dialog');
    await loadWarLogs();
}

async function loadWarLogs() {
    if (!activeWarLogClanTag) return;
    const reqId = ++warLogRequest;
    byId('wl-sub').textContent = '加载中…';
    byId('wl-body').replaceChildren(element('p', '正在加载历史战绩…', 'placeholder'));
    try {
        const res = await api(`/search/clans/${encodeURIComponent(activeWarLogClanTag)}/warlog`);
        if (reqId !== warLogRequest) return;
        warLogCache = res.logs || [];
        cwlWarsCache = res.cwl_wars || [];
        const regularCount = warLogCache.filter(l => !isCwlWarLog(l)).length;
        const hasCwl = warLogCache.some(isCwlWarLog) || cwlWarsCache.length > 0;
        if (activeWarLogTab === 'regular' && !regularCount && hasCwl) {
            activeWarLogTab = 'cwl';
            syncWarLogTabUI();
        }
        renderWarLogs();
    } catch (err) {
        if (reqId !== warLogRequest) return;
        byId('wl-sub').textContent = '加载失败';
        byId('wl-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

// ---------- Column / Trend Metric Picker Dialog ----------
function updateColPickerCount() {
    const count = byId('col-body').querySelectorAll('input[type="checkbox"]:checked').length;
    const chartOnly = colPickerContext.chartOnly;
    byId('col-picked-count').textContent = chartOnly ? `已选 ${count} / ${TREND_LIMIT} 项` : `已选 ${count} 项`;
    byId('col-save').disabled = chartOnly && (!count || count > TREND_LIMIT);
}

function filterColPicker() {
    const q = byId('col-search').value.trim().toLowerCase();
    for (const sec of byId('col-body').querySelectorAll('.cs-col-group')) {
        let visibleCount = 0;
        for (const item of sec.querySelectorAll('.cs-col-item')) {
            const match = !q || (item.dataset.search || '').includes(q);
            item.hidden = !match;
            if (match) visibleCount++;
        }
        sec.hidden = visibleCount === 0;
    }
}

function openColumnPicker(scope, title, onSave, {chartOnly = false, initial = null} = {}) {
    colPickerContext = {scope, onSave, chartOnly};
    byId('col-title').textContent = title;
    byId('col-search').value = '';
    const selected = new Set(initial || getColumns(scope));
    const icons = catalog?.icons || {};

    const groups = [
        {
            title: '基本信息',
            items: (catalog?.player_info_fields || [])
                .filter(f => chartOnly
                    ? f.chartable
                    : ((!f.my_only || scope === 'my_player') && (!f.history_only || scope === 'history')))
                .map(f => ({key: f.key, label: f.label, locked: !chartOnly && f.key === 'name'})),
        },
        {title: '家乡英雄', items: (catalog?.heroes || []).map(x => ({key: `heroes.${x.key}`, label: x.label, icon: icons.heroes?.[x.key]}))},
        {title: '家乡兵种与攻城机器', items: (catalog?.troops || []).map(x => ({key: `troops.${x.key}`, label: x.label, icon: icons.troops?.[x.key]}))},
        {title: '超级兵种', items: (catalog?.super_troops || []).map(x => ({key: `super_troops.${x.key}`, label: x.label, icon: icons.super_troops?.[x.key]}))},
        {title: '法术', items: (catalog?.spells || []).map(x => ({key: `spells.${x.key}`, label: x.label, icon: icons.spells?.[x.key]}))},
        {title: '战宠', items: (catalog?.pets || []).map(x => ({key: `pets.${x.key}`, label: x.label, icon: icons.pets?.[x.key]}))},
        {title: '英雄装备', items: (catalog?.equipments || []).map(x => ({key: `equipments.${x.key}`, label: x.label, icon: icons.equipments?.[x.key]}))},
        {
            title: '夜世界',
            items: [
                ...(catalog?.builder_heroes || []).map(x => ({key: `builder_heroes.${x.key}`, label: x.label, icon: icons.builder_heroes?.[x.key]})),
                ...(catalog?.builder_troops || []).map(x => ({key: `builder_troops.${x.key}`, label: x.label, icon: icons.builder_troops?.[x.key]})),
            ],
        },
        {title: '成就数据', items: (catalog?.achievements || []).map(x => ({key: `achievements.${x.key}`, label: x.label}))},
    ];

    const body = byId('col-body');
    body.replaceChildren();
    for (const g of groups) {
        const sec = element('section', null, 'cs-col-group');
        const head = element('div', null, 'cs-col-group-head');
        head.append(element('h3', g.title), element('span', `${g.items.length}`, 'cs-count-pill'));
        const act = element('div', null, 'cs-col-group-actions');
        const bAll = element('button', '全选', 'plain'); bAll.type = 'button';
        const bNone = element('button', '清空', 'plain'); bNone.type = 'button';
        act.append(bAll, bNone);
        head.append(act);
        sec.append(head);

        const grid = element('div', null, 'cs-col-items');
        const boxes = [];
        for (const it of g.items) {
            const lbl = element('label', null, 'cs-col-item');
            lbl.dataset.search = `${g.title} ${it.label} ${it.key}`.toLowerCase();
            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.value = it.key;
            cb.checked = it.locked || selected.has(it.key);
            cb.disabled = Boolean(it.locked);
            cb.onchange = updateColPickerCount;
            boxes.push(cb);
            lbl.append(cb);
            if (it.icon) lbl.append(imgEl(it.icon, '', it.label));
            lbl.append(element('span', it.label));
            grid.append(lbl);
        }
        bAll.onclick = () => {
            for (const cb of boxes) if (!cb.disabled && !cb.closest('.cs-col-item').hidden) cb.checked = true;
            updateColPickerCount();
        };
        bNone.onclick = () => {
            for (const cb of boxes) if (!cb.disabled && !cb.closest('.cs-col-item').hidden) cb.checked = false;
            updateColPickerCount();
        };
        sec.append(grid);
        body.append(sec);
    }
    updateColPickerCount();
    openDialog('columns-dialog');
}

function commitColumnPicker() {
    if (!colPickerContext) return;
    const picked = [...byId('col-body').querySelectorAll('input[type="checkbox"]:checked')].map(cb => cb.value);
    if (colPickerContext.chartOnly) {
        saveTrendMetrics(picked);
    } else {
        saveColumns(colPickerContext.scope, picked);
    }
    closeDialog('columns-dialog');
    colPickerContext.onSave?.(picked);
}

// ---------- Player Trends Dialog ----------
function formatDateISO(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const d = String(date.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
}

function applyTrendRange(range) {
    for (const btn of document.querySelectorAll('[data-trend-range]')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.trendRange === range));
    }
    if (range === 'all') {
        byId('trend-start').value = '';
        byId('trend-end').value = '';
        return;
    }
    const days = Number(range);
    const end = new Date();
    const start = new Date();
    start.setDate(end.getDate() - (days - 1));
    byId('trend-start').value = formatDateISO(start);
    byId('trend-end').value = formatDateISO(end);
}

function openTrendsDialog() {
    const picked = playerPicked[activeTab];
    if (!isGroupTab(activeTab) || !picked?.size || picked.size > TREND_LIMIT) return;

    const players = playersCache[activeTab].filter(p => picked.has(p.tag));
    trendSelection = {group_type: activeTab, tags: players.map(p => p.tag)};
    byId('trend-player-count').textContent = `${players.length} 人`;
    const names = byId('trend-players');
    names.textContent = `${groupTitle(activeTab)} · ${players.map(p => p.name || p.tag).join('、')}`;
    names.title = names.textContent;
    renderTrendMetricsSummary();
    openDialog('trends-dialog');
    byId('trends-dialog').querySelector('.cs-dialog-scroll').scrollTop = 0;
    runTrends();
}

function renderTrendMetricsSummary() {
    byId('trend-metric-count').textContent = trendMetrics.length;
    const box = byId('trend-metrics-summary');
    box.replaceChildren();
    if (!trendMetrics.length) {
        box.append(element('span', '未选择指标', 'muted'));
        return;
    }
    for (const m of trendMetrics) {
        const tag = element('span', null, 'cs-metric-tag');
        tag.append(element('span', metricLabel(m)));
        if (trendMetrics.length > 1) {
            const rm = element('button', '×');
            rm.type = 'button';
            rm.ariaLabel = `移除 ${metricLabel(m)}`;
            rm.onclick = () => {
                saveTrendMetrics(trendMetrics.filter(x => x !== m));
                renderTrendMetricsSummary();
                runTrends();
            };
            tag.append(rm);
        }
        box.append(tag);
    }
}

async function runTrends() {
    const dialog = byId('trends-dialog');
    if (!dialog.open) return;
    const request = ++trendRequest;
    const container = byId('trends-charts');
    const status = byId('trends-empty-text');
    container.replaceChildren();
    lastTrendResult = null;
    byId('trend-export-csv').disabled = true;
    byId('trends-empty').hidden = false;
    byId('trend-retry').hidden = true;

    const start_date = byId('trend-start').value || null;
    const end_date = byId('trend-end').value || null;
    if (start_date && end_date && start_date > end_date) {
        status.textContent = '开始日期不能晚于结束日期。';
        return;
    }
    if (trendMetrics.length > TREND_LIMIT) {
        status.textContent = `最多支持 ${TREND_LIMIT} 项指标，请重新选择。`;
        return;
    }
    status.textContent = '正在生成趋势图…';
    try {
        const res = await api('/search/trends', 'POST', {
            ...trendSelection,
            metrics: trendMetrics,
            start_date,
            end_date,
        });
        if (request !== trendRequest || !dialog.open) return;
        if (!res.dates.length) {
            status.textContent = '所选时间内暂无玩家快照。请调整日期，或返回玩家列表点击「更新数据」。';
            return;
        }
        container.replaceChildren(...res.charts.map(chart =>
            renderTrendCard(res.dates, chart, metricLabel(chart.metric))));
        lastTrendResult = res;
        byId('trends-empty').hidden = true;
        byId('trend-export-csv').disabled = false;
    } catch (err) {
        if (request !== trendRequest || !dialog.open) return;
        status.textContent = err.message;
        byId('trend-retry').hidden = false;
    }
}

// ---------- Config Tab ----------
function savedScheduleMode() {
    if (!appState?.auto_daily_sync) return 'off';
    return appState.daily_sync_time ? 'timed' : 'open';
}

function renderConfigTab() {
    if (!appState) return;
    const {auth, counts, last_sync_at} = appState;
    const badge = byId('cs-auth-pill');
    const meta = byId('cfg-status-meta');
    if (auth.configured) {
        badge.textContent = '已配置';
        badge.className = 'badge online cs-auth-status';
        const parts = [auth.mode === 'developer' ? '开发者账号' : 'API Token', auth.hint, auth.source === 'saved' ? '本机保存' : '环境变量'];
        if (auth.active_ip) parts.push(`出口 IP：${auth.active_ip}`);
        meta.textContent = parts.join(' · ');
        meta.className = 'cs-status-strip is-ok';
    } else {
        badge.textContent = '未配置';
        badge.className = 'badge warn cs-auth-status';
        meta.textContent = '绑定开发者账号或 API Token 后即可更新数据。';
        meta.className = 'cs-status-strip';
    }
    byId('cfg-clear').hidden = !auth.bound;
    if (!scheduleDirty) {
        byId('cfg-schedule-form').elements.mode.value = savedScheduleMode();
        byId('cfg-sync-time').value = appState.daily_sync_time || '08:00';
        byId('cfg-min-update-minutes').value = appState.min_update_minutes ?? 15;
        renderSchedule();
    }
    byId('cfg-last-sync').textContent = last_sync_at
        ? `上次全量更新成功 · ${last_sync_at}`
        : appState.last_sync_attempt_at
            ? `尚无成功的全量快照 · 上次尝试 ${appState.last_sync_attempt_at}`
            : '尚未完成全量更新';

    const dbGrid = byId('cfg-db-stats');
    dbGrid.replaceChildren();
    const tiles = [
        ...groupsList.map(g => ({label: g.name, val: `${g.count ?? 0}`})),
        {label: '关注部落', val: `${counts.clans ?? 0}`},
        {label: '每日历史快照', val: fmtNum(counts.snapshots ?? 0)},
        {label: '已存历史战绩', val: fmtNum(counts.war_logs ?? 0)},
    ];
    for (const t of tiles) {
        const card = element('div', null, 'cs-db-tile');
        card.append(element('span', t.label), element('strong', t.val));
        dbGrid.append(card);
    }
}

function renderSchedule() {
    const mode = byId('cfg-schedule-form').elements.mode.value;
    const timed = mode === 'timed';
    byId('cfg-time-field').hidden = !timed;
    byId('cfg-sync-time').disabled = !timed;
    const needsRestart = appState?.min_update_minutes === undefined;
    byId('cfg-schedule-save').disabled = !scheduleDirty || needsRestart;
    const help = byId('cfg-schedule-help');
    if (needsRestart) {
        help.textContent = '请重启本机控制台服务并刷新页面，以启用最小更新间隔。';
    } else if (timed) {
        help.textContent = '每天按本机时间更新所有分组和关注部落。请保持控制台运行，浏览器可关闭。';
    } else if (mode === 'open') {
        help.textContent = '每天首次打开数据查询页时，自动更新所有玩家分组和关注部落。';
    } else {
        help.textContent = '关闭自动更新后，仍可手动更新全部快照、单个分组或关注部落。';
    }
    const status = byId('cfg-schedule-status');
    if (scheduleDirty) status.textContent = needsRestart ? '' : '尚未保存';
    else if (mode === 'off') status.textContent = '自动更新已关闭';
    else if (!appState.auth.configured) status.textContent = '请先配置 API 凭证';
    else if (!appState.counts.clans && !groupsList.some(g => g.count)) status.textContent = '请先添加玩家或部落';
    else if (timed) status.textContent = `下次更新 ${appState.next_sync_at}`;
    else status.textContent = appState.last_sync_date === appState.today ? '今日已完成全量更新' : '自动更新已启用';
}

async function saveSchedule(evt) {
    evt.preventDefault();
    const mode = byId('cfg-schedule-form').elements.mode.value;
    const body = {
        auto_daily_sync: mode !== 'off',
        min_update_minutes: byId('cfg-min-update-minutes').valueAsNumber,
    };
    if (mode === 'timed') body.daily_sync_time = byId('cfg-sync-time').value;
    else if (mode === 'open' && appState?.daily_sync_time) body.daily_sync_time = '';
    showBannerError('');
    byId('cfg-schedule-save').disabled = true;
    byId('cfg-sync-mode').disabled = true;
    byId('cfg-sync-time').disabled = true;
    byId('cfg-min-update-minutes').disabled = true;
    try {
        const st = await api('/search/settings', 'PATCH', body);
        scheduleDirty = false;
        renderState(st);
    } catch (err) {
        showBannerError(err.message);
        renderSchedule();
    } finally {
        byId('cfg-sync-mode').disabled = false;
        byId('cfg-min-update-minutes').disabled = false;
    }
}

function setAuthModeUI(mode) {
    authMode = mode;
    for (const btn of document.querySelectorAll('[data-auth-mode]')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.authMode === mode));
    }
    byId('cfg-dev-fields').hidden = mode !== 'developer';
    byId('cfg-token-fields').hidden = mode !== 'token';
}

async function submitCredentials(evt) {
    evt.preventDefault();
    showBannerError('');
    byId('cfg-save').disabled = true;
    try {
        const body = authMode === 'developer'
            ? {mode: 'developer', email: byId('cfg-email').value.trim(), password: byId('cfg-password').value.trim()}
            : {mode: 'token', token: byId('cfg-token').value.trim()};
        const st = await api('/search/credentials', 'PUT', body);
        renderState(st);
        byId('cfg-password').value = '';
        byId('cfg-token').value = '';
        const resNode = byId('cfg-test-result');
        resNode.textContent = '凭证已保存，可点击「测试查询」验证官方 API 连通性。';
        resNode.className = 'cs-test-result is-ok';
        resNode.hidden = false;
    } catch (err) {
        showBannerError(err.message);
    } finally {
        byId('cfg-save').disabled = false;
    }
}

async function runConnectionTest(evt) {
    evt.preventDefault();
    showBannerError('');
    const resNode = byId('cfg-test-result');
    resNode.textContent = '正在请求官方 API…';
    resNode.className = 'cs-test-result';
    resNode.hidden = false;
    byId('cfg-test-btn').disabled = true;
    try {
        const tag = byId('cfg-test-tag').value.trim() || '#QRYU2892P';
        const res = await api('/search/test', 'POST', {tag});
        const p = res.sample_player;
        resNode.textContent = `连接成功 · ${p.name} (${p.tag}) · ${p.town_hall} 本 · ${fmtNum(p.trophies)} 杯${p.clan_name ? ` · 部落 ${p.clan_name}` : ''}`;
        resNode.className = 'cs-test-result is-ok';
        loadState(false);
    } catch (err) {
        resNode.textContent = `测试失败：${err.message}`;
        resNode.className = 'cs-test-result is-err';
    } finally {
        byId('cfg-test-btn').disabled = false;
    }
}

async function startSync(scope) {
    showBannerError('');
    try {
        const st = await api('/search/sync', 'POST', {scope});
        renderState(st);
    } catch (err) {
        showBannerError(err.message);
    }
}

// ---------- Wire Events & Bootstrap ----------
function bindEvents() {
    window.addEventListener('hashchange', () => {
        setTabFromHash();
        if (activeTab === 'config') loadState();
    });

    byId('cs-error-close').addEventListener('click', () => {
        if (activeTab === 'lookup') lookupPage.error = '';
        showBannerError('');
    });

    for (const btn of document.querySelectorAll('[data-close-dialog]')) {
        btn.addEventListener('click', () => closeDialog(btn.dataset.closeDialog));
    }

    // Close dialog when clicking outside backdrop
    for (const dlg of document.querySelectorAll('dialog.cs-dialog')) {
        dlg.addEventListener('click', evt => {
            if (evt.target === dlg) dlg.close();
        });
    }

    showLookupPage(/^#\/?lookup\/clan$/.test(location.hash) ? lookupPages.clan : lookupPages.player);

    // Global sync
    byId('cs-sync-all').addEventListener('click', () => startSync('all'));

    // Custom group management
    byId('btn-create-group').addEventListener('click', () => openGroupForm('create'));
    byId('btn-rename-group').addEventListener('click', () => openGroupForm('rename', activeTab));
    byId('btn-delete-group').addEventListener('click', handleDeleteGroup);
    byId('group-form').addEventListener('submit', submitGroupForm);

    // Players toolbar & empty state buttons
    byId('players-search').addEventListener('input', () => {
        if (isPlayerTab(activeTab)) renderPlayersTable(activeTab);
    });
    const openAddPlayer = () => openPlayerForm('add', activeTab);
    const openImportPlayers = () => {
        byId('ir-title').textContent = `批量导入到「${groupTitle(activeTab)}」`;
        byId('ir-feedback').hidden = true;
        openDialog('import-players-dialog');
    };
    byId('btn-add-player').addEventListener('click', openAddPlayer);
    byId('btn-import-workbench').addEventListener('click', openWorkbenchImportDialog);
    byId('btn-import-players').addEventListener('click', openImportPlayers);
    for (const btn of document.querySelectorAll('[data-empty-action="add-player"]')) {
        btn.addEventListener('click', openAddPlayer);
    }
    for (const btn of document.querySelectorAll('[data-empty-action="import-workbench"]')) {
        btn.addEventListener('click', openWorkbenchImportDialog);
    }
    for (const btn of document.querySelectorAll('[data-empty-action="import-players"]')) {
        btn.addEventListener('click', openImportPlayers);
    }
    byId('btn-update-players').addEventListener('click', () => startSync(activeTab));
    byId('btn-select-columns').addEventListener('click', () => {
        openColumnPicker(activeTab, `选择「${groupTitle(activeTab)}」显示列`, () => renderPlayersTable(activeTab));
    });
    byId('btn-player-wars').addEventListener('click', () => openWarDialogForGroup(activeTab));
    byId('btn-player-trends').addEventListener('click', openTrendsDialog);
    byId('players-clear-pick').addEventListener('click', () => {
        if (isPlayerTab(activeTab)) {
            playerPicked[activeTab].clear();
            renderPlayersTable(activeTab);
        }
    });

    byId('player-form').addEventListener('submit', submitPlayerForm);

    // Players bulk import
    byId('ir-file').addEventListener('change', async evt => {
        const file = evt.target.files?.[0];
        if (!file) return;
        byId('ir-text').value = await file.text();
        updateBulkImportPreview();
    });
    byId('ir-text').addEventListener('input', updateBulkImportPreview);
    byId('import-players-form').addEventListener('submit', submitImportPlayers);
    byId('import-workbench-form').addEventListener('submit', submitWorkbenchImport);
    byId('wb-device-filter').addEventListener('change', renderWorkbenchDevices);
    byId('wb-select-all').addEventListener('click', () => {
        for (const dev of wbVisibleDevices()) {
            for (const acc of dev.accounts) {
                if (acc.valid_tag && !acc.already_in_group) {
                    wbPicked.set(acc.tag, {tag: acc.tag, note: wbAccountNote(dev, acc)});
                }
            }
        }
        renderWorkbenchDevices();
    });
    byId('wb-clear-all').addEventListener('click', () => {
        for (const dev of wbVisibleDevices()) {
            for (const acc of dev.accounts) wbPicked.delete(acc.tag);
        }
        renderWorkbenchDevices();
    });

    // Clans toolbar & view switcher
    for (const btn of document.querySelectorAll('[data-clan-view]')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.clanView === clanViewMode));
        btn.addEventListener('click', () => setClanViewUI(btn.dataset.clanView));
    }
    byId('clans-search').addEventListener('input', renderClansView);
    const openAddClan = () => {
        byId('cf-feedback').hidden = true;
        openDialog('clan-form-dialog');
    };
    byId('btn-add-clan').addEventListener('click', openAddClan);
    for (const btn of document.querySelectorAll('[data-empty-action="add-clan"]')) {
        btn.addEventListener('click', openAddClan);
    }
    byId('clan-form').addEventListener('submit', submitAddClan);
    byId('btn-update-clans').addEventListener('click', () => startSync('clans'));
    byId('btn-clan-wars').addEventListener('click', () => {
        const tags = clanPicked.size ? [...clanPicked] : clansCache.map(c => c.tag);
        if (!tags.length) { showBannerError('暂无可查询的部落。'); return; }
        openWarDialogForClans(tags, activeTab === 'clan_history' ? '历史部落 · 当前对战' : '关注部落 · 当前对战');
    });
    byId('clans-clear-pick').addEventListener('click', () => {
        clanPicked.clear();
        renderClansView();
    });
    for (const btn of document.querySelectorAll('[data-wl-tab]')) {
        btn.addEventListener('click', () => setWarLogTab(btn.dataset.wlTab));
    }

    // Column picker modal buttons & search
    byId('col-search').addEventListener('input', filterColPicker);
    byId('col-save').addEventListener('click', commitColumnPicker);
    byId('col-reset').addEventListener('click', () => {
        if (!colPickerContext) return;
        if (colPickerContext.chartOnly) {
            saveTrendMetrics(['trophies', 'war_stars', 'home_heroes_sum']);
        } else {
            try { localStorage.removeItem(STORAGE_COL_PREFIX + colPickerContext.scope); } catch {}
        }
        closeDialog('columns-dialog');
        colPickerContext.onSave?.();
    });

    // Trends controls & range presets
    byId('trends-dialog').addEventListener('close', () => {
        if (byId('trends-dialog').open) return;
        trendSelection = null;
        lastTrendResult = null;
        byId('trends-charts').replaceChildren();
    });
    applyTrendRange('all');
    for (const btn of document.querySelectorAll('[data-trend-range]')) {
        btn.addEventListener('click', () => {
            applyTrendRange(btn.dataset.trendRange);
            runTrends();
        });
    }
    for (const id of ['trend-start', 'trend-end']) {
        byId(id).addEventListener('change', () => {
            for (const btn of document.querySelectorAll('[data-trend-range]')) {
                btn.setAttribute('aria-pressed', 'false');
            }
            runTrends();
        });
    }
    byId('trend-pick-metrics').addEventListener('click', () => {
        openColumnPicker('trends', '选择趋势对比指标', () => {
            renderTrendMetricsSummary();
            runTrends();
        }, {chartOnly: true, initial: trendMetrics});
    });
    byId('trend-retry').addEventListener('click', runTrends);
    byId('trend-export-csv').addEventListener('click', () => {
        if (lastTrendResult) exportTrendsCsv(lastTrendResult.dates, lastTrendResult.charts, metricLabel);
    });

    // Config controls
    bindSyncLogs();
    for (const btn of document.querySelectorAll('[data-auth-mode]')) {
        btn.addEventListener('click', () => setAuthModeUI(btn.dataset.authMode));
    }
    byId('cfg-form').addEventListener('submit', submitCredentials);
    byId('cfg-clear').addEventListener('click', async () => {
        if (!confirm('确定清除本机保存的官方 API 凭证吗？')) return;
        try {
            const st = await api('/search/credentials', 'DELETE');
            renderState(st);
        } catch (err) {
            showBannerError(err.message);
        }
    });
    byId('cfg-test-form').addEventListener('submit', runConnectionTest);
    byId('cfg-schedule-form').addEventListener('input', () => {
        if (!appState) return;
        const savedMode = savedScheduleMode();
        scheduleDirty = byId('cfg-schedule-form').elements.mode.value !== savedMode
            || (savedMode === 'timed' && byId('cfg-sync-time').value !== appState.daily_sync_time)
            || byId('cfg-min-update-minutes').valueAsNumber !== appState.min_update_minutes;
        renderSchedule();
    });
    byId('cfg-schedule-form').addEventListener('submit', saveSchedule);
    // A scheduled job may start while the page is idle.
    setInterval(() => {
        if (activeTab === 'config' && !document.hidden && appState?.next_sync_at && !pollTimer) loadState();
    }, 15000);
}

async function init() {
    initSidebarToggle('autoclash:search:sidebarCollapsed', '数据查询导航');
    bindEvents();
    renderRecentLookups();
    renderGroupsNav();
    try {
        catalog = await api('/search/catalog');
        await loadState(true);
        await importRecentLookups();
    } catch (err) {
        showBannerError(err.message);
    }
    setTabFromHash();
}

init();
