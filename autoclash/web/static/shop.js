import {api, byId, checkbox, element, formatDateTime} from './api.js';

const labels = {
    queued: ['排队中', ''], running: ['领取中', 'busy'], claimed: ['已领取', 'online'],
    empty: ['无可领取', ''], failed: ['失败', 'error'], partial: ['待复核', 'warn'],
    interrupted: ['已中断', 'warn'],
};
let state = {accounts: [], busy: true};
let page = 1;
let timer, revision = 0, historyRevision = 0;
let submitting = false;
const selected = new Set();
const locked = () => submitting || state.busy;
const filtered = () => {
    const query = byId('search').value.toLowerCase().trim();
    return state.accounts.filter(a => (a.name + ' ' + a.email).toLowerCase().includes(query));
};

function showError(message) {
    byId('error').textContent = message;
    byId('error').hidden = !message;
}

function accountCell(a) {
    const td = element('td');
    td.append(element('strong', a.name), element('span', a.email, 'sub'));
    return td;
}

function statusCell(a) {
    const td = element('td');
    const [text, tone] = labels[a.status] || ['未执行', ''];
    td.append(element('span', text, 'badge ' + tone));
    if (a.message) td.append(element('p', a.message, 'reason'));
    return td;
}

function rewardCell(a) {
    const td = element('td', a.items.length ? null : '—');
    for (const item of a.items) td.append(element('span', item, 'reward'));
    return td;
}

function timeCell(a) {
    return element('td', formatDateTime(a.updated_at) || '—', 'time');
}

function controls() {
    const rows = filtered();
    const count = rows.filter(a => selected.has(a.id)).length;
    byId('all').checked = rows.length > 0 && rows.length === count;
    byId('all').indeterminate = count > 0 && count < rows.length;
    byId('all').disabled = locked() || !rows.length;
    byId('selected').textContent = '已选 ' + selected.size + ' 个账号' +
        (selected.size > count ? '（含筛选外 ' + (selected.size - count) + ' 个）' : '');
    byId('claim-label').textContent = selected.size ? '领取所选奖励 (' + selected.size + ')' : '领取所选奖励';
    byId('clear').disabled = byId('claim').disabled = locked() || !selected.size;
    byId('scan').disabled = locked();
}

function renderAccounts() {
    const accounts = state.accounts;
    const visible = filtered();
    byId('count').textContent = accounts.length;
    byId('scan-time').textContent = accounts.length ? '上次检测 ' + formatDateTime(accounts[0].scanned_at) : '';
    byId('account-empty').hidden = visible.length > 0;
    byId('empty-title').textContent = accounts.length ? '没有匹配的账号' : '还没有商城账号';
    byId('empty-tip').textContent = accounts.length ? '试试其他昵称或邮箱。' : '点击「检测商城账号」，读取 Chrome 已保存的 Supercell ID。';
    byId('accounts').replaceChildren(...visible.map(a => {
        const row = element('tr');
        const pick = element('td', null, 'pick');
        const check = checkbox('选择 ' + a.name + ' ' + a.email, selected.has(a.id), checked => {
            if (checked) selected.add(a.id);
            else selected.delete(a.id);
            row.classList.toggle('chosen', checked);
            controls();
        });
        check.disabled = locked();
        row.classList.toggle('chosen', check.checked);
        pick.append(check);
        row.append(pick, accountCell(a), statusCell(a), rewardCell(a), timeCell(a));
        return row;
    }));
    controls();
}

function renderState(next) {
    const changed = JSON.stringify(state.accounts) !== JSON.stringify(next.accounts);
    state = next;
    const {accounts, job, busy} = state;
    if (changed) {
        const filter = byId('filter');
        const old = filter.value;
        filter.replaceChildren(new Option('全部账号', ''), ...accounts.map(a =>
            new Option(a.name + ' · ' + a.email, a.id)));
        for (const id of selected) if (!accounts.some(a => a.id === id)) selected.delete(id);
        if (accounts.some(a => String(a.id) === old)) filter.value = old;
    }
    byId('auth').hidden = !state.manual;
    const bar = byId('progress');
    bar.hidden = !job;
    if (job) {
        const current = accounts.find(a => a.id === job.current);
        const prefix = busy && current ? (job.done + 1) + '/' + job.total + ' · ' + current.name + ' · ' : '';
        bar.querySelector('span').textContent = prefix + job.message;
        bar.classList.toggle('running', busy);
        bar.classList.toggle('warning', job.error || (!busy && job.failed > 0));
    }
    renderAccounts();
}

async function history() {
    const id = ++historyRevision;
    const account = byId('filter').value;
    const result = await api('/shop/history?page=' + page + (account ? '&account_id=' + account : ''));
    if (id !== historyRevision) return;
    byId('total').textContent = result.total;
    byId('history-empty').hidden = result.rows.length > 0;
    byId('history').replaceChildren(...result.rows.map(a => {
        const row = element('tr');
        row.append(timeCell(a), accountCell(a), statusCell(a), rewardCell(a));
        return row;
    }));
    const pages = Math.ceil(result.total / result.page_size);
    byId('pages').hidden = pages <= 1;
    byId('page').textContent = page + ' / ' + pages;
    byId('prev').disabled = page <= 1;
    byId('next').disabled = page >= pages;
}

function schedule() {
    clearTimeout(timer);
    timer = setTimeout(refresh, state.busy ? 1200 : 12000);
}

async function refresh() {
    const id = ++revision;
    try {
        const next = await api('/shop/state');
        if (id !== revision) return;
        if (JSON.stringify(next) !== JSON.stringify(state)) renderState(next);
        await history();
        if (id === revision) showError('');
    } catch (e) {
        if (id === revision) showError(e.message);
    } finally {
        if (id === revision) schedule();
    }
}

async function start(kind) {
    if (locked()) return;
    const ids = state.accounts.filter(a => selected.has(a.id)).map(a => a.id);
    if (kind === 'claim' && !ids.length) return;
    ++revision;
    clearTimeout(timer);
    submitting = true;
    renderAccounts();
    showError('');
    try {
        const next = await api('/shop/' + kind, 'POST', kind === 'claim' ? {account_ids: ids} : null);
        selected.clear();
        byId('filter').value = byId('search').value = '';
        page = 1;
        renderState(next);
        await history();
    } catch (e) {
        showError(e.message);
    } finally {
        submitting = false;
        renderAccounts();
        schedule();
    }
}

byId('search').oninput = renderAccounts;
byId('all').onchange = () => {
    for (const a of filtered()) {
        if (byId('all').checked) selected.add(a.id);
        else selected.delete(a.id);
    }
    renderAccounts();
};
byId('clear').onclick = () => { selected.clear(); renderAccounts(); };
byId('scan').onclick = () => start('scan');
byId('claim').onclick = () => start('claim');
function go(n) {
    page = n;
    history().catch(e => showError(e.message));
}
byId('filter').onchange = () => go(1);
byId('prev').onclick = () => go(page - 1);
byId('next').onclick = () => go(page + 1);
refresh();
