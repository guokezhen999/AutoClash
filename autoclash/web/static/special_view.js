import {byId, checkbox, element} from './api.js';
import {accountName, accountSubtitle} from './account_names.js';

export function renderSpecialView(accounts, selected, locked, start) {
    const all = byId('special-all');
    const launch = byId('special-start');
    const rows = byId('special-accounts');
    const items = accounts.map(account => {
        const item = element('label');
        const check = checkbox(accountName(account), selected.has(account.id), checked => {
            if (checked) selected.add(account.id);
            else selected.delete(account.id);
            sync();
        });
        check.disabled = locked;
        const text = element('span');
        text.append(element('span', accountName(account), 'account-name'),
            element('span', accountSubtitle(account), 'account-sub'));
        item.append(check, text);
        return item;
    });
    rows.replaceChildren(...items);
    rows.hidden = !accounts.length;
    byId('special-empty').hidden = Boolean(accounts.length);

    function sync() {
        const count = accounts.filter(account => selected.has(account.id)).length;
        all.checked = count > 0 && count === accounts.length;
        all.indeterminate = count > 0 && count < accounts.length;
        all.disabled = locked || !accounts.length;
        byId('special-count').textContent = `已选 ${count} / ${accounts.length} 个账号`;
        launch.disabled = locked || !count;
    }

    all.onchange = () => {
        selected.clear();
        accounts.forEach((account, index) => {
            if (all.checked) selected.add(account.id);
            items[index].querySelector('input').checked = all.checked;
        });
        sync();
    };
    launch.onclick = () => start(accounts.filter(account => selected.has(account.id)).map(account => account.id));
    sync();
}
