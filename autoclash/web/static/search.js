import {api, byId, checkbox, element, formatDateTime} from './api.js';
import {initSidebarToggle} from './sidebar.js';
import {exportTrendsCsv, renderTrendCard} from './search_charts.js';

const STATIC_TABS = new Set(['lookup', 'clans', 'trends', 'config']);
const STORAGE_COL_PREFIX = 'autoclash:search:cols:';
const STORAGE_TREND_METRICS = 'autoclash:search:trend_metrics';

let catalog = null;
let appState = null;
let groupsList = [
    {key: 'my_player', name: '我的玩家', is_system: true, count: 0},
    {key: 'focus_player', name: '关注玩家', is_system: true, count: 0},
];
let activeTab = 'lookup';
let lookupKind = 'player';
let authMode = 'developer';
let pollTimer = null;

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

function groupTitle(key) {
    return getGroupObj(key)?.name || key;
}

function ensureGroupState(key) {
    if (!playersCache[key]) playersCache[key] = [];
    if (!playerPicked[key]) playerPicked[key] = new Set();
    if (!playerSort[key]) playerSort[key] = {key: 'id', asc: true};
}

// Clans cache & UI state
let clansCache = [];
const clanPicked = new Set();
const clanSort = {key: 'id', asc: true};

// Current clan detail state (for member column customization)
let activeClanDetail = null;
const clanMemberSort = {key: 'trophies', asc: false};

// Warlog dialog state
let activeWarLogClanTag = '';

// Trends state
let trendSelectedPlayers = new Set();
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

function showBannerError(msg) {
    const node = byId('cs-banner-error');
    node.textContent = msg || '';
    node.hidden = !msg;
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

function warFreqLabel(f) {
    return catalog?.war_frequencies?.[f] || f || '';
}

function metricLabel(metric) {
    if (!catalog) return metric;
    if (!metric.includes('.')) {
        const f = catalog.player_info_fields.find(x => x.key === metric);
        return f ? f.label : metric;
    }
    const [cat, name] = metric.split('.', 2);
    const list = catalog[cat];
    if (Array.isArray(list)) {
        const found = list.find(x => x.key === name);
        if (found) return found.label;
    }
    return name;
}

function metricValue(player, metric) {
    if (!metric.includes('.')) return player[metric];
    const [cat, name] = metric.split('.', 2);
    const sec = player.payload?.[cat];
    if (!sec) return 0;
    const item = sec[name];
    if (item == null) return 0;
    if (typeof item === 'object') {
        return cat === 'achievements' ? (item.value ?? 0) : (item.level ?? 0);
    }
    return item;
}

function defaultColumnsFor(scope) {
    if (!catalog) return ['name', 'tag', 'town_hall', 'trophies'];
    return catalog.player_info_fields
        .filter(f => f.default && (!f.my_only || scope === 'my_player'))
        .map(f => f.key);
}

function getColumns(scope) {
    try {
        const raw = localStorage.getItem(STORAGE_COL_PREFIX + scope);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed) && parsed.length) {
                return parsed.includes('name') ? parsed : ['name', ...parsed];
            }
        }
    } catch {}
    return defaultColumnsFor(scope);
}

function saveColumns(scope, cols) {
    const clean = cols.includes('name') ? cols : ['name', ...cols];
    try { localStorage.setItem(STORAGE_COL_PREFIX + scope, JSON.stringify(clean)); } catch {}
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

function openDialog(id) {
    byId(id).showModal();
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
    const clanCnt = byId('cnt-clans');
    if (clanCnt && appState?.counts) clanCnt.textContent = appState.counts.clans ?? 0;

    // Sync trend-group dropdown options
    const sel = byId('trend-group');
    const prev = sel.value;
    sel.replaceChildren(...groupsList.map(g => new Option(g.name, g.key)));
    if (groupsList.some(g => g.key === prev)) sel.value = prev;
    else if (groupsList.length) sel.value = groupsList[0].key;
}

function renderState(state) {
    const wasBusy = appState?.busy;
    appState = state;
    if (Array.isArray(state.groups) && state.groups.length) {
        groupsList = state.groups;
    }
    renderGroupsNav();

    const authPill = byId('cs-auth-pill');
    if (state.auth.configured) {
        authPill.textContent = state.auth.mode === 'developer' ? `API 已连接 (${state.auth.hint})` : `Token 已绑定 (${state.auth.hint})`;
        authPill.className = 'badge online';
    } else {
        authPill.textContent = '未配置 API';
        authPill.className = 'badge warn';
    }

    byId('cs-sync-all').disabled = state.busy || !state.auth.configured;

    const jobBar = byId('cs-banner-job');
    if (state.job && (state.busy || state.job.status === 'running')) {
        jobBar.hidden = false;
        jobBar.className = 'cs-banner info';
        byId('cs-job-text').textContent = state.job.message;
    } else if (state.job && state.job.status === 'error') {
        jobBar.hidden = true;
        showBannerError(state.job.message);
    } else if (state.job && state.job.status === 'done' && wasBusy) {
        jobBar.hidden = false;
        jobBar.className = 'cs-banner info';
        byId('cs-job-text').textContent = state.job.message;
        // Refresh current view data after sync finishes
        refreshCurrentTab();
    } else if (!state.busy && !state.job) {
        jobBar.hidden = true;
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
    const tab = (STATIC_TABS.has(raw) || isGroupTab(raw)) ? raw : 'lookup';
    activeTab = tab;

    for (const link of document.querySelectorAll('.cs-nav a')) {
        if (link.dataset.tab === tab) {
            link.setAttribute('aria-current', 'page');
            byId('cs-title').textContent = link.title;
        } else link.removeAttribute('aria-current');
    }

    const groupActive = isGroupTab(tab);
    byId('tab-lookup').hidden = tab !== 'lookup';
    byId('tab-players').hidden = !groupActive;
    byId('tab-clans').hidden = tab !== 'clans';
    byId('tab-trends').hidden = tab !== 'trends';
    byId('tab-config').hidden = tab !== 'config';

    refreshCurrentTab();
}

async function refreshCurrentTab() {
    if (isGroupTab(activeTab)) {
        await loadPlayers(activeTab);
    } else if (activeTab === 'clans') {
        await loadClans();
    } else if (activeTab === 'trends') {
        await loadTrendsPlayers();
    } else if (activeTab === 'config') {
        renderConfigTab();
    }
}

// ---------- Lookup Tab ----------
async function handleLookup(evt) {
    evt.preventDefault();
    showBannerError('');
    const tag = byId('lookup-tag').value.trim();
    if (!tag) return;
    const btn = byId('lookup-submit');
    btn.disabled = true;
    btn.querySelector('span').textContent = '查询中…';
    const box = byId('lookup-result');
    box.hidden = true;
    try {
        if (lookupKind === 'player') {
            const player = await api(`/search/lookup/player?tag=${encodeURIComponent(tag)}`);
            box.replaceChildren(buildPlayerDetailNode(player, {inline: true}));
            box.hidden = false;
        } else {
            const clan = await api(`/search/lookup/clan?tag=${encodeURIComponent(tag)}`);
            box.replaceChildren(buildOnlineClanCard(clan));
            box.hidden = false;
        }
    } catch (err) {
        showBannerError(err.message);
    } finally {
        btn.disabled = false;
        btn.querySelector('span').textContent = '立即查询';
    }
}

function buildOnlineClanCard(clan) {
    const card = element('div', null, 'cs-detail-card');
    const head = element('div', null, 'cs-detail-head');
    const title = element('div', null, 'cs-detail-title');
    if (clan.badge_url) title.append(imgEl(assetUrl(clan.badge_url), 'th-hero', clan.name));
    const txt = element('div');
    txt.append(element('h3', `${clan.name} (Lv.${clan.level})`), element('code', clan.tag));
    title.append(txt);

    const actions = element('div', null, 'cs-detail-actions');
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
    const warBtn = element('button', '查看当前对战');
    warBtn.type = 'button';
    warBtn.onclick = () => openWarDialogForClans([clan.tag], `部落 ${clan.name} 当前对战`);
    actions.append(warBtn, followBtn);
    head.append(title, actions);
    card.append(head);

    card.append(buildClanStatsGrid(clan));
    if (clan.description) card.append(element('p', clan.description, 'cs-desc'));

    const members = clan.payload?.member_summary || [];
    if (members.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `部落成员预览 (${members.length})`));
        const wrap = element('div', null, 'table-wrap');
        const tbl = element('table', null, 'data-table cs-table');
        const thead = element('thead');
        const tr = element('tr');
        for (const h of ['排名', '名称', '标签', '大本', '职位', '奖杯', '捐兵', '收兵', '操作']) {
            tr.append(element('th', h));
        }
        thead.append(tr);
        const tbody = element('tbody');
        for (const m of members) {
            const r = element('tr');
            r.append(
                element('td', m.clan_rank),
                element('td', m.name, 'align-left'),
                element('td', m.tag),
                element('td', `TH${m.town_hall}`),
                element('td', roleLabel(m.role)),
                element('td', fmtNum(m.trophies)),
                element('td', fmtNum(m.donations)),
                element('td', fmtNum(m.received)),
            );
            const opTd = element('td');
            const detailBtn = element('button', '查询详情', 'plain');
            detailBtn.type = 'button';
            detailBtn.onclick = () => lookupAndShowPlayerModal(m.tag);
            opTd.append(detailBtn);
            r.append(opTd);
            tbody.append(r);
        }
        tbl.append(thead, tbody);
        wrap.append(tbl);
        sec.append(wrap);
        card.append(sec);
    }
    return card;
}

async function lookupAndShowPlayerModal(tag) {
    showBannerError('');
    try {
        const player = await api(`/search/lookup/player?tag=${encodeURIComponent(tag)}`);
        openPlayerDetailDialog(player);
    } catch (err) {
        showBannerError(err.message);
    }
}

// ---------- Player Detail Renderer (shared by Lookup & Modal) ----------
function unitPill(name, label, level, maxLevel, iconUrl, extraClass = '') {
    const isMax = maxLevel > 0 && level >= maxLevel;
    const pill = element('span', null, `cs-unit-pill${isMax ? ' is-max' : ''} ${extraClass}`.trim());
    if (iconUrl) pill.append(imgEl(iconUrl, '', label));
    pill.append(element('span', label));
    const lvlText = maxLevel > 0 ? `${level}/${maxLevel}` : String(level);
    pill.append(element('strong', lvlText));
    return pill;
}

function buildPlayerDetailNode(player, {inline = false} = {}) {
    const card = element('div', null, inline ? 'cs-detail-card' : '');
    const icons = catalog?.icons || {};
    const payload = player.payload || {};

    // Header
    const head = element('div', null, 'cs-detail-head');
    const title = element('div', null, 'cs-detail-title');
    const thIcon = icons.town_hall?.[String(player.town_hall)];
    if (thIcon) title.append(imgEl(thIcon, 'th-hero', `TH${player.town_hall}`));
    const titleMeta = element('div');
    const nameRow = element('h3', player.name || player.tag);
    const subParts = [player.tag, `大本 ${player.town_hall}${player.town_hall_weapon ? ` (武器 ${player.town_hall_weapon}星)` : ''}`];
    if (player.builder_hall) subParts.push(`夜本 ${player.builder_hall}`);
    if (player.clan_name) subParts.push(`部落：${player.clan_name} (${roleLabel(player.role)})`);
    if (player.email) subParts.push(`邮箱：${player.email}`);
    if (player.bind_date) subParts.push(`绑定：${player.bind_date}`);
    if (player.note) subParts.push(`备注：${player.note}`);
    titleMeta.append(nameRow, element('p', subParts.join(' · '), 'muted'));
    title.append(titleMeta);

    const actions = element('div', null, 'cs-detail-actions');
    const inGroups = new Set(player.in_groups || []);
    for (const grpObj of groupsList) {
        const grp = grpObj.key;
        const label = grpObj.name;
        const exists = inGroups.has(grp);
        const btn = element('button', exists ? `已在${label}` : `+ 加入${label}`, exists ? 'plain' : '');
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
                if (activeTab === grp) loadPlayers(grp);
            } catch (err) {
                showBannerError(err.message);
                btn.disabled = false;
            }
        };
        actions.append(btn);
    }
    head.append(title, actions);
    card.append(head);

    // Core Stat Boxes
    const statGrid = element('div', null, 'cs-stat-grid');
    const stats = [
        {label: '经验等级', val: player.exp_level, icon: '/search_icons/player/info/exp_icon.png'},
        {label: player.league_name || '当前奖杯', val: fmtNum(player.trophies), icon: player.league_icon_url ? assetUrl(player.league_icon_url) : '/search_icons/league/noLeague.png'},
        {label: '最高奖杯', val: fmtNum(player.best_trophies), icon: '/search_icons/player/info/legend_trophies.png'},
        {label: '战星', val: fmtNum(player.war_stars), icon: '/search_icons/player/info/war_star_icon.png'},
        {label: '增援 / 接收', val: `${fmtNum(player.donations)} / ${fmtNum(player.received)}`, icon: '/search_icons/player/info/donation_icon.png'},
        {label: '进攻 / 防守胜场', val: `${fmtNum(player.attack_wins)} / ${fmtNum(player.defense_wins)}`, icon: '/search_icons/player/info/attack_icon.png'},
        {label: '都城贡献', val: fmtNum(player.capital_gold), icon: '/search_icons/player/info/capital_gold.png'},
        {label: '夜世界奖杯', val: `${fmtNum(player.builder_base_trophies)} (高 ${fmtNum(player.best_builder_base_trophies)})`, icon: '/search_icons/player/info/builder_base_icon.png'},
    ];
    if (player.legend_trophies) {
        stats.push({label: '传奇奖杯', val: fmtNum(player.legend_trophies), icon: '/search_icons/player/info/legend_trophies.png'});
    }
    if (player.clan_name) {
        stats.push({label: `部落 (${roleLabel(player.role)})`, val: player.clan_name, icon: player.clan_badge_url ? assetUrl(player.clan_badge_url) : ''});
    }
    for (const s of stats) {
        const box = element('div', null, 'cs-stat-box');
        if (s.icon) box.append(imgEl(s.icon, '', s.label));
        const inner = element('div');
        inner.append(element('span', s.label), element('strong', String(s.val ?? '—')));
        box.append(inner);
        statGrid.append(box);
    }
    card.append(statGrid);

    // Home Heroes
    const heroesMap = payload.heroes || {};
    const heroNames = [...new Set([...(catalog?.heroes || []).map(h => h.key), ...Object.keys(heroesMap)])];
    const heroItems = heroNames.filter(k => heroesMap[k]?.level > 0);
    if (heroItems.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `家乡英雄（总和 ${player.home_heroes_sum || 0}）`));
        const grid = element('div', null, 'cs-unit-grid');
        for (const name of heroItems) {
            const h = heroesMap[name];
            grid.append(unitPill(name, metricLabel(`heroes.${name}`), h.level, h.max_level, icons.heroes?.[name]));
        }
        sec.append(grid);
        card.append(sec);
    }

    // Hero Equipment grouped by hero (highlighting currently equipped gear)
    const equipMap = payload.equipments || {};
    const equippedSet = new Set(Object.values(payload.equipped || {}).flat());
    if (Object.keys(equipMap).length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `英雄装备（已解锁 ${Object.keys(equipMap).length} 件，金色标注为当前佩戴）`));
        const groupsWrap = element('div', null, 'cs-equip-groups');
        const usedKeys = new Set();
        for (const group of (catalog?.equipment_by_hero || [])) {
            const owned = group.items.filter(it => equipMap[it.key]?.level > 0);
            if (!owned.length) continue;
            const gBox = element('div', null, 'cs-equip-group');
            const h5 = element('h5');
            if (icons.heroes?.[group.hero]) h5.append(imgEl(icons.heroes[group.hero], '', group.hero_label));
            h5.append(document.createTextNode(group.hero_label));
            gBox.append(h5);
            const gGrid = element('div', null, 'cs-unit-grid');
            for (const it of owned) {
                usedKeys.add(it.key);
                const e = equipMap[it.key];
                gGrid.append(unitPill(it.key, it.label, e.level, e.max_level, icons.equipments?.[it.key], equippedSet.has(it.key) ? 'is-equipped' : ''));
            }
            gBox.append(gGrid);
            groupsWrap.append(gBox);
        }
        const extra = Object.keys(equipMap).filter(k => !usedKeys.has(k) && equipMap[k]?.level > 0);
        if (extra.length) {
            const gBox = element('div', null, 'cs-equip-group');
            gBox.append(element('h5', '其他 / 新增装备'));
            const gGrid = element('div', null, 'cs-unit-grid');
            for (const k of extra) {
                const e = equipMap[k];
                gGrid.append(unitPill(k, k, e.level, e.max_level, icons.equipments?.[k], equippedSet.has(k) ? 'is-equipped' : ''));
            }
            gBox.append(gGrid);
            groupsWrap.append(gBox);
        }
        sec.append(groupsWrap);
        card.append(sec);
    }

    // Pets
    const petsMap = payload.pets || {};
    const petNames = [...new Set([...(catalog?.pets || []).map(p => p.key), ...Object.keys(petsMap)])].filter(k => petsMap[k]?.level > 0);
    if (petNames.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `战宠 (${petNames.length})`));
        const grid = element('div', null, 'cs-unit-grid');
        for (const name of petNames) {
            const p = petsMap[name];
            grid.append(unitPill(name, metricLabel(`pets.${name}`), p.level, p.max_level, icons.pets?.[name]));
        }
        sec.append(grid);
        card.append(sec);
    }

    // Home Troops
    const troopsMap = payload.troops || {};
    const troopNames = [...new Set([...(catalog?.troops || []).map(t => t.key), ...Object.keys(troopsMap)])].filter(k => troopsMap[k]?.level > 0);
    if (troopNames.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `家乡兵种与攻城机器 (${troopNames.length})`));
        const grid = element('div', null, 'cs-unit-grid');
        for (const name of troopNames) {
            const t = troopsMap[name];
            grid.append(unitPill(name, metricLabel(`troops.${name}`), t.level, t.max_level, icons.troops?.[name]));
        }
        sec.append(grid);
        card.append(sec);
    }

    // Spells
    const spellsMap = payload.spells || {};
    const spellNames = [...new Set([...(catalog?.spells || []).map(s => s.key), ...Object.keys(spellsMap)])].filter(k => spellsMap[k]?.level > 0);
    if (spellNames.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `法术 (${spellNames.length})`));
        const grid = element('div', null, 'cs-unit-grid');
        for (const name of spellNames) {
            const s = spellsMap[name];
            grid.append(unitPill(name, metricLabel(`spells.${name}`), s.level, s.max_level, icons.spells?.[name]));
        }
        sec.append(grid);
        card.append(sec);
    }

    // Builder Base
    const bhMap = payload.builder_heroes || {};
    const btMap = payload.builder_troops || {};
    const bhNames = Object.keys(bhMap).filter(k => bhMap[k]?.level > 0);
    const btNames = [...new Set([...(catalog?.builder_troops || []).map(t => t.key), ...Object.keys(btMap)])].filter(k => btMap[k]?.level > 0);
    if (bhNames.length || btNames.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', `夜世界（英雄总和 ${player.builder_heroes_sum || 0}）`));
        const grid = element('div', null, 'cs-unit-grid');
        for (const name of bhNames) {
            const h = bhMap[name];
            grid.append(unitPill(name, metricLabel(`builder_heroes.${name}`), h.level, h.max_level, icons.builder_heroes?.[name]));
        }
        for (const name of btNames) {
            const t = btMap[name];
            grid.append(unitPill(name, metricLabel(`builder_troops.${name}`), t.level, t.max_level, icons.builder_troops?.[name]));
        }
        sec.append(grid);
        card.append(sec);
    }

    // Achievements
    const achMap = payload.achievements || {};
    const achEntries = Object.entries(achMap);
    if (achEntries.length) {
        const sec = element('section', null, 'cs-section');
        const det = document.createElement('details');
        det.open = true;
        det.append(element('summary', `玩家成就 (${achEntries.length})`));
        const grid = element('div', null, 'cs-ach-grid');
        grid.style.marginTop = '10px';
        for (const [k, v] of achEntries) {
            const item = element('div', null, 'cs-ach-item');
            item.append(element('span', metricLabel(`achievements.${k}`)), element('strong', fmtNum(v.value)));
            grid.append(item);
        }
        det.append(grid);
        sec.append(det);
        card.append(sec);
    }

    return card;
}

function openPlayerDetailDialog(player) {
    byId('pd-title').textContent = player.name || player.tag;
    byId('pd-tag').textContent = player.tag;
    byId('pd-body').replaceChildren(buildPlayerDetailNode(player));
    openDialog('player-detail-dialog');
}

// ---------- Players Table (all built-in & custom groups) ----------
async function loadPlayers(group) {
    ensureGroupState(group);
    try {
        const res = await api(`/search/players/${encodeURIComponent(group)}`);
        playersCache[group] = res.players || [];
        renderPlayersTable(group);
    } catch (err) {
        showBannerError(err.message);
    }
}

function renderPlayersTable(group) {
    if (group !== activeTab) return;
    ensureGroupState(group);
    const groupObj = getGroupObj(group);
    byId('cs-title').textContent = groupTitle(group);
    const isCustom = Boolean(groupObj && !groupObj.is_system);
    byId('btn-rename-group').hidden = !isCustom;
    byId('btn-delete-group').hidden = !isCustom;
    const query = byId('players-search').value.trim().toLowerCase();
    const list = playersCache[group] || [];
    const visible = list.filter(p => {
        if (!query) return true;
        return [p.name, p.tag, p.clan_name, p.email, p.note].some(v => String(v || '').toLowerCase().includes(query));
    });

    const sortState = playerSort[group];
    visible.sort((a, b) => {
        const va = metricValue(a, sortState.key);
        const vb = metricValue(b, sortState.key);
        let cmp = 0;
        if (typeof va === 'number' || typeof vb === 'number') {
            cmp = Number(va || 0) - Number(vb || 0);
        } else {
            cmp = String(va || '').localeCompare(String(vb || ''), 'zh-CN', {numeric: true});
        }
        return sortState.asc ? cmp : -cmp;
    });

    const cols = getColumns(group);
    const icons = catalog?.icons || {};
    const picked = playerPicked[group];

    // Header
    const headRow = element('tr');
    const thPick = element('th');
    const allChecked = visible.length > 0 && visible.every(p => picked.has(p.tag));
    thPick.append(checkbox('全选玩家', allChecked, checked => {
        for (const p of visible) {
            if (checked) picked.add(p.tag);
            else picked.delete(p.tag);
        }
        renderPlayersTable(group);
    }));
    headRow.append(thPick, element('th', '操作'));

    for (const col of cols) {
        const th = element('th', null, 'sortable');
        const label = metricLabel(col);
        const iconSrc = colIconSrc(col, icons);
        if (iconSrc) {
            th.append(imgEl(iconSrc, 'col-icon', label));
            th.title = label;
        } else {
            th.textContent = label;
        }
        if (sortState.key === col) {
            th.append(document.createTextNode(sortState.asc ? ' ▲' : ' ▼'));
        }
        th.onclick = () => {
            if (sortState.key === col) sortState.asc = !sortState.asc;
            else { sortState.key = col; sortState.asc = col === 'name' || col === 'tag'; }
            renderPlayersTable(group);
        };
        headRow.append(th);
    }
    byId('players-thead').replaceChildren(headRow);

    // Body
    const frag = document.createDocumentFragment();
    for (const p of visible) {
        const tr = element('tr', null, picked.has(p.tag) ? 'chosen' : '');
        const pickTd = element('td');
        pickTd.append(checkbox(`勾选 ${p.name || p.tag}`, picked.has(p.tag), checked => {
            if (checked) picked.add(p.tag);
            else picked.delete(p.tag);
            renderPlayersTable(group);
        }));
        tr.append(pickTd);

        const opTd = element('td');
        const ops = element('div', null, 'row-ops');
        const btnDetail = element('button', '详情', 'plain');
        btnDetail.type = 'button';
        btnDetail.onclick = () => openPlayerDetailDialog({...p, in_groups: [group]});
        ops.append(btnDetail);

        if (group === 'my_player') {
            const btnEdit = element('button', '编辑', 'plain');
            btnEdit.type = 'button';
            btnEdit.onclick = () => openPlayerForm('edit', group, p);
            ops.append(btnEdit);
        }

        const btnDel = element('button', '删除', 'plain');
        btnDel.type = 'button';
        btnDel.style.color = 'var(--red)';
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
        opTd.append(ops);
        tr.append(opTd);

        for (const col of cols) {
            tr.append(buildPlayerCell(p, col, icons));
        }
        frag.append(tr);
    }
    byId('players-tbody').replaceChildren(frag);
    byId('players-empty').hidden = visible.length > 0;
    byId('players-count-meta').textContent = `共 ${visible.length} / ${list.length} 个`;
    byId('players-selected-meta').textContent = `已勾选 ${picked.size} 个玩家（用于生成趋势图）`;
    byId('players-clear-pick').disabled = picked.size === 0;
}

function colIconSrc(col, icons) {
    if (!col.includes('.')) return '';
    const [cat, name] = col.split('.', 2);
    return icons?.[cat]?.[name] || '';
}

function buildPlayerCell(p, col, icons) {
    const td = element('td');
    if (col === 'name') {
        td.className = 'align-left';
        td.append(element('strong', p.name || '(未同步)'));
        return td;
    }
    if (col === 'town_hall') {
        const wrap = element('span', null, 'cell-inline');
        const src = icons.town_hall?.[String(p.town_hall)];
        if (src) wrap.append(imgEl(src, 'cell-icon', `TH${p.town_hall}`));
        wrap.append(document.createTextNode(String(p.town_hall || 0)));
        td.append(wrap);
        return td;
    }
    if (col === 'clan_name') {
        td.className = 'align-left';
        if (!p.clan_name) { td.textContent = '—'; return td; }
        const wrap = element('span', null, 'cell-inline');
        if (p.clan_badge_url) wrap.append(imgEl(assetUrl(p.clan_badge_url), 'cell-icon', p.clan_name));
        wrap.append(document.createTextNode(p.clan_name));
        td.append(wrap);
        return td;
    }
    if (col === 'role') {
        td.textContent = roleLabel(p.role) || '—';
        return td;
    }
    const val = metricValue(p, col);
    td.textContent = typeof val === 'number' ? fmtNum(val) : (val || '—');
    return td;
}

// ---------- Add/Edit Player Form ----------
function openPlayerForm(mode, group, player = null) {
    playerFormCtx = {mode, group, oldTag: player?.tag || null};
    byId('pf-title').textContent = mode === 'edit' ? '编辑玩家' : `添加到「${groupTitle(group)}」`;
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
            await api(`/search/players/${playerFormCtx.group}/${encodeURIComponent(playerFormCtx.oldTag)}`, 'PUT', {
                new_tag: tag,
                email,
                bind_date,
                note,
            });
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
    byId('ir-preview').textContent = `预览识别到 ${matches.size} 个带 # 标签（服务端也会自动解析无 # 行）`;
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
        fb.className = 'dialog-feedback';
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

// ---------- Clans Tab & Clan Detail ----------
async function loadClans() {
    try {
        const res = await api('/search/clans');
        clansCache = res.clans || [];
        renderClansTable();
    } catch (err) {
        showBannerError(err.message);
    }
}

function renderClansTable() {
    const query = byId('clans-search').value.trim().toLowerCase();
    const visible = clansCache.filter(c => {
        if (!query) return true;
        return (c.name || '').toLowerCase().includes(query) || (c.tag || '').toLowerCase().includes(query);
    });
    visible.sort((a, b) => {
        const va = a[clanSort.key];
        const vb = b[clanSort.key];
        let cmp = 0;
        if (typeof va === 'number' || typeof vb === 'number') cmp = Number(va || 0) - Number(vb || 0);
        else cmp = String(va || '').localeCompare(String(vb || ''), 'zh-CN', {numeric: true});
        return clanSort.asc ? cmp : -cmp;
    });

    const cols = catalog?.clan_info_fields || [];
    const headRow = element('tr');
    const thPick = element('th');
    const allChecked = visible.length > 0 && visible.every(c => clanPicked.has(c.tag));
    thPick.append(checkbox('全选部落', allChecked, checked => {
        for (const c of visible) {
            if (checked) clanPicked.add(c.tag);
            else clanPicked.delete(c.tag);
        }
        renderClansTable();
    }));
    headRow.append(thPick, element('th', '操作'));

    for (const f of cols) {
        const th = element('th', f.label, 'sortable');
        if (clanSort.key === f.key) th.textContent += clanSort.asc ? ' ▲' : ' ▼';
        th.onclick = () => {
            if (clanSort.key === f.key) clanSort.asc = !clanSort.asc;
            else { clanSort.key = f.key; clanSort.asc = f.type === 'str'; }
            renderClansTable();
        };
        headRow.append(th);
    }
    byId('clans-thead').replaceChildren(headRow);

    const frag = document.createDocumentFragment();
    for (const c of visible) {
        const tr = element('tr', null, clanPicked.has(c.tag) ? 'chosen' : '');
        const pickTd = element('td');
        pickTd.append(checkbox(`勾选 ${c.name || c.tag}`, clanPicked.has(c.tag), checked => {
            if (checked) clanPicked.add(c.tag);
            else clanPicked.delete(c.tag);
            renderClansTable();
        }));
        tr.append(pickTd);

        const opTd = element('td');
        const ops = element('div', null, 'row-ops');
        const btnDetail = element('button', '详情', 'plain');
        btnDetail.type = 'button';
        btnDetail.onclick = () => openClanDetailDialog(c.tag);
        const btnDel = element('button', '删除', 'plain');
        btnDel.type = 'button';
        btnDel.style.color = 'var(--red)';
        btnDel.onclick = async () => {
            if (!confirm(`确定取消关注部落 ${c.name || c.tag} (${c.tag}) 吗？`)) return;
            try {
                await api(`/search/clans/${encodeURIComponent(c.tag)}`, 'DELETE');
                clanPicked.delete(c.tag);
                await loadClans();
                loadState(false);
            } catch (err) {
                showBannerError(err.message);
            }
        };
        ops.append(btnDetail, btnDel);
        opTd.append(ops);
        tr.append(opTd);

        for (const f of cols) {
            const td = element('td');
            const val = c[f.key];
            if (f.key === 'name') {
                td.className = 'align-left';
                const wrap = element('span', null, 'cell-inline');
                if (c.badge_url) wrap.append(imgEl(assetUrl(c.badge_url), 'cell-icon', c.name));
                wrap.append(element('strong', c.name || '(未同步)'));
                td.append(wrap);
            } else if (f.key === 'public_war_log') {
                td.textContent = val ? '是' : '否';
            } else if (f.key === 'clan_type') {
                td.textContent = clanTypeLabel(val);
            } else if (f.key === 'war_frequency') {
                td.textContent = warFreqLabel(val);
            } else {
                td.textContent = f.type === 'int' ? fmtNum(val) : (val || '—');
            }
            tr.append(td);
        }
        frag.append(tr);
    }
    byId('clans-tbody').replaceChildren(frag);
    byId('clans-empty').hidden = visible.length > 0;
    byId('clans-count-meta').textContent = `共 ${visible.length} / ${clansCache.length} 个`;
}

function buildClanStatsGrid(clan) {
    const grid = element('div', null, 'cs-stat-grid');
    const items = [
        {label: '成员数', val: `${clan.member_count}/50`, icon: '/search_icons/clan/info/memberCount.png'},
        {label: '部落联赛', val: clan.war_league || '未排名', icon: ''},
        {label: '部落积分 / 夜杯', val: `${fmtNum(clan.points)} / ${fmtNum(clan.builder_base_points)}`, icon: ''},
        {label: '都城之巅 / 积分', val: `Lv.${clan.capital_peak_level} / ${fmtNum(clan.capital_points)}`, icon: catalog?.icons?.capital_peak?.[String(clan.capital_peak_level)] || ''},
        {label: '对战频率', val: warFreqLabel(clan.war_frequency), icon: '/search_icons/clan/info/warFrequency.png'},
        {label: '加入门槛', val: `TH${clan.required_townhall} · ${fmtNum(clan.required_trophies)}杯`, icon: '/search_icons/clan/info/required.png'},
        {label: '位置 / 类型', val: `${clan.location || '未设置'} · ${clanTypeLabel(clan.clan_type)}`, icon: ''},
        {label: '战绩 (胜/平/负/连胜)', val: `${clan.war_wins} / ${clan.war_ties} / ${clan.war_losses} (连胜 ${clan.war_win_streak})`, icon: '/search_icons/clan/info/war.png'},
    ];
    for (const it of items) {
        const box = element('div', null, 'cs-stat-box');
        if (it.icon) box.append(imgEl(it.icon, '', it.label));
        const inner = element('div');
        inner.append(element('span', it.label), element('strong', it.val));
        box.append(inner);
        grid.append(box);
    }
    return grid;
}

async function openClanDetailDialog(tag) {
    showBannerError('');
    try {
        const detail = await api(`/search/clans/${encodeURIComponent(tag)}`);
        activeClanDetail = detail;
        renderClanDetailBody();
        openDialog('clan-detail-dialog');
    } catch (err) {
        showBannerError(err.message);
    }
}

function renderClanDetailBody() {
    if (!activeClanDetail) return;
    const {clan, members, war_log_count, focus_tags} = activeClanDetail;
    const focusSet = new Set(focus_tags || []);
    byId('cd-title').textContent = `${clan.name || clan.tag} (Lv.${clan.level})`;
    byId('cd-tag').textContent = clan.tag;

    const root = element('div');
    const head = element('div', null, 'cs-detail-head');
    const title = element('div', null, 'cs-detail-title');
    if (clan.badge_url) title.append(imgEl(assetUrl(clan.badge_url), 'th-hero', clan.name));
    const badges = element('div', null, 'cs-war-badges');
    badges.append(
        element('span', `胜 ${clan.war_wins}`, 'cs-pill win'),
        element('span', `连胜 ${clan.war_win_streak}`, 'cs-pill streak'),
    );
    if (clan.public_war_log) {
        badges.append(
            element('span', `平 ${clan.war_ties}`, 'cs-pill tie'),
            element('span', `负 ${clan.war_losses}`, 'cs-pill lose'),
        );
    }
    title.append(badges);

    const actions = element('div', null, 'cs-detail-actions');
    const warBtn = element('button', '查看当前对战', 'primary');
    warBtn.type = 'button';
    warBtn.onclick = () => openWarDialogForClans([clan.tag], `${clan.name} 当前对战`);
    actions.append(warBtn);

    if (clan.public_war_log) {
        const logBtn = element('button', `历史战绩 (${war_log_count})`);
        logBtn.type = 'button';
        logBtn.onclick = () => openWarLogDialog(clan.tag, clan.name);
        actions.append(logBtn);
    }

    const colBtn = element('button', '成员筛选列');
    colBtn.type = 'button';
    colBtn.onclick = () => openColumnPicker('clan_members', '选择部落成员显示列', () => renderClanDetailBody());
    actions.append(colBtn);

    head.append(title, actions);
    root.append(head, buildClanStatsGrid(clan));
    if (clan.description) root.append(element('p', clan.description, 'cs-desc'));

    const districts = clan.payload?.districts || [];
    if (districts.length) {
        const sec = element('section', null, 'cs-section');
        sec.append(element('h4', '都城分城等级'));
        const grid = element('div', null, 'cs-unit-grid');
        for (const d of districts) {
            grid.append(unitPill(d.name, d.name, d.level, 0, ''));
        }
        sec.append(grid);
        root.append(sec);
    }

    const sec = element('section', null, 'cs-section');
    sec.append(element('h4', `部落成员完整数据 (${members.length} 人${members.length ? '' : '，请先点击「更新部落与成员」同步'})`));

    if (members.length) {
        const cols = getColumns('clan_members');
        const icons = catalog?.icons || {};
        const sorted = [...members].sort((a, b) => {
            const va = metricValue(a, clanMemberSort.key);
            const vb = metricValue(b, clanMemberSort.key);
            const cmp = (typeof va === 'number' || typeof vb === 'number')
                ? Number(va || 0) - Number(vb || 0)
                : String(va || '').localeCompare(String(vb || ''), 'zh-CN', {numeric: true});
            return clanMemberSort.asc ? cmp : -cmp;
        });

        const wrap = element('div', null, 'table-wrap');
        wrap.style.maxHeight = '420px';
        const tbl = element('table', null, 'data-table cs-table');
        const thead = element('thead');
        const htr = element('tr');
        htr.append(element('th', '操作'));
        for (const col of cols) {
            const th = element('th', null, 'sortable');
            const label = metricLabel(col);
            const iconSrc = colIconSrc(col, icons);
            if (iconSrc) { th.append(imgEl(iconSrc, 'col-icon', label)); th.title = label; }
            else th.textContent = label;
            if (clanMemberSort.key === col) th.append(document.createTextNode(clanMemberSort.asc ? ' ▲' : ' ▼'));
            th.onclick = () => {
                if (clanMemberSort.key === col) clanMemberSort.asc = !clanMemberSort.asc;
                else { clanMemberSort.key = col; clanMemberSort.asc = col === 'name'; }
                renderClanDetailBody();
            };
            htr.append(th);
        }
        thead.append(htr);

        const tbody = element('tbody');
        for (const m of sorted) {
            const tr = element('tr');
            const opTd = element('td');
            const ops = element('div', null, 'row-ops');
            const bDet = element('button', '详情', 'plain');
            bDet.type = 'button';
            bDet.onclick = () => openPlayerDetailDialog({...m, in_groups: focusSet.has(m.tag) ? ['focus_player'] : []});
            ops.append(bDet);

            if (!focusSet.has(m.tag)) {
                const bFocus = element('button', '关注', 'plain');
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
            for (const col of cols) tr.append(buildPlayerCell(m, col, icons));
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
    byId('war-sub').textContent = '正在实时拉取对战状态…';
    byId('war-body').replaceChildren(element('p', '正在查询官方 API，请稍候…', 'placeholder'));
    openDialog('war-dialog');
    try {
        const res = await api(`/search/wars/group/${group}`, 'POST');
        renderWarResults(res, `已扫描 ${res.clan_count || 0} 个相关部落`);
    } catch (err) {
        byId('war-sub').textContent = '';
        byId('war-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

async function openWarDialogForClans(clanTags, title = '关注部落 · 当前对战') {
    byId('war-title').textContent = title;
    byId('war-sub').textContent = '正在实时拉取对战状态…';
    byId('war-body').replaceChildren(element('p', '正在查询官方 API，请稍候…', 'placeholder'));
    openDialog('war-dialog');
    try {
        const res = await api('/search/wars/clans', 'POST', {clan_tags: clanTags});
        renderWarResults(res, `已查询 ${clanTags.length} 个部落`);
    } catch (err) {
        byId('war-sub').textContent = '';
        byId('war-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

function renderWarResults(res, subText) {
    const wars = res.wars || [];
    byId('war-sub').textContent = `${subText} · 找到 ${wars.length} 场对战`;
    const body = byId('war-body');
    if (!wars.length) {
        body.replaceChildren(element('p', '当前没有正在进行、准备中或刚结束的公开部落战/联赛。', 'placeholder'));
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
            const info = element('div');
            info.append(element('strong', `${side.name} (Lv.${side.level})`));
            const metrics = element('div', null, 'cs-war-metrics');
            const s1 = element('span'); s1.append(imgEl('/search_icons/war/star.png'), document.createTextNode(String(side.stars)));
            const s2 = element('span'); s2.append(imgEl('/search_icons/war/percent.png'), document.createTextNode(`${side.destruction}%`));
            const s3 = element('span'); s3.append(imgEl('/search_icons/war/attack.png'), document.createTextNode(`${war.state === 'preparation' ? 0 : side.attacks}/${totalAtks}`));
            metrics.append(s1, s2, s3);
            info.append(metrics);
            box.append(info);
            return box;
        };

        const center = element('div', null, 'cs-war-center');
        const stateText = war.is_cwl ? `联赛第 ${war.cwl_round || '?'} 轮 · ${war.state_label}` : war.state_label;
        const badgeCls = war.state === 'inWar' ? 'badge online' : war.state === 'preparation' ? 'badge busy' : 'badge';
        center.append(element('span', stateText, badgeCls));
        center.append(element('div', `${war.team_size} VS ${war.team_size}`, 'muted'));
        if (war.state === 'inWar' && war.end_time) {
            center.append(element('div', `距结束 ${formatCountdown(war.end_time)}`, 'muted'));
        } else if (war.state === 'preparation' && war.start_time) {
            center.append(element('div', `距开战 ${formatCountdown(war.start_time)}`, 'muted'));
        }

        banner.append(makeSide(war.clan, false), center, makeSide(war.opponent, true));
        card.append(banner);

        const membersWrap = element('div', null, 'cs-war-members');
        for (const m of (war.matched_members || [])) {
            const row = element('div', null, 'cs-war-member-row');
            row.append(element('span', `#${m.map_position}`, 'cs-war-pos'));
            const thSrc = icons.town_hall?.[String(m.town_hall)];
            if (thSrc) row.append(imgEl(thSrc, 'th-sm', `TH${m.town_hall}`));
            row.append(element('strong', m.name));
            if (!m.attacks.length) {
                row.append(element('span', `未出刀 (0/${war.attacks_per_member})`, 'muted'));
            } else {
                m.attacks.forEach((atk, i) => {
                    const chip = element('span', null, 'cs-war-atk');
                    chip.append(document.createTextNode(`第${i + 1}刀 → #${atk.defender_position}`));
                    const dTh = icons.town_hall?.[String(atk.defender_town_hall)];
                    if (dTh) chip.append(imgEl(dTh, 'th-sm', `TH${atk.defender_town_hall}`));
                    chip.append(document.createTextNode(atk.defender_name));
                    chip.append(imgEl(`/search_icons/war/${Math.min(3, Math.max(0, atk.stars))}star.png`, 'star-img', `${atk.stars}星`));
                    chip.append(element('strong', `${atk.destruction}%`));
                    row.append(chip);
                });
            }
            membersWrap.append(row);
        }
        card.append(membersWrap);
        frag.append(card);
    }
    body.replaceChildren(frag);
}

// ---------- War Logs Dialog ----------
async function openWarLogDialog(clanTag, clanName) {
    activeWarLogClanTag = clanTag;
    byId('wl-title').textContent = `${clanName || clanTag} · 历史战绩`;
    openDialog('warlog-dialog');
    await loadWarLogs();
}

async function loadWarLogs() {
    if (!activeWarLogClanTag) return;
    const regularOnly = byId('wl-regular-only').checked;
    byId('wl-sub').textContent = '加载中…';
    try {
        const res = await api(`/search/clans/${encodeURIComponent(activeWarLogClanTag)}/warlog?regular_only=${regularOnly ? '1' : '0'}`);
        const logs = res.logs || [];
        byId('wl-sub').textContent = `共 ${logs.length} 场`;
        if (!logs.length) {
            byId('wl-body').replaceChildren(element('p', '暂无已保存的历史战绩，请先同步关注部落。', 'placeholder'));
            return;
        }
        const grid = element('div', null, 'cs-warlog-grid');
        for (const log of logs) {
            const card = element('article', null, 'cs-warlog-card');
            const top = element('div', null, 'cs-warlog-top');
            const resText = log.result === 'win' ? '胜利' : log.result === 'lose' ? '失败' : '平局';
            const resCls = log.result === 'win' ? 'win' : log.result === 'lose' ? 'lose' : 'tie';
            top.append(
                element('span', `${log.team_size} VS ${log.team_size} · ${log.attacks_per_member === 1 ? '联赛' : '普通战'}`, 'muted'),
                element('span', resText, `cs-pill ${resCls}`),
                element('span', log.end_date || '', 'muted'),
            );
            const vs = element('div', null, 'cs-warlog-vs');

            const left = element('div', null, 'cs-warlog-clan');
            if (log.clan_badge_url) left.append(imgEl(assetUrl(log.clan_badge_url), '', log.clan_name));
            const lInfo = element('div');
            lInfo.append(element('strong', log.clan_name), element('small', `Lv.${log.clan_level} · ★${log.stars} · ${log.destruction}%`, 'muted'));
            left.append(lInfo);

            const right = element('div', null, 'cs-warlog-clan right');
            if (log.opponent_badge_url) right.append(imgEl(assetUrl(log.opponent_badge_url), '', log.opponent_name));
            const rInfo = element('div');
            rInfo.append(element('strong', log.opponent_name), element('small', `Lv.${log.opponent_level} · ★${log.opponent_stars} · ${log.opponent_destruction}%`, 'muted'));
            right.append(rInfo);

            vs.append(left, element('strong', 'VS', 'muted'), right);
            card.append(top, vs);
            grid.append(card);
        }
        byId('wl-body').replaceChildren(grid);
    } catch (err) {
        byId('wl-body').replaceChildren(element('p', err.message, 'placeholder'));
    }
}

// ---------- Column / Trend Metric Picker Dialog ----------
function openColumnPicker(scope, title, onSave, {chartOnly = false, initial = null} = {}) {
    colPickerContext = {scope, onSave, chartOnly};
    byId('col-title').textContent = title;
    const selected = new Set(initial || getColumns(scope));
    const icons = catalog?.icons || {};

    const groups = [
        {
            title: '基本信息',
            items: (catalog?.player_info_fields || [])
                .filter(f => chartOnly ? f.chartable : (!f.my_only || scope === 'my_player'))
                .map(f => ({key: f.key, label: f.label, locked: !chartOnly && f.key === 'name'})),
        },
        {title: '家乡英雄', items: (catalog?.heroes || []).map(x => ({key: `heroes.${x.key}`, label: x.label, icon: icons.heroes?.[x.key]}))},
        {title: '家乡兵种', items: (catalog?.troops || []).map(x => ({key: `troops.${x.key}`, label: x.label, icon: icons.troops?.[x.key]}))},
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
        head.append(element('h3', g.title));
        const bAll = element('button', '全选', 'plain'); bAll.type = 'button';
        const bNone = element('button', '清空', 'plain'); bNone.type = 'button';
        head.append(bAll, bNone);
        sec.append(head);

        const grid = element('div', null, 'cs-col-items');
        const boxes = [];
        for (const it of g.items) {
            const lbl = element('label', null, 'cs-col-item');
            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.value = it.key;
            cb.checked = it.locked || selected.has(it.key);
            cb.disabled = Boolean(it.locked);
            boxes.push(cb);
            lbl.append(cb);
            if (it.icon) lbl.append(imgEl(it.icon, '', it.label));
            lbl.append(element('span', it.label));
            grid.append(lbl);
        }
        bAll.onclick = () => { for (const cb of boxes) if (!cb.disabled) cb.checked = true; };
        bNone.onclick = () => { for (const cb of boxes) if (!cb.disabled) cb.checked = false; };
        sec.append(grid);
        body.append(sec);
    }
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

// ---------- Trends Tab ----------
async function loadTrendsPlayers() {
    const group = byId('trend-group').value;
    if (!playersCache[group]?.length) {
        try {
            const res = await api(`/search/players/${group}`);
            playersCache[group] = res.players || [];
        } catch (err) {
            showBannerError(err.message);
            return;
        }
    }
    renderTrendPlayerChips();
    renderTrendMetricsSummary();
}

function renderTrendPlayerChips() {
    const group = byId('trend-group').value;
    const list = playersCache[group] || [];
    const wrap = byId('trend-player-chips');
    wrap.replaceChildren();
    const validTags = new Set(list.map(p => p.tag));
    for (const t of [...trendSelectedPlayers]) {
        if (!validTags.has(t)) trendSelectedPlayers.delete(t);
    }
    if (!trendSelectedPlayers.size && list.length) {
        for (const p of list.slice(0, 5)) trendSelectedPlayers.add(p.tag);
    }
    for (const p of list) {
        const checked = trendSelectedPlayers.has(p.tag);
        const chip = element('label', null, `cs-chip${checked ? ' is-checked' : ''}`);
        const cb = checkbox(p.name || p.tag, checked, isChecked => {
            if (isChecked) trendSelectedPlayers.add(p.tag);
            else trendSelectedPlayers.delete(p.tag);
            chip.classList.toggle('is-checked', isChecked);
            byId('trend-player-count').textContent = `已选 ${trendSelectedPlayers.size} / ${list.length}`;
        });
        chip.append(cb, element('span', p.name || p.tag));
        wrap.append(chip);
    }
    byId('trend-player-count').textContent = `已选 ${trendSelectedPlayers.size} / ${list.length}`;
}

function renderTrendMetricsSummary() {
    byId('trend-metric-count').textContent = trendMetrics.length;
    byId('trend-metrics-summary').textContent = trendMetrics.map(metricLabel).join('、') || '未选择';
}

async function runTrends() {
    showBannerError('');
    const group = byId('trend-group').value;
    const tags = [...trendSelectedPlayers];
    if (!tags.length) {
        showBannerError('请至少选择 1 个玩家。');
        return;
    }
    if (!trendMetrics.length) {
        showBannerError('请至少选择 1 个数据指标。');
        return;
    }
    const start_date = byId('trend-start').value || null;
    const end_date = byId('trend-end').value || null;
    byId('trend-run').disabled = true;
    try {
        const res = await api('/search/trends', 'POST', {
            group_type: group,
            tags,
            metrics: trendMetrics,
            start_date,
            end_date,
        });
        lastTrendResult = res;
        const container = byId('trends-charts');
        container.replaceChildren();
        const hasDates = (res.dates || []).length > 0;
        byId('trends-empty').hidden = hasDates;
        byId('trend-export-csv').disabled = !hasDates;
        if (!hasDates) {
            byId('trends-empty').textContent = '所选玩家暂无历史快照数据。请先在玩家列表点击「更新数据」或「全部更新快照」记录每日快照。';
            return;
        }
        for (const chart of res.charts) {
            container.append(renderTrendCard(res.dates, chart, metricLabel(chart.metric)));
        }
    } catch (err) {
        showBannerError(err.message);
    } finally {
        byId('trend-run').disabled = false;
    }
}

// ---------- Config Tab ----------
function renderConfigTab() {
    if (!appState) return;
    const {auth, counts, last_sync_at, auto_daily_sync} = appState;
    const badge = byId('cfg-status-badge');
    const meta = byId('cfg-status-meta');
    if (auth.configured) {
        badge.textContent = auth.mode === 'developer' ? '开发者账号已绑定' : 'API Token 已绑定';
        badge.className = 'badge online';
        const parts = [`凭证：${auth.hint}`, `来源：${auth.source === 'saved' ? '本机保存' : '环境变量'}`];
        if (auth.active_ip) parts.push(`当前出口 IP：${auth.active_ip}`);
        meta.textContent = parts.join(' · ');
    } else {
        badge.textContent = '未配置';
        badge.className = 'badge warn';
        meta.textContent = '请填写 developer.clashofclans.com 账号密码，或粘贴官方 API Token。';
    }
    byId('cfg-clear').hidden = !auth.bound;
    byId('cfg-auto-sync').checked = Boolean(auto_daily_sync);
    byId('cfg-last-sync').textContent = last_sync_at ? `上次全量快照：${last_sync_at}` : '尚未执行过全量快照';
    const groupParts = groupsList.map(g => `${g.name} ${g.count}`);
    byId('cfg-db-stats').textContent =
        `SQLite 数据库统计 · ${groupParts.join(' · ')} · 关注部落 ${counts.clans} · 每日快照 ${counts.snapshots} 条 · 历史战绩 ${counts.war_logs} 场`;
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
        byId('cfg-test-result').textContent = '凭证已保存，可点击「测试查询」验证连通性。';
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
    byId('cfg-test-btn').disabled = true;
    try {
        const tag = byId('cfg-test-tag').value.trim() || '#QRYU2892P';
        const res = await api('/search/test', 'POST', {tag});
        const p = res.sample_player;
        resNode.textContent = `连接成功！查询到：${p.name} (${p.tag}) · ${p.town_hall} 本 · ${p.trophies} 杯${p.clan_name ? ` · 部落 ${p.clan_name}` : ''}`;
        loadState(false);
    } catch (err) {
        resNode.textContent = `测试失败：${err.message}`;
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
    window.addEventListener('hashchange', setTabFromHash);

    for (const btn of document.querySelectorAll('[data-close-dialog]')) {
        btn.addEventListener('click', () => closeDialog(btn.dataset.closeDialog));
    }

    // Lookup controls
    for (const btn of document.querySelectorAll('[data-lookup-kind]')) {
        btn.addEventListener('click', () => {
            lookupKind = btn.dataset.lookupKind;
            for (const b of document.querySelectorAll('[data-lookup-kind]')) {
                b.setAttribute('aria-pressed', String(b.dataset.lookupKind === lookupKind));
            }
            byId('lookup-tag').placeholder = lookupKind === 'player' ? '玩家标签，如 #QRYU2892P' : '部落标签，如 #Q2JV2JRL';
        });
    }
    byId('lookup-form').addEventListener('submit', handleLookup);
    byId('lookup-sample-player').addEventListener('click', () => {
        document.querySelector('[data-lookup-kind="player"]').click();
        byId('lookup-tag').value = '#QRYU2892P';
        byId('lookup-form').requestSubmit();
    });
    byId('verify-token-form').addEventListener('submit', async evt => {
        evt.preventDefault();
        const resNode = byId('verify-result');
        resNode.textContent = '验证中…';
        try {
            const res = await api('/search/verify-token', 'POST', {
                tag: byId('verify-tag').value.trim(),
                token: byId('verify-token').value.trim(),
            });
            resNode.textContent = res.valid ? '验证通过 ✓' : '令牌无效 ✗';
        } catch (err) {
            resNode.textContent = err.message;
        }
    });

    // Global sync
    byId('cs-sync-all').addEventListener('click', () => startSync('all'));

    // Custom group management
    byId('btn-create-group').addEventListener('click', () => openGroupForm('create'));
    byId('btn-rename-group').addEventListener('click', () => openGroupForm('rename', activeTab));
    byId('btn-delete-group').addEventListener('click', handleDeleteGroup);
    byId('group-form').addEventListener('submit', submitGroupForm);

    // Players toolbar
    byId('players-search').addEventListener('input', () => {
        if (isGroupTab(activeTab)) renderPlayersTable(activeTab);
    });
    byId('btn-add-player').addEventListener('click', () => openPlayerForm('add', activeTab));
    byId('btn-import-players').addEventListener('click', () => {
        byId('ir-title').textContent = `批量导入到「${groupTitle(activeTab)}」`;
        byId('ir-feedback').hidden = true;
        openDialog('import-players-dialog');
    });
    byId('btn-update-players').addEventListener('click', () => startSync(activeTab));
    byId('btn-select-columns').addEventListener('click', () => {
        openColumnPicker(activeTab, `选择「${groupTitle(activeTab)}」显示列`, () => renderPlayersTable(activeTab));
    });
    byId('btn-player-wars').addEventListener('click', () => openWarDialogForGroup(activeTab));
    byId('btn-player-trends').addEventListener('click', () => {
        const picked = playerPicked[activeTab] || new Set();
        byId('trend-group').value = activeTab;
        if (picked.size) {
            trendSelectedPlayers = new Set(picked);
        }
        location.hash = '#trends';
    });
    byId('players-clear-pick').addEventListener('click', () => {
        if (isGroupTab(activeTab)) {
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

    // Clans toolbar
    byId('clans-search').addEventListener('input', renderClansTable);
    byId('btn-add-clan').addEventListener('click', () => {
        byId('cf-feedback').hidden = true;
        openDialog('clan-form-dialog');
    });
    byId('clan-form').addEventListener('submit', submitAddClan);
    byId('btn-update-clans').addEventListener('click', () => startSync('clans'));
    byId('btn-clan-wars').addEventListener('click', () => {
        const tags = clanPicked.size ? [...clanPicked] : clansCache.map(c => c.tag);
        if (!tags.length) { showBannerError('请先添加关注部落。'); return; }
        openWarDialogForClans(tags, '关注部落 · 当前对战');
    });
    byId('wl-regular-only').addEventListener('change', loadWarLogs);

    // Column picker modal buttons
    byId('col-save').addEventListener('click', commitColumnPicker);
    byId('col-reset').addEventListener('click', () => {
        if (!colPickerContext) return;
        if (colPickerContext.chartOnly) {
            saveTrendMetrics(['trophies', 'war_stars', 'home_heroes_sum']);
        } else {
            saveColumns(colPickerContext.scope, defaultColumnsFor(colPickerContext.scope));
        }
        closeDialog('columns-dialog');
        colPickerContext.onSave?.();
    });

    // Trends controls
    byId('trend-group').addEventListener('change', () => {
        trendSelectedPlayers.clear();
        loadTrendsPlayers();
    });
    byId('trend-sel-all').addEventListener('click', () => {
        const group = byId('trend-group').value;
        trendSelectedPlayers = new Set((playersCache[group] || []).map(p => p.tag));
        renderTrendPlayerChips();
    });
    byId('trend-sel-none').addEventListener('click', () => {
        trendSelectedPlayers.clear();
        renderTrendPlayerChips();
    });
    byId('trend-pick-metrics').addEventListener('click', () => {
        openColumnPicker('trends', '选择趋势对比指标', () => renderTrendMetricsSummary(), {
            chartOnly: true,
            initial: trendMetrics,
        });
    });
    byId('trend-run').addEventListener('click', runTrends);
    byId('trend-export-csv').addEventListener('click', () => {
        if (lastTrendResult) exportTrendsCsv(lastTrendResult.dates, lastTrendResult.charts, metricLabel);
    });

    // Config controls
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
    byId('cfg-auto-sync').addEventListener('change', async evt => {
        try {
            const st = await api('/search/settings', 'PATCH', {auto_daily_sync: evt.target.checked});
            renderState(st);
        } catch (err) {
            showBannerError(err.message);
        }
    });
}

async function init() {
    initSidebarToggle('autoclash:search:sidebarCollapsed', '数据查询导航');
    bindEvents();
    renderGroupsNav();
    try {
        catalog = await api('/search/catalog');
        await loadState(true);
    } catch (err) {
        showBannerError(err.message);
    }
    setTabFromHash();
}

init();
