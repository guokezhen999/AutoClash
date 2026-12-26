/**
 * Pure SVG interactive multi-series line charts (zero external CDN, strict-CSP safe).
 */

import {element} from './api.js';

const PALETTE = [
    '#0d7a6f', '#1d6fb8', '#d97706', '#c23934', '#7c3aed',
    '#0891b2', '#65a30d', '#db2777', '#4f46e5', '#ea580c',
];

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (v != null) node.setAttribute(k, String(v));
    }
    return node;
}

function formatNum(val) {
    if (val == null) return '—';
    if (Math.abs(val) >= 1e8) return (val / 1e8).toFixed(2) + '亿';
    if (Math.abs(val) >= 1e5) return (val / 1e4).toFixed(1) + '万';
    return Number(val).toLocaleString('zh-CN');
}

function downloadBlob(content, filename, mime) {
    const blob = new Blob([content], {type: mime});
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function renderTrendCard(dates, chart, metricLabel) {
    const card = element('article', null, 'cs-chart-card');
    const head = element('div', null, 'cs-chart-head');
    head.append(element('h3', `${metricLabel} · 历史趋势`));

    const exportBtn = element('button', '导出 SVG', 'plain');
    exportBtn.type = 'button';
    head.append(exportBtn);
    card.append(head);

    // Legend
    const legend = element('div', null, 'cs-chart-legend');
    chart.series.forEach((s, idx) => {
        const color = PALETTE[idx % PALETTE.length];
        const valid = s.values.filter(v => v != null);
        const delta = valid.length >= 2 ? valid[valid.length - 1] - valid[0] : null;
        const deltaText = delta != null ? ` (${delta >= 0 ? '+' : ''}${formatNum(delta)})` : '';
        const item = element('span');
        const dot = element('i');
        dot.style.background = color;
        item.append(dot, document.createTextNode(`${s.name}${deltaText}`));
        legend.append(item);
    });
    card.append(legend);

    const wrap = element('div', null, 'cs-chart-svg-wrap');
    const width = 920;
    const height = 280;
    const pad = {top: 18, right: 24, bottom: 38, left: 68};
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    const allVals = [];
    for (const s of chart.series) {
        for (const v of s.values) {
            if (typeof v === 'number' && Number.isFinite(v)) allVals.push(v);
        }
    }

    if (!dates.length || !allVals.length) {
        wrap.append(element('p', '所选时间范围内暂无快照数据。', 'placeholder'));
        card.append(wrap);
        exportBtn.disabled = true;
        return card;
    }

    let minY = Math.min(...allVals);
    let maxY = Math.max(...allVals);
    if (minY === maxY) {
        const margin = Math.max(1, Math.abs(minY) * 0.1);
        minY = Math.max(0, minY - margin);
        maxY = maxY + margin;
    } else {
        const span = maxY - minY;
        minY = Math.max(0, minY - span * 0.08);
        maxY = maxY + span * 0.08;
    }

    const xOf = idx => dates.length === 1 ? pad.left + plotW / 2 : pad.left + (idx / (dates.length - 1)) * plotW;
    const yOf = val => pad.top + plotH - ((val - minY) / (maxY - minY)) * plotH;

    const svg = svgEl('svg', {
        class: 'cs-chart-svg',
        viewBox: `0 0 ${width} ${height}`,
        xmlns: SVG_NS,
    });

    // Background for clean SVG export
    svg.append(svgEl('rect', {x: 0, y: 0, width, height, fill: '#ffffff'}));

    // Horizontal gridlines & Y ticks
    const yTicks = 5;
    for (let i = 0; i <= yTicks; i++) {
        const val = minY + ((maxY - minY) * i) / yTicks;
        const y = yOf(val);
        svg.append(svgEl('line', {
            x1: pad.left, y1: y, x2: width - pad.right, y2: y,
            stroke: '#e5ecf3', 'stroke-width': 1,
        }));
        const label = svgEl('text', {
            x: pad.left - 8, y: y + 4, 'text-anchor': 'end',
            fill: '#64758a', 'font-size': 11,
        });
        label.textContent = formatNum(Math.round(val));
        svg.append(label);
    }

    // X ticks (at most 8 labels)
    const maxXTicks = Math.min(dates.length, 8);
    const step = Math.max(1, Math.ceil((dates.length - 1) / Math.max(1, maxXTicks - 1)));
    const tickIndices = new Set([0, dates.length - 1]);
    for (let i = 0; i < dates.length; i += step) tickIndices.add(i);
    for (const idx of [...tickIndices].sort((a, b) => a - b)) {
        const x = xOf(idx);
        const label = svgEl('text', {
            x, y: height - 12, 'text-anchor': 'middle',
            fill: '#64758a', 'font-size': 11,
        });
        label.textContent = dates[idx].slice(5);
        svg.append(label);
    }

    // Data lines & points
    chart.series.forEach((s, sIdx) => {
        const color = PALETTE[sIdx % PALETTE.length];
        let pathD = '';
        s.values.forEach((val, idx) => {
            if (val == null) return;
            const x = xOf(idx).toFixed(1);
            const y = yOf(val).toFixed(1);
            pathD += (pathD ? ' L ' : 'M ') + `${x} ${y}`;
        });
        if (pathD) {
            svg.append(svgEl('path', {
                d: pathD, fill: 'none', stroke: color, 'stroke-width': 2.2,
                'stroke-linejoin': 'round', 'stroke-linecap': 'round',
            }));
        }
        s.values.forEach((val, idx) => {
            if (val == null) return;
            svg.append(svgEl('circle', {
                cx: xOf(idx).toFixed(1), cy: yOf(val).toFixed(1), r: dates.length > 35 ? 2.5 : 3.6,
                fill: '#ffffff', stroke: color, 'stroke-width': 2,
            }));
        });
    });

    // Hover crosshair & interactive overlay
    const hoverLine = svgEl('line', {
        x1: 0, y1: pad.top, x2: 0, y2: pad.top + plotH,
        stroke: '#94a3b8', 'stroke-width': 1, 'stroke-dasharray': '4 3',
        visibility: 'hidden',
    });
    svg.append(hoverLine);

    const tooltip = element('div', null, 'cs-chart-tooltip');
    tooltip.hidden = true;

    const overlay = svgEl('rect', {
        x: pad.left, y: pad.top, width: plotW, height: plotH,
        fill: 'transparent', cursor: 'crosshair',
    });
    svg.append(overlay);

    overlay.addEventListener('mousemove', evt => {
        const rect = svg.getBoundingClientRect();
        const relX = ((evt.clientX - rect.left) / rect.width) * width;
        let idx = 0;
        if (dates.length > 1) {
            const ratio = Math.max(0, Math.min(1, (relX - pad.left) / plotW));
            idx = Math.round(ratio * (dates.length - 1));
        }
        const x = xOf(idx);
        hoverLine.setAttribute('x1', x);
        hoverLine.setAttribute('x2', x);
        hoverLine.setAttribute('visibility', 'visible');

        const lines = [dates[idx]];
        chart.series.forEach(s => {
            const v = s.values[idx];
            lines.push(`${s.name}: ${v == null ? '—' : Number(v).toLocaleString('zh-CN')}`);
        });
        tooltip.textContent = lines.join('\n');
        tooltip.style.whiteSpace = 'pre';
        tooltip.hidden = false;

        const wrapRect = wrap.getBoundingClientRect();
        const leftPx = evt.clientX - wrapRect.left + 14;
        const topPx = Math.max(8, evt.clientY - wrapRect.top - 24);
        tooltip.style.left = (leftPx + 180 > wrapRect.width ? Math.max(8, leftPx - 195) : leftPx) + 'px';
        tooltip.style.top = topPx + 'px';
    });

    overlay.addEventListener('mouseleave', () => {
        hoverLine.setAttribute('visibility', 'hidden');
        tooltip.hidden = true;
    });

    exportBtn.onclick = () => {
        const serializer = new XMLSerializer();
        const svgStr = '<?xml version="1.0" encoding="UTF-8"?>\n' + serializer.serializeToString(svg);
        downloadBlob(svgStr, `clash_trend_${chart.metric.replace(/[^a-zA-Z0-9_-]/g, '_')}.svg`, 'image/svg+xml');
    };

    wrap.append(svg, tooltip);
    card.append(wrap);
    return card;
}

export function exportTrendsCsv(dates, charts, metricLabelFn) {
    const headers = ['日期'];
    for (const chart of charts) {
        const label = metricLabelFn(chart.metric);
        for (const s of chart.series) {
            headers.push(`${s.name}(${s.tag})-${label}`);
        }
    }
    const rows = [headers.map(h => `"${String(h).replaceAll('"', '""')}"`).join(',')];
    dates.forEach((d, idx) => {
        const line = [d];
        for (const chart of charts) {
            for (const s of chart.series) {
                line.push(s.values[idx] ?? '');
            }
        }
        rows.push(line.join(','));
    });
    downloadBlob('\uFEFF' + rows.join('\n'), `clash_trends_${dates[0] || 'export'}.csv`, 'text/csv;charset=utf-8');
}
