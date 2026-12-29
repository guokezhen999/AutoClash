/**
 * Pure SVG interactive multi-series line charts (zero external CDN, strict-CSP safe).
 */

import {element} from './api.js';

const PALETTE = [
    '#0d7a6f', '#1d6fb8', '#d97706', '#c23934', '#7c3aed',
    '#0891b2', '#4d7c0f', '#db2777', '#4f46e5', '#ea580c',
];

const SVG_NS = 'http://www.w3.org/2000/svg';
let chartUid = 0;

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
    const uid = ++chartUid;
    const card = element('article', null, 'cs-chart-card');

    const head = element('div', null, 'cs-chart-head');
    head.append(element('h3', metricLabel));

    const exportBtn = element('button', '导出 SVG', 'mini-btn');
    exportBtn.type = 'button';
    head.append(exportBtn);
    card.append(head);

    const hiddenSeries = new Set();
    const legend = element('div', null, 'cs-chart-legend');
    const wrap = element('div', null, 'cs-chart-svg-wrap');
    card.append(legend, wrap);

    const hasAnyValue = dates.length > 0 && chart.series.some(
        s => s.values.some(v => typeof v === 'number' && Number.isFinite(v)),
    );

    if (!hasAnyValue) {
        wrap.append(element('p', '所选时间范围内暂无快照数据。', 'placeholder'));
        exportBtn.disabled = true;
        return card;
    }

    let currentSvg = null;
    let width = 0;

    const rebuildChart = () => {
        wrap.replaceChildren();
        const visibleEntries = chart.series
            .map((s, idx) => ({s, idx, color: PALETTE[idx % PALETTE.length]}))
            .filter(entry => !hiddenSeries.has(entry.idx));

        const height = 295;
        const pad = {top: 20, right: 24, bottom: 38, left: 72};
        const plotW = width - pad.left - pad.right;
        const plotH = height - pad.top - pad.bottom;

        const allVals = [];
        for (const {s} of visibleEntries) {
            for (const v of s.values) {
                if (typeof v === 'number' && Number.isFinite(v)) allVals.push(v);
            }
        }

        if (!visibleEntries.length || !allVals.length) {
            wrap.append(element('p', '点击上方图例重新显示玩家曲线。', 'placeholder'));
            currentSvg = null;
            exportBtn.disabled = true;
            return;
        }
        exportBtn.disabled = false;

        let minY = Math.min(...allVals);
        let maxY = Math.max(...allVals);
        if (minY === maxY) {
            const margin = Math.max(1, Math.abs(minY) * 0.1);
            minY = Math.max(0, minY - margin);
            maxY = maxY + margin;
        } else {
            const span = maxY - minY;
            minY = Math.max(0, minY - span * 0.08);
            maxY = maxY + span * 0.1;
        }

        const xOf = idx => dates.length === 1
            ? pad.left + plotW / 2
            : pad.left + (idx / (dates.length - 1)) * plotW;
        const yOf = val => pad.top + plotH - ((val - minY) / (maxY - minY)) * plotH;

        const svg = svgEl('svg', {
            class: 'cs-chart-svg',
            viewBox: `0 0 ${width} ${height}`,
            xmlns: SVG_NS,
        });
        currentSvg = svg;

        const defs = svgEl('defs');
        visibleEntries.forEach(({idx, color}) => {
            const grad = svgEl('linearGradient', {
                id: `cs-grad-${uid}-${idx}`,
                x1: '0', y1: '0', x2: '0', y2: '1',
            });
            grad.append(
                svgEl('stop', {offset: '0%', 'stop-color': color, 'stop-opacity': visibleEntries.length === 1 ? '0.18' : '0.09'}),
                svgEl('stop', {offset: '100%', 'stop-color': color, 'stop-opacity': '0.0'}),
            );
            defs.append(grad);
        });
        svg.append(defs);

        // Clean background for SVG export
        svg.append(svgEl('rect', {x: 0, y: 0, width, height, fill: '#ffffff'}));

        // Horizontal dashed gridlines & Y ticks
        const yTicks = 5;
        for (let i = 0; i <= yTicks; i++) {
            const val = minY + ((maxY - minY) * i) / yTicks;
            const y = yOf(val);
            svg.append(svgEl('line', {
                x1: pad.left, y1: y, x2: width - pad.right, y2: y,
                stroke: i === 0 ? '#cbd6e2' : '#e6edf4',
                'stroke-width': 1,
                'stroke-dasharray': i === 0 ? null : '3 3',
            }));
            const label = svgEl('text', {
                x: pad.left - 10, y: y + 4, 'text-anchor': 'end',
                fill: '#64758a', 'font-size': 11.5,
                'font-family': '-apple-system, BlinkMacSystemFont, sans-serif',
            });
            label.textContent = formatNum(Math.round(val));
            svg.append(label);
        }

        // Keep both endpoints and leave room between dates on narrow screens.
        const tickCount = Math.min(dates.length, 8, Math.floor(plotW / 56) + 1);
        for (let i = 0; i < tickCount; i++) {
            const idx = Math.round(i * (dates.length - 1) / Math.max(1, tickCount - 1));
            const x = xOf(idx);
            const label = svgEl('text', {
                x, y: height - 11, 'text-anchor': 'middle',
                fill: '#64758a', 'font-size': 11.5,
                'font-family': '-apple-system, BlinkMacSystemFont, sans-serif',
            });
            label.textContent = dates[idx].slice(5);
            svg.append(label);
        }

        // Optional area fills when <= 2 series visible
        if (visibleEntries.length <= 2 && dates.length > 1) {
            const baseY = (pad.top + plotH).toFixed(1);
            visibleEntries.forEach(({s, idx}) => {
                const pts = [];
                s.values.forEach((val, dIdx) => {
                    if (val != null) pts.push({x: xOf(dIdx), y: yOf(val)});
                });
                if (pts.length >= 2) {
                    const lineD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
                    const areaD = `${lineD} L ${pts[pts.length - 1].x.toFixed(1)} ${baseY} L ${pts[0].x.toFixed(1)} ${baseY} Z`;
                    svg.append(svgEl('path', {
                        d: areaD,
                        fill: `url(#cs-grad-${uid}-${idx})`,
                    }));
                }
            });
        }

        // Series lines & point dots
        visibleEntries.forEach(({s, color}) => {
            let pathD = '';
            s.values.forEach((val, idx) => {
                if (val == null) return;
                const x = xOf(idx).toFixed(1);
                const y = yOf(val).toFixed(1);
                pathD += (pathD ? ' L ' : 'M ') + `${x} ${y}`;
            });
            if (pathD) {
                svg.append(svgEl('path', {
                    d: pathD, fill: 'none', stroke: color, 'stroke-width': 2.4,
                    'stroke-linejoin': 'round', 'stroke-linecap': 'round',
                }));
            }
            if (dates.length <= 45) {
                s.values.forEach((val, idx) => {
                    if (val == null) return;
                    svg.append(svgEl('circle', {
                        cx: xOf(idx).toFixed(1), cy: yOf(val).toFixed(1),
                        r: dates.length > 28 ? 2.4 : 3.4,
                        fill: '#ffffff', stroke: color, 'stroke-width': 2,
                    }));
                });
            }
        });

        // Hover crosshair & dynamic active point markers
        const hoverLine = svgEl('line', {
            x1: 0, y1: pad.top, x2: 0, y2: pad.top + plotH,
            stroke: '#94a3b8', 'stroke-width': 1.2, 'stroke-dasharray': '4 3',
            visibility: 'hidden',
        });
        svg.append(hoverLine);

        const activeDots = visibleEntries.map(({color}) => {
            const dot = svgEl('circle', {
                cx: 0, cy: 0, r: 5.2,
                fill: color, stroke: '#ffffff', 'stroke-width': 2.2,
                visibility: 'hidden',
            });
            svg.append(dot);
            return dot;
        });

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

            const rowsData = [];
            visibleEntries.forEach(({s, color}, i) => {
                const v = s.values[idx];
                const dot = activeDots[i];
                if (v != null) {
                    dot.setAttribute('cx', x.toFixed(1));
                    dot.setAttribute('cy', yOf(v).toFixed(1));
                    dot.setAttribute('visibility', 'visible');
                } else {
                    dot.setAttribute('visibility', 'hidden');
                }
                rowsData.push({name: s.name, color, v});
            });
            rowsData.sort((a, b) => (b.v ?? -Infinity) - (a.v ?? -Infinity));

            tooltip.replaceChildren();
            tooltip.append(element('div', dates[idx], 'cs-tt-date'));
            for (const item of rowsData) {
                const row = element('div', null, 'cs-tt-row');
                const left = element('span', null, 'cs-tt-name');
                const sw = element('i');
                sw.style.background = item.color;
                left.append(sw, document.createTextNode(item.name));
                const right = element('span', item.v == null ? '—' : Number(item.v).toLocaleString('zh-CN'), 'cs-tt-val');
                row.append(left, right);
                tooltip.append(row);
            }
            tooltip.hidden = false;

            const wrapRect = wrap.getBoundingClientRect();
            const leftPx = evt.clientX - wrapRect.left + 16;
            const ttWidth = tooltip.offsetWidth || 190;
            const topPx = Math.max(8, Math.min(wrapRect.height - (tooltip.offsetHeight || 100) - 8, evt.clientY - wrapRect.top - 24));
            tooltip.style.left = (leftPx + ttWidth > wrapRect.width - 6 ? Math.max(8, leftPx - ttWidth - 32) : leftPx) + 'px';
            tooltip.style.top = topPx + 'px';
        });

        overlay.addEventListener('mouseleave', () => {
            hoverLine.setAttribute('visibility', 'hidden');
            for (const dot of activeDots) dot.setAttribute('visibility', 'hidden');
            tooltip.hidden = true;
        });

        wrap.append(svg, tooltip);
    };

    // Clickable Legend Pills
    chart.series.forEach((s, idx) => {
        const color = PALETTE[idx % PALETTE.length];
        const valid = s.values.filter(v => v != null);
        const latest = valid.length ? valid[valid.length - 1] : null;
        const delta = valid.length >= 2 ? valid[valid.length - 1] - valid[0] : null;

        const btn = element('button', null, 'cs-legend-pill');
        btn.type = 'button';
        btn.title = '点击隐藏或显示该曲线';
        const dot = element('i');
        dot.style.background = color;
        btn.append(dot, element('span', s.name));
        if (latest != null) {
            btn.append(element('strong', formatNum(latest)));
        }
        if (delta != null) {
            const cls = delta > 0 ? 'cs-legend-delta pos' : delta < 0 ? 'cs-legend-delta neg' : 'cs-legend-delta';
            btn.append(element('span', `${delta >= 0 ? '+' : ''}${formatNum(delta)}`, cls));
        }
        btn.onclick = () => {
            if (hiddenSeries.has(idx)) hiddenSeries.delete(idx);
            else hiddenSeries.add(idx);
            btn.classList.toggle('is-muted', hiddenSeries.has(idx));
            rebuildChart();
        };
        legend.append(btn);
    });

    exportBtn.onclick = () => {
        if (!currentSvg) return;
        const serializer = new XMLSerializer();
        const svgStr = '<?xml version="1.0" encoding="UTF-8"?>\n' + serializer.serializeToString(currentSvg);
        downloadBlob(svgStr, `clash_trend_${chart.metric.replace(/[^a-zA-Z0-9_-]/g, '_')}.svg`, 'image/svg+xml');
    };

    // Cards are built before the dialog lays them out.
    new ResizeObserver(([entry]) => {
        if (!entry.contentRect.width) return;
        const nextWidth = Math.max(260, Math.min(940, Math.round(entry.contentRect.width)));
        if (nextWidth === width) return;
        width = nextWidth;
        rebuildChart();
    }).observe(wrap);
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
