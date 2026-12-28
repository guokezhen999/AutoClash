import {byId} from './api.js';

export function initSidebarToggle(key, label) {
    const button = byId('sidebar-toggle');
    const layout = button.closest('.layout');
    const setCollapsed = collapsed => {
        layout.classList.toggle('sidebar-collapsed', collapsed);
        button.setAttribute('aria-expanded', String(!collapsed));
        button.title = (collapsed ? '展开' : '收起') + label;
        button.setAttribute('aria-label', button.title);
    };
    try {
        setCollapsed(localStorage.getItem(key) === 'true');
    } catch {}
    button.onclick = () => {
        const collapsed = !layout.classList.contains('sidebar-collapsed');
        setCollapsed(collapsed);
        try {
            localStorage.setItem(key, String(collapsed));
        } catch {}
    };
}
