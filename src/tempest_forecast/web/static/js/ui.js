/* Small UI behaviours + a sample-data line chart. Replace sample data with real report data. */
(() => {
  // Mobile rail
  const rail = document.querySelector('.rail'), tg = document.querySelector('.rail-toggle');
  tg?.addEventListener('click', () => { const o = rail.dataset.open === 'true'; rail.dataset.open = String(!o); tg.setAttribute('aria-expanded', String(!o)); });

  // Segmented / tabs: single-select groups
  document.querySelectorAll('[data-single]').forEach(g => g.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b || b.disabled) return;
    g.querySelectorAll('button').forEach(x => { x.removeAttribute('aria-pressed'); x.removeAttribute('aria-selected'); });
    b.setAttribute(g.getAttribute('role') === 'tablist' ? 'aria-selected' : 'aria-pressed', 'true');
    g.dispatchEvent(new CustomEvent('change', { detail: b.dataset.value }));
  }));
  // Chips: multi-select toggles
  document.querySelectorAll('.chips').forEach(g => g.addEventListener('click', e => {
    const b = e.target.closest('.chip'); if (!b) return;
    b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
    g.dispatchEvent(new CustomEvent('change'));
  }));

  // Sample line chart (seeded; clearly labelled as sample in the markup)
  const rng = (s => () => (s = (s * 16807) % 2147483647) / 2147483647)(42);
  const N = 120, actual = Array.from({ length: N }, (_, i) => 235 + 30 * Math.sin(i / 14) + 10 * Math.sin(i / 3.3) + (rng() - .5) * 8);
  const mk = (bias, noise) => actual.map(v => v + bias + (rng() - .5) * noise);
  const SERIES = { actual, load_only: mk(2, 16), weather_delay_0: mk(0, 8), weather_delay_1: mk(1, 10), weather_delay_2: mk(1.5, 13) };
  const COLORS = { actual: 'var(--text)', load_only: 'var(--series-d)', weather_delay_0: 'var(--series-a)', weather_delay_1: 'var(--series-b)', weather_delay_2: 'var(--series-c)' };

  document.querySelectorAll('[data-chart="sample-line"]').forEach(host => {
    const W = 800, H = 280, m = { l: 40, r: 10, t: 10, b: 24 };
    const min = 195, max = 290;
    const x = i => m.l + (i / (N - 1)) * (W - m.l - m.r), y = v => m.t + (1 - (v - min) / (max - min)) * (H - m.t - m.b);
    const chipsFor = host.dataset.chips ? document.querySelector(host.dataset.chips) : null;
    const tip = Object.assign(document.createElement('div'), { className: 'chart-tip' }); host.append(tip);
    const draw = () => {
      const on = new Set(['actual', ...(chipsFor ? [...chipsFor.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.series) : ['weather_delay_0'])]);
      let g = '';
      for (let v = 200; v <= 280; v += 20) g += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}"/>`;
      let ax = ''; for (let v = 200; v <= 280; v += 20) ax += `<text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
      ['Jan', 'Mar', 'May', 'Jul', 'Sep'].forEach((l, k) => ax += `<text x="${x(k * 28)}" y="${H - 4}">${l}</text>`);
      const paths = Object.keys(SERIES).filter(k => on.has(k)).sort((a,b)=>(a==='actual')-(b==='actual')).map(k =>
        `<path class="series ${k === 'actual' ? 'actual' : ''}" stroke="${COLORS[k]}" d="${SERIES[k].map((v, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1)).join('')}"/>`).join('');
      host.querySelector('svg')?.remove();
      host.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Sample forecast chart: actual vs predicted, MU per day"><g class="grid">${g}</g><g class="axis">${ax}</g>${paths}</svg>`);
    };
    draw(); chipsFor?.addEventListener('change', draw);
    host.addEventListener('pointermove', e => {
      const r = host.getBoundingClientRect(), i = Math.max(0, Math.min(N - 1, Math.round(((e.clientX - r.left) / r.width * W - m.l) / (W - m.l - m.r) * (N - 1))));
      tip.innerHTML = `<b>Day ${i + 1} (sample)</b>Actual ${actual[i].toFixed(1)} MU`; tip.style.left = (x(i) / W * r.width) + 'px'; tip.style.top = (y(actual[i]) / H * r.height) + 'px'; tip.classList.add('on');
    });
    host.addEventListener('pointerleave', () => tip.classList.remove('on'));
  });

  // Table sort (numeric/text) for .table-wrap tables with th buttons
  document.querySelectorAll('table[data-sortable]').forEach(t => t.querySelectorAll('th button').forEach((b, c) => b.addEventListener('click', () => {
    const rows = [...t.tBodies[0].rows], dir = b.dataset.dir === 'asc' ? -1 : 1; b.dataset.dir = dir === 1 ? 'asc' : 'desc';
    const val = r => { const s = r.cells[c].textContent.replace(/[^\d.\-]/g, ''); return s === '' ? r.cells[c].textContent : parseFloat(s); };
    rows.sort((a, b2) => (val(a) > val(b2) ? 1 : -1) * dir).forEach(r => t.tBodies[0].append(r));
  })));
})();
