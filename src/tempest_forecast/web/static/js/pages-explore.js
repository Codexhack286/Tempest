/* Page controllers for index, overview, models, and forecast. */
window.TempestPagesA = (() => {
  const C = window.TempestCore;
  const G = window.TempestCharts;

  async function initIndex() {
    let catalog = null;
    try { catalog = await C.apiGet('/api/catalog'); } catch { return; }
    document.querySelectorAll('.index a[data-state]').forEach(a => {
      const st = a.dataset.state;
      const targets = new Set((catalog.combinations || []).filter(c => c.state === st).map(c => c.target));
      const labels = [];
      if (targets.has('energy_met_mu')) labels.push('Energy met');
      if (targets.has('peak_met_mw')) labels.push('Peak met');
      if (targets.has('peak_unmet_mw')) labels.push('Peak unmet');
      const meta = a.querySelector('.meta');
      if (meta && labels.length) meta.textContent = `${labels.join(' · ')} · 1–14d`;
    });
  }

  async function initOverview() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const targetEl = document.getElementById('f-target');
    const horizonEl = document.getElementById('f-horizon');
    const weatherEl = document.getElementById('f-weather');
    const metricGroup = document.getElementById('f-metric');
    const quickHzGroup = document.getElementById('f-quick-hz');
    const ovStateEl = document.getElementById('ov-state');
    const hzChips = document.getElementById('hz-models');
    const delayChips = document.getElementById('delay-chips');

    targetEl.value = filters.target;
    horizonEl.value = filters.horizon;
    weatherEl.value = filters.weather_set;
    if (ovStateEl && filters.state && filters.state !== 'All states') ovStateEl.value = filters.state;

    const setPressed = (group, val) => {
      if (!group) return;
      group.querySelectorAll('button').forEach(b => {
        if (b.dataset.value === String(val)) b.setAttribute('aria-pressed', 'true');
        else b.removeAttribute('aria-pressed');
      });
    };
    setPressed(metricGroup, filters.metric);
    setPressed(quickHzGroup, filters.horizon === 'all' ? '1' : filters.horizon);

    let lastData = null;
    let lastForecast = null;

    async function refresh() {
      C.syncAvailability(catalog, { targetEl, horizonEl, weatherSetEl: weatherEl });
      const target = targetEl.value;
      const horizon = horizonEl.value;
      const weatherSet = weatherEl.value;
      const metric = metricGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'mae';
      const ovState = ovStateEl?.value || 'Karnataka';
      setPressed(quickHzGroup, horizon === 'all' ? '1' : horizon);
      C.saveSharedFilters({ target, horizon, weather_set: weatherSet, metric, state: ovState });

      const noticeEl = document.getElementById('ov-notice');
      if (target === 'peak_unmet_mw') {
        noticeEl.className = 'notice warn';
        noticeEl.innerHTML = '<span><strong>Peak unmet (exploratory).</strong> Only Karnataka at 1-day horizon is available; validation has zero positive shortfall days, so sMAPE% can exceed 100%.</span>';
      } else if (weatherSet === 'core') {
        noticeEl.className = 'notice';
        noticeEl.innerHTML = '<span><strong>Core weather (8 temperature/dewpoint features).</strong> Precomputed for Karnataka; every comparison is scored on identical paired days.</span>';
      } else {
        noticeEl.className = 'notice';
        noticeEl.innerHTML = '<span><strong>Matched paired evaluation (2022–Apr 2024).</strong> Every row compares weather-aware models against load-only Ridge on identical paired dates.</span>';
      }

      lastData = await C.apiGet('/api/overview', { target, horizon, weather_set: weatherSet, metric });
      const unit = C.metricUnit(metric, target);
      const mLabel = C.metricLabel(metric);

      const ths = document.querySelectorAll('#ov-table thead th button');
      if (ths.length >= 8) {
        ths[1].innerHTML = `Ridge ${C.esc(mLabel)}<br>${C.esc(unit)}`;
        ths[2].innerHTML = `Ridge RMSE<br>${C.esc(C.unitOf(target))}`;
        ths[4].innerHTML = `Best ${C.esc(mLabel)}<br>${C.esc(unit)}`;
      }

      const tbody = document.querySelector('#ov-table tbody');
      if (!lastData.states_table.length) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center" class="dim">No benchmark rows for this selection.</td></tr>';
      } else {
        tbody.innerHTML = lastData.states_table.map(r => {
          const gCls = r.gain_vs_ridge_pct >= 0 ? 'pos' : 'neg';
          const sCls = r.same_model_gain_pct >= 0 ? 'pos' : 'neg';
          const modelLabel = `${C.MODEL_LABELS[r.best_model] || r.best_model} · ${C.VARIANT_LABELS[r.best_experiment] || r.best_experiment}`;
          return `<tr>
            <td><a href="models.html?state=${encodeURIComponent(r.state)}&target=${encodeURIComponent(target)}&horizon=${encodeURIComponent(lastData.resolved_horizon)}&weather_set=${encodeURIComponent(weatherSet)}">${C.esc(r.state)}</a></td>
            <td>${C.fmtNum(r.ridge_metric, 2)}</td>
            <td>${C.fmtNum(r.ridge_rmse, 2)}</td>
            <td style="text-align:left">${C.esc(modelLabel)}</td>
            <td class="best">${C.fmtNum(r.best_metric, 2)}</td>
            <td class="${gCls}">${C.fmtPct(r.gain_vs_ridge_pct, true)}</td>
            <td class="${sCls}">${C.fmtPct(r.same_model_gain_pct, true)}</td>
            <td class="dim">${C.fmtInt(r.paired_days)} / ${C.fmtInt(r.observed_days)}</td>
          </tr>`;
        }).join('');
      }

      // Sync ov-state options to states present in horizon series
      if (ovStateEl) {
        const availStates = Object.keys(lastData.horizon_series_by_state);
        [...ovStateEl.options].forEach(o => {
          o.disabled = availStates.length > 0 && !availStates.includes(o.value);
        });
        if (ovStateEl.selectedOptions[0]?.disabled && availStates.length) {
          ovStateEl.value = availStates[0];
        }
      }

      drawHorizonAndDelayBars();
      await drawDelaySeries();
    }

    function drawHorizonAndDelayBars() {
      if (!lastData) return;
      const state = ovStateEl?.value || 'Karnataka';
      const target = targetEl.value;
      const metric = lastData.metric;
      const unit = C.metricUnit(metric, target);

      const hzPts = lastData.horizon_series_by_state[state] || [];
      const activeHzSeries = [...(hzChips?.querySelectorAll('[aria-pressed="true"]') || [])].map(b => b.dataset.series);
      const hzSeriesDefs = {
        load_only__ridge: { label: 'Ridge, load only', color: 'var(--series-d)' },
        weather_delay_0__ridge: { label: 'Ridge + weather (d0)', color: 'var(--series-a)' },
        weather_delay_0__ridge_hist_gb: { label: 'Ridge+HGB + weather (d0)', color: 'var(--series-b)' },
      };
      G.renderGroupedBarChart(document.getElementById('hz-chart'), {
        categories: hzPts.map(p => `${p.horizon_days} day${p.horizon_days > 1 ? 's' : ''}`),
        series: activeHzSeries.filter(k => hzSeriesDefs[k]).map(k => ({
          key: k,
          label: hzSeriesDefs[k].label,
          color: hzSeriesDefs[k].color,
          values: hzPts.map(p => p[k] ?? null),
        })),
        unit,
        ariaLabel: `${state} error across horizons`,
      });

      const delayMap = lastData.delay_sensitivity_by_state[state] || {};
      const cats = ['load_only', 'weather_delay_0', 'weather_delay_1', 'weather_delay_2']
        .filter(k => delayMap[k]);
      const delayBarSeries = ['ridge', 'ridge_hist_gb', 'mlp']
        .filter(m => cats.some(c => delayMap[c]?.[m]))
        .map(m => ({
          key: m,
          label: C.MODEL_LABELS[m] || m,
          color: C.SERIES_COLORS[m],
          values: cats.map(c => delayMap[c]?.[m]?.[metric] ?? null),
        }));
      G.renderGroupedBarChart(document.getElementById('delay-bar-chart'), {
        categories: cats.map(c => C.VARIANT_LABELS[c] || c),
        series: delayBarSeries,
        unit,
        ariaLabel: `${state} weather delay sensitivity`,
      });
    }

    async function drawDelaySeries() {
      const state = ovStateEl?.value || 'Karnataka';
      const target = targetEl.value;
      const horizon = horizonEl.value === 'all' ? '1' : horizonEl.value;
      const weatherSet = weatherEl.value;
      const host = document.getElementById('delay-series-chart');
      const cap = document.getElementById('delay-series-cap');
      try {
        lastForecast = await C.apiGet('/api/forecast', {
          state, target, horizon, weather_set: weatherSet, split: 'benchmark', model: 'ridge',
        });
      } catch {
        lastForecast = { available: false };
      }
      if (!lastForecast.available) {
        host.innerHTML = '<div class="empty"><b>No daily forecast series</b>Select an available combination.</div>';
        return;
      }
      const tail = lastForecast.series.slice(-120);
      const activeVars = [...(delayChips?.querySelectorAll('[aria-pressed="true"]') || [])].map(b => b.dataset.series);
      const unit = C.unitOf(target);
      const series = [
        { key: 'actual', label: 'Actual', color: 'var(--text)', values: tail.map(r => r.actual), isActual: true },
        ...activeVars.map(v => ({
          key: v,
          label: `${C.VARIANT_LABELS[v]} (Ridge)`,
          color: C.SERIES_COLORS[v],
          values: tail.map(r => r.variants[v]?.ridge ?? null),
        })),
      ];
      G.renderLineChart(host, {
        dates: tail.map(r => r.target_date),
        series,
        paired: tail.map(r => r.paired),
        unit,
        ariaLabel: `${state} recent benchmark forecast series`,
      });
      if (cap) cap.textContent = `${state} · ${C.TARGET_LABELS[target]} (${unit}) · latest ${tail.length} benchmark days (horizon ${horizon}d).`;
    }

    [targetEl, horizonEl, weatherEl, ovStateEl].forEach(el => el?.addEventListener('change', refresh));
    metricGroup?.addEventListener('change', refresh);
    quickHzGroup?.addEventListener('change', e => {
      if (e.detail) { horizonEl.value = e.detail; refresh(); }
    });
    hzChips?.addEventListener('change', drawHorizonAndDelayBars);
    delayChips?.addEventListener('change', () => {
      if (lastForecast?.available) {
        const tail = lastForecast.series.slice(-120);
        const activeVars = [...delayChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.series);
        const unit = C.unitOf(targetEl.value);
        G.renderLineChart(document.getElementById('delay-series-chart'), {
          dates: tail.map(r => r.target_date),
          series: [
            { key: 'actual', label: 'Actual', color: 'var(--text)', values: tail.map(r => r.actual), isActual: true },
            ...activeVars.map(v => ({
              key: v,
              label: `${C.VARIANT_LABELS[v]} (Ridge)`,
              color: C.SERIES_COLORS[v],
              values: tail.map(r => r.variants[v]?.ridge ?? null),
            })),
          ],
          paired: tail.map(r => r.paired),
          unit,
        });
      }
    });

    await refresh();
  }

  async function initModels() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const stateEl = document.getElementById('m-state');
    const targetEl = document.getElementById('m-target');
    const horizonEl = document.getElementById('m-horizon');
    const weatherEl = document.getElementById('m-weather');
    const splitEl = document.getElementById('m-split');
    const groupEl = document.getElementById('m-group');
    const variantEl = document.getElementById('m-variant');
    const metricGroup = document.getElementById('m-metric');
    const modelChips = document.getElementById('m-chips');

    stateEl.value = filters.state;
    targetEl.value = filters.target;
    horizonEl.value = filters.horizon === 'all' ? '1' : filters.horizon;
    weatherEl.value = filters.weather_set;
    splitEl.value = filters.split;
    groupEl.value = filters.group;
    variantEl.value = filters.variant;
    metricGroup.querySelectorAll('button').forEach(b => {
      if (b.dataset.value === filters.metric) b.setAttribute('aria-pressed', 'true');
      else b.removeAttribute('aria-pressed');
    });

    let lastData = null;

    async function refresh() {
      C.syncAvailability(catalog, { stateEl, targetEl, horizonEl, weatherSetEl: weatherEl });
      const state = stateEl.value;
      const target = targetEl.value;
      const horizon = horizonEl.value === 'all' ? '1' : horizonEl.value;
      const weatherSet = weatherEl.value;
      const split = splitEl.value;
      const group = groupEl.value;
      const variant = variantEl.value;
      const metric = metricGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'mae';

      C.saveSharedFilters({ state, target, horizon, weather_set: weatherSet, split, group, variant, metric });

      lastData = await C.apiGet('/api/models', {
        state, target, horizon, weather_set: weatherSet, split, group, variant,
      });
      renderModelViews(lastData, metric);
    }

    function renderModelViews(data, metric) {
      const activeModels = new Set([...modelChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.model));
      const treeActive = activeModels.has('hist_gb') || activeModels.has('random_forest');
      document.getElementById('tree-warn').hidden = !treeActive;

      const unit = C.unitOf(data.target);
      const mLabel = C.metricLabel(metric);
      const tbody = document.querySelector('#m-leaderboard tbody');
      document.getElementById('m-th-mae').textContent = `MAE (${unit})`;
      document.getElementById('m-th-rmse').textContent = `RMSE (${unit})`;

      if (!data.available) {
        tbody.innerHTML = '<tr><td colspan="7" style="text-align:center" class="dim">Selected combination is not available on disk.</td></tr>';
        document.getElementById('m-paired-note').textContent = 'No data available.';
        document.getElementById('m-unc-body').innerHTML = '';
        G.renderIntervalChart(document.getElementById('m-unc-chart'), { rows: [] });
        G.renderGroupedBarChart(document.getElementById('m-season-chart'), { categories: [], series: [] });
        G.renderGroupedBarChart(document.getElementById('m-year-chart'), { categories: [], series: [] });
        return;
      }

      const rows = data.leaderboard.filter(r => activeModels.has(r.model));
      const bestVal = rows.length ? Math.min(...rows.map(r => r[metric])) : null;

      tbody.innerHTML = rows.map(r => {
        const isBest = bestVal !== null && Math.abs(r[metric] - bestVal) < 1e-9;
        const gCls = (r.mae_improvement_pct ?? 0) >= 0 ? 'pos' : 'neg';
        const wCls = (r.weather_gain_pct ?? 0) >= 0 ? 'pos' : 'neg';
        return `<tr>
          <td>${C.esc(C.MODEL_LABELS[r.model] || r.model)}</td>
          <td class="${metric === 'mae' && isBest ? 'best' : ''}">${C.fmtNum(r.mae, 2)}</td>
          <td class="${metric === 'rmse' && isBest ? 'best' : ''}">${C.fmtNum(r.rmse, 2)}</td>
          <td class="${metric === 'smape_pct' && isBest ? 'best' : ''}">${C.fmtNum(r.smape_pct, 2)}%</td>
          <td class="${gCls}">${C.fmtPct(r.mae_improvement_pct, true)}</td>
          <td class="${wCls}">${C.fmtPct(r.weather_gain_pct, true)}</td>
          <td class="dim">${C.fmtInt(r.scorable_days)} / ${C.fmtInt(r.paired_days)} / ${C.fmtInt(r.observed_days)}</td>
        </tr>`;
      }).join('');

      document.getElementById('m-paired-note').textContent = data.note
        ? `${data.note} Paired days: ${C.fmtInt(data.paired_days)} of ${C.fmtInt(data.observed_days)} observed target days.`
        : `Scored on ${C.fmtInt(data.paired_days)} paired days out of ${C.fmtInt(data.observed_days)} observed target days (${C.VARIANT_LABELS[data.variant] || data.variant}).`;

      // Uncertainty table & interval plot
      const uncBody = document.getElementById('m-unc-body');
      const uncFiltered = (data.uncertainty || []).filter(u => activeModels.has(u.model));
      if (!uncFiltered.length) {
        uncBody.innerHTML = '<tr><td colspan="5" style="text-align:center" class="dim">Select a single state and active ML models to inspect bootstrap intervals.</td></tr>';
        G.renderIntervalChart(document.getElementById('m-unc-chart'), { rows: [] });
      } else {
        uncBody.innerHTML = uncFiltered.map(u => {
          const ex = (u.lower_95 > 0 && u.upper_95 > 0) || (u.lower_95 < 0 && u.upper_95 < 0);
          const tag = ex ? '<span class="tag ok">Excludes zero</span>' : '<span class="tag warn">Overlaps zero</span>';
          return `<tr>
            <td>${C.esc(C.VARIANT_LABELS[u.experiment] || u.experiment)} · ${C.esc(C.MODEL_LABELS[u.model] || u.model)}</td>
            <td class="${u.mae_improvement_mu >= 0 ? 'pos' : 'neg'}">${C.fmtNum(u.mae_improvement_mu, 3)} ${C.esc(unit)}</td>
            <td>${C.fmtNum(u.lower_95, 3)}</td>
            <td>${C.fmtNum(u.upper_95, 3)}</td>
            <td>${tag}</td>
          </tr>`;
        }).join('');
        G.renderIntervalChart(document.getElementById('m-unc-chart'), {
          rows: uncFiltered.map(u => ({
            ...u,
            label: `${C.VARIANT_LABELS[u.experiment] || u.experiment} · ${C.MODEL_LABELS[u.model] || u.model}`,
          })),
          unit,
        });
      }

      // High-load threshold text
      const threshEl = document.getElementById('m-threshold-note');
      threshEl.textContent = data.high_load_threshold != null
        ? `High-load days are targets ≥ ${C.fmtNum(data.high_load_threshold, 2)} ${unit} (90th percentile of training observations, from protocol.json).`
        : 'Select a single state to view its 90th-percentile training threshold from protocol.json.';

      // Season breakdown grouped bars
      const groupOrder = ['all', 'winter', 'pre_monsoon', 'monsoon', 'post_monsoon', 'high_load'];
      const presentGroups = groupOrder.filter(g => (data.seasons || []).some(r => r.group === g));
      const seasonModels = [...activeModels].filter(m => (data.seasons || []).some(r => r.model === m));
      G.renderGroupedBarChart(document.getElementById('m-season-chart'), {
        categories: presentGroups.map(g => C.GROUP_LABELS[g] || g),
        series: seasonModels.map(m => ({
          key: m,
          label: C.MODEL_LABELS[m] || m,
          color: C.SERIES_COLORS[m],
          values: presentGroups.map(g => {
            const hit = data.seasons.find(r => r.group === g && r.model === m);
            return hit ? hit[metric] : null;
          }),
        })),
        unit: C.metricUnit(metric, data.target),
        ariaLabel: `Season breakdown (${mLabel})`,
      });

      // Yearly breakdown grouped bars + table
      const years = data.yearly || [];
      const yearModels = [...activeModels].filter(m => years.some(y => y.scores?.[m]));
      G.renderGroupedBarChart(document.getElementById('m-year-chart'), {
        categories: years.map(y => y.year),
        series: yearModels.map(m => ({
          key: m,
          label: C.MODEL_LABELS[m] || m,
          color: C.SERIES_COLORS[m],
          values: years.map(y => y.scores?.[m]?.[metric] ?? null),
        })),
        unit: C.metricUnit(metric, data.target),
        ariaLabel: `Yearly breakdown (${mLabel})`,
      });
      const yearBody = document.getElementById('m-year-body');
      yearBody.innerHTML = years.map(y => {
        const refModel = yearModels.includes('ridge_hist_gb') ? 'ridge_hist_gb' : (yearModels[0] || 'ridge');
        const sc = y.scores?.[refModel];
        return `<tr>
          <td>${C.esc(y.year)}</td>
          <td>${C.fmtInt(y.paired_days)} / ${C.fmtInt(y.observed_target_days)}</td>
          <td>${C.esc(C.MODEL_LABELS[refModel] || refModel)}</td>
          <td>${sc ? C.fmtNum(sc[metric], 2) : '—'} ${sc ? C.esc(C.metricUnit(metric, data.target)) : ''}</td>
        </tr>`;
      }).join('');
    }

    [stateEl, targetEl, horizonEl, weatherEl, splitEl, groupEl, variantEl].forEach(el => el?.addEventListener('change', refresh));
    metricGroup?.addEventListener('change', () => lastData && renderModelViews(lastData, metricGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'mae'));
    modelChips?.addEventListener('change', () => lastData && renderModelViews(lastData, metricGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'mae'));

    await refresh();
  }

  async function initForecast() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const stateEl = document.getElementById('fc-state');
    const targetEl = document.getElementById('fc-target');
    const horizonEl = document.getElementById('fc-horizon');
    const weatherEl = document.getElementById('fc-weather');
    const splitEl = document.getElementById('fc-split');
    const modelEl = document.getElementById('fc-model');
    const fromEl = document.getElementById('fc-from');
    const toEl = document.getElementById('fc-to');
    const viewGroup = document.getElementById('fc-view');
    const variantChips = document.getElementById('variants');

    stateEl.value = filters.state === 'All states' ? 'Karnataka' : filters.state;
    targetEl.value = filters.target;
    horizonEl.value = filters.horizon === 'all' ? '1' : filters.horizon;
    weatherEl.value = filters.weather_set;
    splitEl.value = filters.split;

    function applySplitDefaultDates() {
      if (splitEl.value === 'validation') {
        fromEl.value = '2020-01-01';
        toEl.value = '2021-12-31';
      } else {
        fromEl.value = '2022-01-01';
        toEl.value = '2024-04-28';
      }
    }
    applySplitDefaultDates();

    let lastData = null;
    let selectedIndex = 0;

    async function refresh() {
      C.syncAvailability(catalog, { stateEl, targetEl, horizonEl, weatherSetEl: weatherEl });
      const state = stateEl.value;
      const target = targetEl.value;
      const horizon = horizonEl.value;
      const weatherSet = weatherEl.value;
      const split = splitEl.value;
      const model = modelEl.value;
      C.saveSharedFilters({ state, target, horizon, weather_set: weatherSet, split });

      lastData = await C.apiGet('/api/forecast', {
        state, target, horizon, weather_set: weatherSet, split,
        from: fromEl.value, to: toEl.value, model,
      });

      if (!lastData.available || !lastData.series.length) {
        document.getElementById('fc-chart').innerHTML = '<div class="empty"><b>No predictions in this window</b>Adjust state, split, or date range.</div>';
        document.getElementById('fc-largest-body').innerHTML = '';
        document.getElementById('fc-hist-err').innerHTML = '';
        document.getElementById('fc-hist-diff').innerHTML = '';
        return;
      }

      // Disable unavailable model options
      [...modelEl.options].forEach(o => {
        o.disabled = !lastData.available_models.includes(o.value);
      });
      if (modelEl.selectedOptions[0]?.disabled) modelEl.value = lastData.selected_model;

      selectedIndex = lastData.series.length - 1;
      drawChartAndHist();
      renderInspector();
      renderLargestErrors();
    }

    function drawChartAndHist() {
      if (!lastData?.available) return;
      const rows = lastData.series;
      const model = modelEl.value;
      const unit = C.unitOf(lastData.target);
      const view = viewGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'forecast';
      const activeVariants = [...variantChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.series);
      const dates = rows.map(r => r.target_date);
      const paired = rows.map(r => r.paired);

      const getVal = (row, variant) => {
        if (model === 'persistence' || model === 'same_weekday') return row[model];
        return row.variants[variant]?.[model] ?? null;
      };

      const series = [];
      if (view === 'forecast') {
        series.push({
          key: 'actual', label: 'Actual', color: 'var(--text)',
          values: rows.map(r => r.actual), isActual: true,
        });
      }
      for (const v of activeVariants) {
        series.push({
          key: v,
          label: `${C.VARIANT_LABELS[v]} (${C.MODEL_LABELS[model] || model})`,
          color: C.SERIES_COLORS[v],
          values: rows.map(r => {
            const p = getVal(r, v);
            if (p === null || r.actual === null) return view === 'forecast' ? p : null;
            if (view === 'signed') return p - r.actual;
            if (view === 'abs') return Math.abs(p - r.actual);
            return p;
          }),
        });
      }

      const highlightDate = rows[selectedIndex]?.target_date || null;
      G.renderLineChart(document.getElementById('fc-chart'), {
        dates,
        series,
        paired,
        unit,
        highlightDate,
        ariaLabel: `${lastData.state} ${view} chart`,
        onSelectDate: (_d, idx) => {
          selectedIndex = idx;
          renderInspector();
          drawChartAndHist();
        },
      });

      const primaryVar = activeVariants.includes('weather_delay_0') ? 'weather_delay_0' : activeVariants[0];
      const pairedCounts = lastData.paired_counts?.[primaryVar || 'load_only'];
      document.getElementById('fc-chart-note').textContent = pairedCounts
        ? `Showing ${rows.length} days (${C.fmtInt(pairedCounts.paired_days)} paired of ${C.fmtInt(pairedCounts.observed_days)} observed in ${lastData.split}). Shaded bands are unpaired dates. Click any point to inspect.`
        : `Showing ${rows.length} days. Click any point on the chart to inspect cutoff dates.`;

      // Histograms
      const primaryErrs = rows
        .filter(r => r.paired && r.actual !== null && getVal(r, primaryVar) !== null)
        .map(r => {
          const p = getVal(r, primaryVar);
          return view === 'abs' ? Math.abs(p - r.actual) : (p - r.actual);
        });
      G.renderHistogramChart(document.getElementById('fc-hist-err'), {
        values: primaryErrs,
        unit,
        label: `${C.VARIANT_LABELS[primaryVar] || ''} ${view === 'abs' ? 'absolute' : 'signed'} error`,
        color: C.SERIES_COLORS[primaryVar] || 'var(--series-a)',
      });

      const pairedDiffs = rows
        .filter(r => r.paired && r.actual !== null && getVal(r, 'load_only') !== null && getVal(r, 'weather_delay_0') !== null)
        .map(r => Math.abs(getVal(r, 'load_only') - r.actual) - Math.abs(getVal(r, 'weather_delay_0') - r.actual));
      G.renderHistogramChart(document.getElementById('fc-hist-diff'), {
        values: pairedDiffs,
        unit,
        label: 'Paired error reduction |err(load_only)| - |err(delay 0)|',
        color: 'var(--good)',
      });
    }

    function renderInspector() {
      const row = lastData?.series?.[selectedIndex];
      if (!row) return;
      const unit = C.unitOf(lastData.target);
      const model = modelEl.value;
      const activeVariants = [...variantChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.series);
      const wCutoff = row.weather_cutoffs?.[activeVariants.find(v => v !== 'load_only') || 'weather_delay_0'] || row.load_cutoff_date;

      document.getElementById('fc-timeline').innerHTML = `
        <div class="pt"><b>Load cutoff</b>${C.esc(C.fmtDateShort(row.load_cutoff_date))}</div>
        <div class="pt"><b>Weather cutoff</b>${C.esc(C.fmtDateShort(wCutoff))}</div>
        <div class="pt"><b>Issue date</b>${C.esc(C.fmtDateShort(row.issue_date))}</div>
        <div class="pt target"><b>Target date</b>${C.esc(C.fmtDateShort(row.target_date))}</div>
      `;

      const predItems = activeVariants.map(v => {
        const val = (model === 'persistence' || model === 'same_weekday') ? row[model] : row.variants[v]?.[model];
        return `<dt>${C.esc(C.MODEL_LABELS[model] || model)} · ${C.esc(C.VARIANT_LABELS[v])}</dt><dd>${C.fmtNum(val, 2)} ${C.esc(unit)}</dd>`;
      }).join('');

      document.getElementById('fc-kv').innerHTML = `
        <dt>Actual</dt><dd>${C.fmtNum(row.actual, 2)} ${C.esc(unit)}</dd>
        ${predItems}
        <dt>Persistence (${C.esc(C.fmtDateShort(row.persistence_source_date))})</dt><dd>${C.fmtNum(row.persistence, 2)} ${C.esc(unit)}</dd>
        <dt>Same-weekday (${C.esc(C.fmtDateShort(row.same_weekday_source_date))})</dt><dd>${C.fmtNum(row.same_weekday, 2)} ${C.esc(unit)}</dd>
        <dt>Paired</dt><dd>${row.paired ? '<span class="tag ok">True</span>' : '<span class="tag warn">False (missing inputs)</span>'}</dd>
      `;
    }

    function renderLargestErrors() {
      const activeVariants = [...variantChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.series);
      const vKey = activeVariants.includes('weather_delay_0') ? 'weather_delay_0' : (activeVariants[0] || 'load_only');
      const list = lastData.largest_validation_errors?.[vKey] || [];
      const tbody = document.getElementById('fc-largest-body');
      if (!list.length) {
        tbody.innerHTML = '<tr><td colspan="4" class="dim">No largest error rows available.</td></tr>';
        return;
      }
      tbody.innerHTML = list.map(item => {
        const predKey = Object.keys(item).find(k => !['target_date', 'actual', 'absolute_error'].includes(k));
        return `<tr>
          <td><a href="#" data-jump-date="${C.esc(item.target_date)}">${C.esc(item.target_date)}</a></td>
          <td>${C.fmtNum(item.actual, 2)}</td>
          <td>${C.fmtNum(item[predKey], 2)}</td>
          <td class="neg">${C.fmtNum(item.absolute_error, 2)}</td>
        </tr>`;
      }).join('');
    }

    document.getElementById('fc-largest-body')?.addEventListener('click', async e => {
      const a = e.target.closest('a[data-jump-date]');
      if (!a) return;
      e.preventDefault();
      const targetDate = a.dataset.jumpDate;
      splitEl.value = 'validation';
      fromEl.value = '2020-01-01';
      toEl.value = '2021-12-31';
      await refresh();
      const idx = lastData?.series?.findIndex(r => r.target_date === targetDate) ?? -1;
      if (idx >= 0) {
        selectedIndex = idx;
        renderInspector();
        drawChartAndHist();
      }
    });

    document.getElementById('fc-prev')?.addEventListener('click', () => {
      if (lastData?.series?.length && selectedIndex > 0) {
        selectedIndex--;
        renderInspector();
        drawChartAndHist();
      }
    });
    document.getElementById('fc-next')?.addEventListener('click', () => {
      if (lastData?.series?.length && selectedIndex < lastData.series.length - 1) {
        selectedIndex++;
        renderInspector();
        drawChartAndHist();
      }
    });

    splitEl?.addEventListener('change', () => { applySplitDefaultDates(); refresh(); });
    [stateEl, targetEl, horizonEl, weatherEl, fromEl, toEl].forEach(el => el?.addEventListener('change', refresh));
    modelEl?.addEventListener('change', () => { drawChartAndHist(); renderInspector(); });
    viewGroup?.addEventListener('change', drawChartAndHist);
    variantChips?.addEventListener('change', () => { drawChartAndHist(); renderInspector(); renderLargestErrors(); });

    await refresh();
  }

  return { initIndex, initOverview, initModels, initForecast };
})();
