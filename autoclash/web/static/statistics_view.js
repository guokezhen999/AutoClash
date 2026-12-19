import {api, byId, element, formatDateTime} from './api.js';

const columns = [
    ['name', '账号'], ['weekly_capital', '本周都城'], ['raid_medals', '突袭奖章'], ['executions', '累计执行'],
    ['home_attacks', '家乡进攻'], ['capital_attacks', '都城进攻'], ['total', '累计进攻'],
    ['last_execution', '最近执行'],
];
const filters = document.querySelectorAll('.stats-filters button');
const compareNames = new Intl.Collator('zh-CN', {numeric: true});
let accounts = [];
let filter = 'all';
let sortKey = 'weekly_capital';
let ascending = true;
let timer = null;
let loading = false;

function progress(count) {
    const cell = element('td');
    const track = element('div', null, `stats-track${count >= 6 ? ' full' : ''}`);
    for (let index = 0; index < 6; index++) {
        track.append(element('i', null, index < count ? 'filled' : ''));
    }
    track.append(element('b', `${count} / 6`));
    cell.append(track);
    return cell;
}

function renderRows() {
    const query = byId('stats-search').value.trim().toLowerCase();
    const rows = accounts.filter(item => (filter === 'all' || item.group === filter)
        && item.name.toLowerCase().includes(query));
    rows.sort((left, right) => {
        if (sortKey === 'raid_medals' && (left.raid_medals == null || right.raid_medals == null)) {
            return Number(left.raid_medals == null) - Number(right.raid_medals == null)
                || compareNames.compare(left.name, right.name);
        }
        const order = sortKey === 'name' ? compareNames.compare(left.name, right.name)
            : sortKey === 'last_execution' ? (left.last_execution || '').localeCompare(right.last_execution || '')
                : left[sortKey] - right[sortKey];
        return (ascending ? order : -order) || compareNames.compare(left.name, right.name);
    });
    const body = document.createDocumentFragment();
    for (const item of rows) {
        const row = element('tr');
        for (const [key] of columns) {
            if (key === 'weekly_capital') row.append(progress(item[key]));
            else if (key === 'raid_medals') {
                const cell = element('td', item.raid_medals?.toLocaleString('zh-CN') ?? '—');
                cell.title = item.medals_updated_at ? `商店余额读取于 ${formatDateTime(item.medals_updated_at)}` : '暂无商店余额记录';
                row.append(cell);
            }
            else if (key === 'last_execution') row.append(element('td', formatDateTime(item[key]) || '从未执行', 'muted'));
            else row.append(element('td', item[key]));
        }
        body.append(row);
    }
    byId('stats-rows').replaceChildren(body);
    byId('stats-empty').hidden = rows.length > 0;
    byId('stats-empty').textContent = accounts.length ? '没有符合条件的账号' : '尚无账号，添加账号或执行任务后会在这里显示。';
    byId('stats-count').textContent = `显示 ${rows.length} / ${accounts.length} 个账号 · 本周进度按已记录的突袭次数计算，任务失败不扣除已进攻次数。`;
}

function renderSummary(data) {
    accounts = data.accounts.map(item => ({
        ...item,
        total: item.home_attacks + item.capital_attacks,
        group: item.weekly_capital >= 6 ? 'full' : item.weekly_capital ? 'some' : 'none',
    }));
    const sum = key => accounts.reduce((total, item) => total + (item[key] ?? 0), 0);
    const known = accounts.filter(item => item.raid_medals != null).length;
    const full = accounts.filter(item => item.group === 'full').length;
    byId('stats-executions').textContent = sum('executions').toLocaleString();
    byId('stats-total').textContent = sum('total').toLocaleString();
    byId('stats-split').textContent = `家乡 ${sum('home_attacks')} · 都城 ${sum('capital_attacks')}`;
    byId('stats-medals').textContent = known ? sum('raid_medals').toLocaleString('zh-CN') : '—';
    byId('stats-medals-known').textContent = `最近商店读数 · ${known} / ${accounts.length} 个账号`;
    byId('stats-weekly').textContent = sum('weekly_capital').toLocaleString();
    byId('stats-week').textContent = `下次重置 ${data.week_end.replace('T', ' ')}`;
    byId('stats-full').textContent = `${full} / ${accounts.length}`;
    byId('stats-remaining').textContent = `还有 ${accounts.length - full} 个账号未满 6 次`;
    byId('stats-reset-time').textContent = data.reset_at ? `最近手动重置：${formatDateTime(data.reset_at)}` : '';
    renderRows();
}

async function load(reset = false) {
    if (loading) return;
    loading = true;
    byId('stats-refresh').disabled = true;
    byId('stats-reset').disabled = true;
    const errorBar = byId('stats-error');
    try {
        const data = reset ? await api('/statistics/reset-capital', 'POST') : await api('/statistics');
        renderSummary(data);
        byId('stats-updated').textContent = `${new Date().toLocaleTimeString('zh-CN')} 更新`;
        errorBar.hidden = true;
    } catch (error) {
        errorBar.textContent = `${reset ? '重置' : '读取统计'}失败：${error.message}`;
        errorBar.hidden = false;
        if (!accounts.length) byId('stats-empty').hidden = true;
    } finally {
        loading = false;
        byId('stats-refresh').disabled = false;
        byId('stats-reset').disabled = !accounts.some(item => item.weekly_capital > 0);
    }
}

function syncSort() {
    for (const heading of byId('stats-columns').children) {
        const active = heading.dataset.key === sortKey;
        heading.setAttribute('aria-sort', active ? (ascending ? 'ascending' : 'descending') : 'none');
    }
}

for (const [key, title] of columns) {
    const heading = element('th');
    heading.dataset.key = key;
    const button = element('button', title);
    button.type = 'button';
    button.onclick = () => {
        ascending = sortKey === key ? !ascending : key === 'name';
        sortKey = key;
        syncSort();
        renderRows();
    };
    heading.append(button);
    byId('stats-columns').append(heading);
}
syncSort();

for (const button of filters) {
    button.onclick = () => {
        filter = button.dataset.filter;
        for (const option of filters) option.setAttribute('aria-pressed', String(option === button));
        renderRows();
    };
}
byId('stats-search').oninput = renderRows;
byId('stats-refresh').onclick = () => load();
byId('stats-reset').onclick = () => load(true);

export function showStatistics(active) {
    if (active === (timer !== null)) return;
    byId('device-layout').hidden = active;
    byId('view-statistics').hidden = !active;
    if (active) {
        load();
        timer = setInterval(() => {
            if (!document.hidden) load();
        }, 5000);
    } else {
        clearInterval(timer);
        timer = null;
    }
}
