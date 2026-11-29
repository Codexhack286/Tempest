/* Reusable SVG chart components styled strictly with Tempest tokens/classes. */
window.TempestCharts = (() => {
  const { esc, fmtNum } = window.TempestCore;

  function ensureTip(host) {
    let tip = host.querySelector('.chart-tip');
    if (!tip) {
      tip = document.createElement('div');
      tip.className = 'chart-tip';
      host.append(tip);
    }
    return tip;
  }

  function niceBounds(values, padRatio = 0.08, forceZero = false) {
    const clean = values.filter(v => v !== null && v !== undefined && Number.isFinite(v));
    if (!clean.length) return [0, 1];
    let min = Math.min(...clean);
    let max = Math.max(...clean);
    if (forceZero) {
      min = Math.min(0, min);
      max = Math.max(0, max);
    }
    if (min === max) {
      const delta = Math.abs(min) * 0.1 || 1;
      return [min - delta, max + delta];
    }
    const span = max - min;
    const lo = forceZero && min === 0 ? 0 : min - span * padRatio;
    const hi = max + span * padRatio;
    return [lo, hi];
  }

  function tickValues(min, max, count = 5) {
    const step = (max - min) / (count - 1);
    return Array.from({ length: count }, (_, i) => min + i * step);
  }

  /**
   * Multi-series SVG line chart with hover tooltip, optional faded unpaired markers, and click selection.
   */
  function renderLineChart(host, {
    dates,
    series, // [{ key, label, color, values: (number|null)[], isActual?: bool, dashed?: bool }]
    paired = null, // boolean[] | null
    unit = '',
    ariaLabel = 'Line chart',
    highlightDate = null,
    onSelectDate = null,
  }) {
    if (!dates.length || !series.length) {
      host.innerHTML = '<div class="empty"><b>No series data available</b>Adjust the filters above.</div>';
      return;
    }

    const W = 820;
    const H = 290;
    const m = { l: 58, r: 16, t: 14, b: 28 };
    const allVals = series.flatMap(s => s.values);
    const [minY, maxY] = niceBounds(allVals, 0.08, false);
    const n = dates.length;
    const x = i => m.l + (n === 1 ? 0.5 : i / (n - 1)) * (W - m.l - m.r);
    const y = v => m.t + (1 - (v - minY) / (maxY - minY)) * (H - m.t - m.b);

    const ticks = tickValues(minY, maxY, 5);
    let grid = '';
    let axis = '';
    for (const tv of ticks) {
      const py = y(tv).toFixed(1);
      grid += `<line x1="${m.l}" x2="${W - m.r}" y1="${py}" y2="${py}"/>`;
      axis += `<text x="${m.l - 8}" y="${Number(py) + 4}" text-anchor="end">${esc(fmtNum(tv, 1))}</text>`;
    }

    const xTickCount = Math.min(6, n);
    for (let k = 0; k < xTickCount; k++) {
      const idx = xTickCount === 1 ? 0 : Math.round((k / (xTickCount - 1)) * (n - 1));
      const px = x(idx).toFixed(1);
      const anchor = k === 0 ? 'start' : (k === xTickCount - 1 ? 'end' : 'middle');
      axis += `<text x="${px}" y="${H - 5}" text-anchor="${anchor}">${esc(dates[idx])}</text>`;
    }

    // Highlight unpaired bands lightly if paired array supplied
    let unpairedBands = '';
    if (paired && paired.length === n) {
      const stepW = Math.max(1.5, (W - m.l - m.r) / Math.max(1, n));
      for (let i = 0; i < n; i++) {
        if (!paired[i]) {
          unpairedBands += `<rect x="${(x(i) - stepW / 2).toFixed(1)}" y="${m.t}" width="${stepW.toFixed(1)}" height="${H - m.t - m.b}" fill="var(--line)" opacity="0.22"/>`;
        }
      }
    }

    // Build contiguous path segments skipping nulls
    const paths = series.map(s => {
      let d = '';
      let penUp = true;
      for (let i = 0; i < n; i++) {
        const v = s.values[i];
        if (v === null || v === undefined || !Number.isFinite(v)) {
          penUp = true;
          continue;
        }
        d += `${penUp ? 'M' : 'L'}${x(i).toFixed(1)} ${y(v).toFixed(1)} `;
        penUp = false;
      }
      const dash = s.dashed ? ' stroke-dasharray="4 4"' : '';
      return `<path class="series ${s.isActual ? 'actual' : ''}" stroke="${s.color}"${dash} d="${d.trim()}"/>`;
    }).join('');

    let marker = '';
    if (highlightDate) {
      const hi = dates.indexOf(highlightDate);
      if (hi >= 0) {
        const hx = x(hi).toFixed(1);
        marker = `<line x1="${hx}" x2="${hx}" y1="${m.t}" y2="${H - m.b}" stroke="var(--rose)" stroke-width="1.2" stroke-dasharray="3 3"/>`;
      }
    }

    const focusLine = `<line class="hover-line" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" stroke="var(--line-strong)" stroke-width="1" opacity="0"/>`;
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(ariaLabel)}">${unpairedBands}<g class="grid">${grid}</g><g class="axis">${axis}</g>${paths}${marker}${focusLine}</svg>`;
    const tip = ensureTip(host);
    const svg = host.querySelector('svg');
    const hoverEl = svg.querySelector('.hover-line');

    const indexFromEvent = e => {
      const r = svg.getBoundingClientRect();
      const svgX = ((e.clientX - r.left) / r.width) * W;
      const frac = (svgX - m.l) / Math.max(1, W - m.l - m.r);
      return Math.max(0, Math.min(n - 1, Math.round(frac * (n - 1))));
    };

    svg.addEventListener('pointermove', e => {
      const i = indexFromEvent(e);
      const r = svg.getBoundingClientRect();
      const px = x(i);
      hoverEl.setAttribute('x1', px.toFixed(1));
      hoverEl.setAttribute('x2', px.toFixed(1));
      hoverEl.setAttribute('opacity', '1');

      const lines = series.map(s => {
        const v = s.values[i];
        return `<div style="display:flex;justify-content:space-between;gap:1rem"><span style="color:${s.color}">${esc(s.label)}</span><b>${v !== null && v !== undefined ? `${fmtNum(v, 2)} ${esc(unit)}` : '—'}</b></div>`;
      }).join('');
      const pairedBadge = paired && !paired[i] ? ' <span class="dim">(unpaired)</span>' : '';
      tip.innerHTML = `<b>${esc(dates[i])}${pairedBadge}</b>${lines}`;

      const leftPx = (px / W) * r.width;
      const clampedLeft = Math.max(70, Math.min(r.width - 70, leftPx));
      tip.style.left = `${clampedLeft}px`;
      tip.style.top = '18px';
      tip.classList.add('on');
    });

    svg.addEventListener('pointerleave', () => {
      hoverEl.setAttribute('opacity', '0');
      tip.classList.remove('on');
    });

    if (onSelectDate) {
      svg.style.cursor = 'pointer';
      svg.addEventListener('click', e => {
        const i = indexFromEvent(e);
        onSelectDate(dates[i], i);
      });
    }
  }

  /**
   * Grouped bar chart for horizons, weather delays, seasonal groups, and yearly breakdowns.
   */
  function renderGroupedBarChart(host, {
    categories, // string[]
    series, // [{ key, label, color, values: (number|null)[] }]
    unit = '',
    ariaLabel = 'Grouped bar chart',
  }) {
    if (!categories.length || !series.length) {
      host.innerHTML = '<div class="empty"><b>No comparison data</b>Select another filter combination.</div>';
      return;
    }
    const W = 760;
    const H = 260;
    const m = { l: 58, r: 14, t: 16, b: 36 };
    const allVals = series.flatMap(s => s.values);
    const [minY, maxY] = niceBounds(allVals, 0.1, true);
    const ticks = tickValues(minY, maxY, 5);
    const y = v => m.t + (1 - (v - minY) / (maxY - minY)) * (H - m.t - m.b);
    const zeroY = y(Math.max(minY, 0));

    let grid = '';
    let axis = '';
    for (const tv of ticks) {
      const py = y(tv).toFixed(1);
      grid += `<line x1="${m.l}" x2="${W - m.r}" y1="${py}" y2="${py}"/>`;
      axis += `<text x="${m.l - 8}" y="${Number(py) + 4}" text-anchor="end">${esc(fmtNum(tv, 1))}</text>`;
    }

    const plotW = W - m.l - m.r;
    const groupW = plotW / categories.length;
    const innerW = groupW * 0.72;
    const barW = Math.max(4, innerW / Math.max(1, series.length) - 2);

    let bars = '';
    categories.forEach((cat, ci) => {
      const gx = m.l + ci * groupW + (groupW - innerW) / 2;
      axis += `<text x="${(m.l + (ci + 0.5) * groupW).toFixed(1)}" y="${H - 10}" text-anchor="middle">${esc(cat)}</text>`;
      series.forEach((s, si) => {
        const val = s.values[ci];
        if (val === null || val === undefined || !Number.isFinite(val)) return;
        const bx = gx + si * (barW + 2);
        const top = val >= 0 ? y(val) : zeroY;
        const bh = Math.max(1.5, Math.abs(y(val) - zeroY));
        bars += `<rect data-ci="${ci}" data-si="${si}" x="${bx.toFixed(1)}" y="${top.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${s.color}" opacity="0.9"/>`;
      });
    });

    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(ariaLabel)}"><g class="grid">${grid}</g><g class="axis">${axis}</g>${bars}</svg>`;
    const tip = ensureTip(host);
    const svg = host.querySelector('svg');

    svg.addEventListener('pointermove', e => {
      const rect = e.target.closest('rect[data-ci]');
      if (!rect) {
        tip.classList.remove('on');
        return;
      }
      const ci = Number(rect.dataset.ci);
      const si = Number(rect.dataset.si);
      const s = series[si];
      const v = s.values[ci];
      const r = svg.getBoundingClientRect();
      const rr = rect.getBoundingClientRect();
      tip.innerHTML = `<b>${esc(categories[ci])} · ${esc(s.label)}</b>${fmtNum(v, 3)} ${esc(unit)}`;
      tip.style.left = `${rr.left - r.left + rr.width / 2}px`;
      tip.style.top = `${Math.max(24, rr.top - r.top)}px`;
      tip.classList.add('on');
    });
    svg.addEventListener('pointerleave', () => tip.classList.remove('on'));
  }

  /**
   * Horizontal interval / whisker plot on a shared zero reference line (for uncertainty.json).
   */
  function renderIntervalChart(host, { rows, unit = 'MU/day', ariaLabel = 'Bootstrap uncertainty intervals' }) {
    if (!rows.length) {
      host.innerHTML = '<div class="empty"><b>No uncertainty intervals</b>Select a single state and split with interval data.</div>';
      return;
    }
    const W = 760;
    const rowH = 26;
    const m = { l: 200, r: 24, t: 16, b: 28 };
    const H = m.t + m.b + rows.length * rowH;
    const allVals = rows.flatMap(r => [r.lower_95, r.upper_95, r.mae_improvement_mu, 0]);
    const [minX, maxX] = niceBounds(allVals, 0.08, false);
    const x = v => m.l + ((v - minX) / (maxX - minX)) * (W - m.l - m.r);
    const zeroX = x(0);

    const ticks = tickValues(minX, maxX, 5);
    let grid = '';
    let axis = '';
    for (const tv of ticks) {
      const px = x(tv).toFixed(1);
      grid += `<line x1="${px}" x2="${px}" y1="${m.t}" y2="${H - m.b}"/>`;
      axis += `<text x="${px}" y="${H - 8}" text-anchor="middle">${esc(fmtNum(tv, 2))}</text>`;
    }

    let items = `<line x1="${zeroX.toFixed(1)}" x2="${zeroX.toFixed(1)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--line-strong)" stroke-width="1.5" stroke-dasharray="4 3"/>`;
    rows.forEach((r, idx) => {
      const cy = m.t + (idx + 0.5) * rowH;
      const excludesZero = (r.lower_95 > 0 && r.upper_95 > 0) || (r.lower_95 < 0 && r.upper_95 < 0);
      const color = excludesZero ? (r.mae_improvement_mu >= 0 ? 'var(--good)' : 'var(--rose)') : 'var(--warn)';
      const x1 = x(r.lower_95).toFixed(1);
      const x2 = x(r.upper_95).toFixed(1);
      const xm = x(r.mae_improvement_mu).toFixed(1);
      axis += `<text x="${m.l - 10}" y="${(cy + 4).toFixed(1)}" text-anchor="end">${esc(r.label)}</text>`;
      items += `<line data-idx="${idx}" x1="${x1}" x2="${x2}" y1="${cy.toFixed(1)}" y2="${cy.toFixed(1)}" stroke="${color}" stroke-width="3" stroke-linecap="round"/>`;
      items += `<circle data-idx="${idx}" cx="${xm}" cy="${cy.toFixed(1)}" r="4.5" fill="${color}"/>`;
    });

    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(ariaLabel)}"><g class="grid">${grid}</g><g class="axis">${axis}</g>${items}</svg>`;
    const tip = ensureTip(host);
    const svg = host.querySelector('svg');
    svg.addEventListener('pointermove', e => {
      const el = e.target.closest('[data-idx]');
      if (!el) {
        tip.classList.remove('on');
        return;
      }
      const r = rows[Number(el.dataset.idx)];
      const sr = svg.getBoundingClientRect();
      const er = el.getBoundingClientRect();
      tip.innerHTML = `<b>${esc(r.label)}</b>Mean ${fmtNum(r.mae_improvement_mu, 3)} ${esc(unit)}<br>95% CI [${fmtNum(r.lower_95, 3)}, ${fmtNum(r.upper_95, 3)}]`;
      tip.style.left = `${er.left - sr.left + er.width / 2}px`;
      tip.style.top = `${Math.max(24, er.top - sr.top)}px`;
      tip.classList.add('on');
    });
    svg.addEventListener('pointerleave', () => tip.classList.remove('on'));
  }

  /**
   * Histogram for signed error, absolute error, or paired MAE difference.
   */
  function renderHistogramChart(host, { values, unit = '', bins = 24, label = 'Distribution', color = 'var(--series-a)' }) {
    const clean = values.filter(v => v !== null && v !== undefined && Number.isFinite(v));
    if (!clean.length) {
      host.innerHTML = '<div class="empty"><b>No values to bin</b></div>';
      return;
    }
    const min = Math.min(...clean);
    const max = Math.max(...clean);
    const span = max - min || 1;
    const step = span / bins;
    const counts = new Array(bins).fill(0);
    for (const v of clean) {
      const bi = Math.min(bins - 1, Math.max(0, Math.floor((v - min) / step)));
      counts[bi]++;
    }

    const W = 760;
    const H = 220;
    const m = { l: 44, r: 14, t: 14, b: 28 };
    const maxC = Math.max(...counts, 1);
    const y = c => m.t + (1 - c / maxC) * (H - m.t - m.b);
    const x = b => m.l + (b / bins) * (W - m.l - m.r);
    const bw = (W - m.l - m.r) / bins - 1.5;

    let grid = '';
    let axis = '';
    for (const tv of tickValues(0, maxC, 4)) {
      const py = y(tv).toFixed(1);
      grid += `<line x1="${m.l}" x2="${W - m.r}" y1="${py}" y2="${py}"/>`;
      axis += `<text x="${m.l - 6}" y="${Number(py) + 4}" text-anchor="end">${Math.round(tv)}</text>`;
    }
    for (let k = 0; k <= 4; k++) {
      const v = min + (k / 4) * span;
      const px = m.l + (k / 4) * (W - m.l - m.r);
      axis += `<text x="${px.toFixed(1)}" y="${H - 6}" text-anchor="middle">${fmtNum(v, 1)}</text>`;
    }
    const zeroLine = min < 0 && max > 0
      ? `<line x1="${(m.l + ((0 - min) / span) * (W - m.l - m.r)).toFixed(1)}" x2="${(m.l + ((0 - min) / span) * (W - m.l - m.r)).toFixed(1)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--line-strong)" stroke-dasharray="3 3"/>`
      : '';

    const bars = counts.map((c, i) => {
      const bh = Math.max(0, H - m.b - y(c));
      return `<rect data-b="${i}" x="${x(i).toFixed(1)}" y="${y(c).toFixed(1)}" width="${Math.max(2, bw).toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${color}" opacity="0.85"/>`;
    }).join('');

    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}"><g class="grid">${grid}</g><g class="axis">${axis}</g>${zeroLine}${bars}</svg>`;
    const tip = ensureTip(host);
    const svg = host.querySelector('svg');
    svg.addEventListener('pointermove', e => {
      const rect = e.target.closest('rect[data-b]');
      if (!rect) { tip.classList.remove('on'); return; }
      const bi = Number(rect.dataset.b);
      const lo = min + bi * step;
      const hi = lo + step;
      const sr = svg.getBoundingClientRect();
      const rr = rect.getBoundingClientRect();
      tip.innerHTML = `<b>${fmtNum(lo, 2)} to ${fmtNum(hi, 2)} ${esc(unit)}</b>${counts[bi]} days`;
      tip.style.left = `${rr.left - sr.left + rr.width / 2}px`;
      tip.style.top = `${Math.max(20, rr.top - sr.top)}px`;
      tip.classList.add('on');
    });
    svg.addEventListener('pointerleave', () => tip.classList.remove('on'));
  }

  /**
   * Daily calendar heatmap grouped by year (one cell per calendar day, colored by status).
   */
  function renderCalendarHeatmap(host, { days, activeStatuses, onSelectYear = null }) {
    if (!days.length) {
      host.innerHTML = '<div class="empty"><b>Select a single state</b>Calendar heatmap shows daily quality flags for one state at a time.</div>';
      return;
    }
    const STATUS_COLORS = {
      observed: 'var(--good)',
      duplicate_resolved: 'var(--series-e)',
      conflict: 'var(--warn)',
      missing_date: 'var(--series-b)',
      missing_value: 'var(--series-d)',
    };

    const byYear = new Map();
    for (const d of days) {
      const yr = d.date.slice(0, 4);
      if (!byYear.has(yr)) byYear.set(yr, []);
      byYear.get(yr).push(d);
    }
    const years = [...byYear.keys()].sort();
    const cell = 2.05;
    const gap = 0.35;
    const pitch = cell + gap;
    const rowH = 14;
    const m = { l: 42, r: 10, t: 8, b: 8 };
    const W = m.l + 366 * pitch + m.r;
    const H = m.t + years.length * rowH + m.b;

    let rects = '';
    let labels = '';
    years.forEach((yr, yi) => {
      const yPos = m.t + yi * rowH;
      labels += `<text class="yr-label" data-yr="${yr}" x="${m.l - 8}" y="${(yPos + 7).toFixed(1)}" text-anchor="end" style="cursor:pointer">${yr}</text>`;
      const list = byYear.get(yr);
      list.forEach((d, di) => {
        const active = activeStatuses.size === 0 || activeStatuses.has(d.status);
        const col = STATUS_COLORS[d.status] || 'var(--line)';
        const op = active ? (d.status === 'observed' ? '0.62' : '0.95') : '0.12';
        rects += `<rect data-yr="${yr}" data-di="${di}" x="${(m.l + di * pitch).toFixed(2)}" y="${yPos.toFixed(2)}" width="${cell}" height="9" rx="0.6" fill="${col}" opacity="${op}"/>`;
      });
    });

    host.innerHTML = `<svg viewBox="0 0 ${W.toFixed(1)} ${H.toFixed(1)}" role="img" aria-label="Daily data status calendar heatmap"><g class="axis">${labels}</g>${rects}</svg>`;
    const tip = ensureTip(host);
    const svg = host.querySelector('svg');
    svg.addEventListener('pointermove', e => {
      const r = e.target.closest('rect[data-yr]');
      if (!r) { tip.classList.remove('on'); return; }
      const d = byYear.get(r.dataset.yr)[Number(r.dataset.di)];
      const sr = svg.getBoundingClientRect();
      const rr = r.getBoundingClientRect();
      tip.innerHTML = `<b>${esc(d.date)}</b>${esc(d.status)}${d.value !== null ? ` · ${fmtNum(d.value, 2)}` : ''}`;
      tip.style.left = `${Math.max(70, Math.min(sr.width - 70, rr.left - sr.left))}px`;
      tip.style.top = `${Math.max(20, rr.top - sr.top)}px`;
      tip.classList.add('on');
    });
    svg.addEventListener('pointerleave', () => tip.classList.remove('on'));
    if (onSelectYear) {
      svg.addEventListener('click', e => {
        const el = e.target.closest('[data-yr]');
        if (el) onSelectYear(el.dataset.yr);
      });
    }
  }

  return {
    renderLineChart,
    renderGroupedBarChart,
    renderIntervalChart,
    renderHistogramChart,
    renderCalendarHeatmap,
  };
})();

