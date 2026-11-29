/* Page controllers for rolling, data quality, protocol, and export. */
window.TempestPagesB = (() => {
  const C = window.TempestCore;
  const G = window.TempestCharts;

  async function initRolling() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const targetEl = document.getElementById('rl-target');
    const weatherEl = document.getElementById('rl-weather');
    const variantEl = document.getElementById('rl-variant');
    const metricGroup = document.getElementById('rl-metric');
    const modelChips = document.getElementById('rl-models');
    const foldTabs = document.getElementById('rl-fold-tabs');

    if (catalog.rolling?.length) {
      const availTargets = new Set(catalog.rolling.map(r => r.target || 'energy_met_mu'));
      const availWeather = new Set(catalog.rolling.map(r => r.weather_set || 'core'));
      [...targetEl.options].forEach(o => {
        if (!o.dataset.baseLabel) o.dataset.baseLabel = o.textContent;
        const ok = availTargets.has(o.value);
        o.disabled = !ok;
        o.textContent = ok ? o.dataset.baseLabel : `${o.dataset.baseLabel} (not available)`;
      });
      [...weatherEl.options].forEach(o => {
        if (!o.dataset.baseLabel) o.dataset.baseLabel = o.textContent;
        const ok = availWeather.has(o.value);
        o.disabled = !ok;
        o.textContent = ok ? o.dataset.baseLabel : `${o.dataset.baseLabel} (not available)`;
      });
      if (targetEl.selectedOptions[0]?.disabled) targetEl.value = [...targetEl.options].find(o => !o.disabled)?.value || 'energy_met_mu';
      if (weatherEl.selectedOptions[0]?.disabled) weatherEl.value = [...weatherEl.options].find(o => !o.disabled)?.value || 'core';
    }
    metricGroup.querySelectorAll('button').forEach(b => {
      if (b.dataset.value === filters.metric) b.setAttribute('aria-pressed', 'true');
      else b.removeAttribute('aria-pressed');
    });

    let lastData = null;
    let selectedFoldId = null;

    async function refresh() {
      lastData = await C.apiGet('/api/rolling', {
        state: 'Karnataka',
        target: targetEl.value,
        weather_set: weatherEl.value,
      });
      if (!lastData.available) {
        document.getElementById('rl-stats').innerHTML = '<div class="empty"><b>No rolling-origin data</b>Run a rolling experiment in Export.</div>';
        return;
      }
      const folds = lastData.metrics[variantEl.value]?.rolling_folds || [];
      foldTabs.innerHTML = folds.map((f, idx) =>
        `<button role="tab" data-fold="${C.esc(f.fold_id)}" aria-selected="${idx === 0 ? 'true' : 'false'}">${C.esc(f.fold_id.replace('_', '–'))}</button>`
      ).join('');
      selectedFoldId = folds[0]?.fold_id || null;
      renderAll();
    }

    function renderAll() {
      if (!lastData?.available) return;
      const variant = variantEl.value;
      const metric = metricGroup.querySelector('[aria-pressed="true"]')?.dataset.value || 'mae';
      const unit = C.unitOf(lastData.target);
      const mUnit = C.metricUnit(metric, lastData.target);
      const activeModels = [...modelChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.model);
      const mInfo = lastData.metrics[variant];
      const bestModel = mInfo?.best_pooled_benchmark_model || 'ridge_hist_gb';
      const pooledScore = mInfo?.pooled_benchmark?.scores?.[bestModel];
      const across = mInfo?.across_folds_benchmark?.[bestModel];

      document.getElementById('rl-lead').textContent =
        `Models refit on everything before each test year across ${mInfo?.fold_count || 0} folds. ${C.fmtInt(mInfo?.pooled_benchmark?.paired_days)} paired days of ${C.fmtInt(mInfo?.pooled_benchmark?.observed_target_days)} observed.`;

      document.getElementById('rl-stats').innerHTML = `
        <dl class="stat"><dt>Best pooled (${C.esc(C.MODEL_LABELS[bestModel] || bestModel)})</dt><dd>${C.fmtNum(pooledScore?.mae, 2)}<small>${C.esc(unit)}</small></dl>
        <dl class="stat"><dt>Pooled RMSE</dt><dd>${C.fmtNum(pooledScore?.rmse, 2)}<small>${C.esc(unit)}</small></dl>
        <dl class="stat"><dt>Mean fold MAE</dt><dd>${C.fmtNum(across?.mean_mae, 2)}<small>${C.esc(unit)}</small></dl>
        <dl class="stat"><dt>Spread across folds (SD)</dt><dd>${C.fmtNum(across?.std_mae, 2)}<small>${C.esc(unit)}</small></dl>
      `;

      // Cross-fold summary table
      const compRows = lastData.comparison.filter(r => activeModels.includes(r.model));
      const bestPooledMae = compRows.length ? Math.min(...compRows.map(r => r.pooled_mae)) : null;
      document.getElementById('rl-comp-body').innerHTML = compRows.map(r => `<tr>
        <td>${C.esc(C.VARIANT_LABELS[r.experiment] || r.experiment)}</td>
        <td>${C.esc(C.MODEL_LABELS[r.model] || r.model)}</td>
        <td class="${Math.abs(r.pooled_mae - bestPooledMae) < 1e-9 ? 'best' : ''}">${C.fmtNum(r.pooled_mae, 2)}</td>
        <td>${C.fmtNum(r.pooled_rmse, 2)}</td>
        <td>${C.fmtNum(r.pooled_smape_pct, 2)}%</td>
        <td>${C.fmtNum(r.mean_fold_mae, 2)} ± ${C.fmtNum(r.std_fold_mae, 2)}</td>
        <td class="dim">${C.fmtInt(r.pooled_paired_days)}</td>
      </tr>`).join('');

      // Selected fold details
      const fold = (mInfo?.rolling_folds || []).find(f => f.fold_id === selectedFoldId);
      if (!fold) return;
      const b = fold.benchmark;
      document.getElementById('rl-fold-kv').innerHTML = `
        <dt>Fold ID</dt><dd>${C.esc(fold.fold_id.replace('_', '–'))}</dd>
        <dt>First issue date</dt><dd>${C.esc(b.first_issue_date)}</dd>
        <dt>Label cutoff date</dt><dd>${C.esc(b.label_cutoff_date)}</dd>
        <dt>Latest fit target</dt><dd>${C.esc(b.latest_fit_target_date)}</dd>
        <dt>Fit days</dt><dd>${C.fmtInt(b.fit_days)}</dd>
        <dt>Paired / observed days</dt><dd>${C.fmtInt(b.paired_days)} / ${C.fmtInt(b.observed_target_days)}</dd>
        <dt>Best validation model</dt><dd><span class="tag plum">${C.esc(C.MODEL_LABELS[fold.best_validation_model] || fold.best_validation_model)}</span></dd>
        <dt>Best benchmark model</dt><dd><span class="tag ok">${C.esc(C.MODEL_LABELS[fold.best_benchmark_model] || fold.best_benchmark_model)}</span></dd>
      `;

      const scoreModels = Object.keys(b.scores || {});
      document.getElementById('rl-fold-scores').innerHTML = scoreModels.map(m => {
        const vs = fold.validation.scores?.[m];
        const bs = b.scores?.[m];
        const params = fold.selected_params?.[m] ? JSON.stringify(fold.selected_params[m]) : '—';
        return `<tr>
          <td>${C.esc(C.MODEL_LABELS[m] || m)}</td>
          <td>${vs ? `${C.fmtNum(vs[metric], 2)} ${C.esc(mUnit)}` : '—'}</td>
          <td class="${m === fold.best_benchmark_model ? 'best' : ''}">${bs ? `${C.fmtNum(bs[metric], 2)} ${C.esc(mUnit)}` : '—'}</td>
          <td class="dim" style="text-align:left;font-size:var(--fs-0)"><code>${C.esc(params)}</code></td>
        </tr>`;
      }).join('');

      // Rolling predictions chart for selected fold
      const foldPreds = lastData.predictions_by_variant?.[variant]?.[selectedFoldId] || [];
      G.renderLineChart(document.getElementById('rl-chart'), {
        dates: foldPreds.map(r => r.target_date),
        series: [
          { key: 'actual', label: 'Actual', color: 'var(--text)', values: foldPreds.map(r => r.actual), isActual: true },
          ...activeModels.map(m => ({
            key: m,
            label: C.MODEL_LABELS[m] || m,
            color: C.SERIES_COLORS[m],
            values: foldPreds.map(r => r[m]),
          })),
        ],
        paired: foldPreds.map(r => r.paired),
        unit,
        ariaLabel: `Rolling fold ${selectedFoldId} predictions`,
      });
    }

    foldTabs?.addEventListener('click', e => {
      const btn = e.target.closest('button[data-fold]');
      if (!btn) return;
      selectedFoldId = btn.dataset.fold;
      renderAll();
    });
    [targetEl, weatherEl, variantEl].forEach(el => el?.addEventListener('change', refresh));
    metricGroup?.addEventListener('change', renderAll);
    modelChips?.addEventListener('change', renderAll);

    await refresh();
  }

  async function initDataQuality() {
    const filters = C.loadSharedFilters();
    const stateEl = document.getElementById('dq-state');
    const targetEl = document.getElementById('dq-target');
    const statusChips = document.getElementById('dq-status-chips');
    const yearEl = document.getElementById('dq-year');

    stateEl.value = filters.state;
    targetEl.value = filters.target;

    let lastData = null;

    async function refresh() {
      const state = stateEl.value;
      const target = targetEl.value;
      C.saveSharedFilters({ state, target });
      lastData = await C.apiGet('/api/data-quality', { state, target });

      renderAuditTables(lastData, state);
      renderHeatmapAndRows(lastData);
      renderDiagnostics(lastData, target);
    }

    function renderAuditTables(data, state) {
      const elec = data.audit?.electricity || {};
      const metricOrder = [
        ['energy_met_mu', 'Energy met'],
        ['peak_met_mw', 'Peak met'],
        ['peak_unmet_mw', 'Peak unmet'],
      ];
      const rowsHtml = metricOrder.map(([key, label]) => {
        const info = elec[key];
        if (!info) return '';
        return `<tr>
          <td>${label} (<code>${C.esc(info.file)}</code>)</td>
          <td>${C.fmtInt(info.raw_rows)}</td>
          <td>${C.fmtInt(info.unique_dates)}</td>
          <td>${C.esc(info.first_date)}</td>
          <td>${C.esc(info.last_date)}</td>
          <td>${C.fmtInt(info.duplicate_dates)}</td>
          <td>${C.fmtInt(info.missing_calendar_dates)}</td>
        </tr>`;
      }).join('');

      const wByState = data.audit?.weather_by_state || {};
      const wInfo = state !== 'All states' && wByState[state] ? wByState[state] : data.audit?.weather;
      const weatherRow = wInfo ? `<tr>
        <td>Weather (${C.esc(wInfo.file)})</td>
        <td>${C.fmtInt(wInfo.raw_rows)}</td>
        <td>${C.fmtInt(wInfo.unique_dates)}</td>
        <td>${C.esc(wInfo.first_date)}</td>
        <td>${C.esc(wInfo.last_date)}</td>
        <td>${C.fmtInt(wInfo.duplicate_dates)}</td>
        <td>${C.fmtInt(wInfo.missing_calendar_dates)}</td>
      </tr>` : '';
      document.getElementById('dq-audit-body').innerHTML = rowsHtml + weatherRow;

      // Calendar gaps for active target
      const activeMetric = elec[data.target] || elec.energy_met_mu;
      const gaps = activeMetric?.calendar_gaps || [];
      document.getElementById('dq-gaps-body').innerHTML = gaps.map(g => `<tr>
        <td>${C.esc(g.start)}</td>
        <td>${C.esc(g.end)}</td>
        <td>${C.fmtInt(g.days)}</td>
      </tr>`).join('') || '<tr><td colspan="3" class="dim">No calendar gaps.</td></tr>';

      // State field audit
      const fields = activeMetric?.fields || {};
      const fieldEntries = state === 'All states'
        ? Object.entries(fields)
        : (fields[state] ? [[state, fields[state]]] : []);
      document.getElementById('dq-fields-body').innerHTML = fieldEntries.map(([st, f]) => `<tr>
        <td>${C.esc(st)}</td>
        <td>${C.fmtInt(f.missing_rows)}</td>
        <td>${C.fmtInt(f.zero_rows)}</td>
        <td>${C.fmtInt(f.negative_rows)}</td>
        <td style="text-align:left;white-space:normal">${f.conflicting_dates?.length ? f.conflicting_dates.map(d => `<code>${C.esc(d)}</code>`).join(', ') : '<span class="dim">None</span>'}</td>
      </tr>`).join('');
    }

    function renderHeatmapAndRows(data) {
      const activeStatuses = new Set([...statusChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.status));
      const counts = data.status_counts || {};
      statusChips.querySelectorAll('.chip').forEach(btn => {
        const st = btn.dataset.status;
        if (!btn.dataset.baseLabel) btn.dataset.baseLabel = btn.textContent;
        btn.textContent = `${btn.dataset.baseLabel} (${C.fmtInt(counts[st] || 0)})`;
      });

      G.renderCalendarHeatmap(document.getElementById('dq-heatmap'), {
        days: data.calendar || [],
        activeStatuses,
        onSelectYear: yr => {
          yearEl.value = yr;
          renderRowsOnly(data);
        },
      });
      renderRowsOnly(data);
    }

    function renderRowsOnly(data) {
      const activeStatuses = new Set([...statusChips.querySelectorAll('[aria-pressed="true"]')].map(b => b.dataset.status));
      const yr = yearEl.value;
      const source = data.calendar?.length
        ? data.calendar.map(r => ({ state: data.state, ...r }))
        : (data.rows || []);
      const filtered = source.filter(r =>
        (activeStatuses.size === 0 || activeStatuses.has(r.status))
        && (yr === 'all' || r.date.startsWith(yr))
      );
      const unit = C.unitOf(data.target);
      document.getElementById('dq-row-count').textContent =
        `Showing ${Math.min(200, filtered.length)} of ${C.fmtInt(filtered.length)} matching state-day rows.`;
      document.getElementById('dq-rows-body').innerHTML = filtered.slice(0, 200).map(r => `<tr>
        <td>${C.esc(r.state)}</td>
        <td>${C.esc(r.date)}</td>
        <td>${r.value !== null ? `${C.fmtNum(r.value, 2)} ${C.esc(unit)}` : '—'}</td>
        <td><span class="tag ${r.status === 'observed' ? 'ok' : (r.status === 'conflict' ? 'warn' : '')}">${C.esc(C.STATUS_LABELS[r.status] || r.status)}</span></td>
      </tr>`).join('') || '<tr><td colspan="4" class="dim">No rows match the selected status/year filters.</td></tr>';
    }

    function renderDiagnostics(data, target) {
      const warn = document.getElementById('dq-unmet-warn');
      const diag = data.target_diagnostics;
      const hasZero = diag && ((diag.validation?.zero_days || 0) > 0 || (diag.benchmark?.zero_days || 0) > 0);
      warn.hidden = target !== 'peak_unmet_mw' && !hasZero;

      const body = document.getElementById('dq-diag-body');
      if (!diag) {
        body.innerHTML = '<tr><td colspan="5" class="dim">No target diagnostics available for this target.</td></tr>';
        return;
      }
      body.innerHTML = ['validation', 'benchmark'].map(sp => {
        const d = diag[sp];
        return `<tr>
          <td>${C.esc(sp)}</td>
          <td>${C.fmtInt(d.observed_days)}</td>
          <td>${C.fmtInt(d.positive_days)}</td>
          <td>${C.fmtInt(d.zero_days)}</td>
          <td>${C.fmtInt(d.negative_days)}</td>
        </tr>`;
      }).join('');
    }

    [stateEl, targetEl].forEach(el => el?.addEventListener('change', refresh));
    yearEl?.addEventListener('change', () => lastData && renderRowsOnly(lastData));
    statusChips?.addEventListener('change', () => lastData && renderHeatmapAndRows(lastData));

    await refresh();
  }

  async function initProtocol() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const stateEl = document.getElementById('pr-state');
    const targetEl = document.getElementById('pr-target');
    const horizonEl = document.getElementById('pr-horizon');
    const weatherEl = document.getElementById('pr-weather');
    const variantEl = document.getElementById('pr-variant');
    const featureSearchEl = document.getElementById('pr-feature-search');
    const modelTabs = document.getElementById('pr-model-tabs');

    stateEl.value = filters.state === 'All states' ? 'Karnataka' : filters.state;
    targetEl.value = filters.target;
    horizonEl.value = filters.horizon === 'all' ? '1' : filters.horizon;
    weatherEl.value = filters.weather_set;
    variantEl.value = filters.variant;

    let lastData = null;
    let selectedModel = 'ridge';

    async function refresh() {
      C.syncAvailability(catalog, { stateEl, targetEl, horizonEl, weatherSetEl: weatherEl });
      const state = stateEl.value;
      const target = targetEl.value;
      const horizon = horizonEl.value;
      const weatherSet = weatherEl.value;
      const variant = variantEl.value;
      C.saveSharedFilters({ state, target, horizon, weather_set: weatherSet, variant });

      lastData = await C.apiGet('/api/protocol', { state, target, horizon, weather_set: weatherSet, variant });
      if (!lastData.available) {
        document.getElementById('pr-kv').innerHTML = '<dt>Status</dt><dd>Selected combination not available on disk.</dd>';
        return;
      }

      const p = lastData.protocol;
      const m = lastData.metrics;
      const hashes = Object.entries(p.input_sha256 || {})
        .map(([k, v]) => `<div><code>${C.esc(k)}</code>: <code>${C.esc(v)}</code></div>`)
        .join('');
      const v = m.versions || {};

      document.getElementById('pr-kv').innerHTML = `
        <dt>Availability</dt><dd>${C.esc(m.availability_assumption)}</dd>
        <dt>Protocol</dt><dd>${C.esc(m.protocol)}</dd>
        <dt>Matching</dt><dd>${C.esc(p.matching)}</dd>
        <dt>Selection</dt><dd>${C.esc(p.selection)}</dd>
        <dt>Weather scope</dt><dd>${C.esc(p.weather_scope)}</dd>
        <dt>Weather units</dt><dd>${C.esc(p.native_temperature_units)}</dd>
        <dt>Load delay · weather delay</dt><dd>${C.esc(m.load_delay_days)} days · ${C.esc(m.weather_delay_days ?? 0)} days (clip ≥ 0: ${m.clip_non_negative ? 'Yes' : 'No'})</dd>
        <dt>Rolling window</dt><dd>${C.esc(m.rolling_window_days)} days, min ${C.esc(m.rolling_min_observations)} observations</dd>
        <dt>Software</dt><dd>Python ${C.esc(p.python)} · NumPy ${C.esc(v.numpy)} · pandas ${C.esc(v.pandas)} · scikit-learn ${C.esc(v.scikit_learn)}</dd>
        <dt>Input checksums (SHA-256)</dt><dd>${hashes}</dd>
      `;

      renderFeatures();
      renderTuning();
    }

    function renderFeatures() {
      const cols = lastData?.metrics?.feature_columns || [];
      const q = (featureSearchEl?.value || '').trim().toLowerCase();
      const filtered = cols.filter(c => c.toLowerCase().includes(q));
      const base = filtered.filter(c => !c.startsWith('weather_'));
      const coreW = filtered.filter(c => [
        'weather_temperature_min', 'weather_temperature_mean', 'weather_temperature_max',
        'weather_dewpoint_mean', 'weather_temperature_range', 'weather_temperature_dewpoint_difference',
        'weather_temperature_mean_7d', 'weather_dewpoint_mean_7d',
      ].includes(c));
      const extW = filtered.filter(c => c.startsWith('weather_') && !coreW.includes(c));

      const block = (title, items) => items.length
        ? `<div style="margin-bottom:1.25rem"><div class="dim" style="font-size:var(--fs-0);margin-bottom:.5rem">${title} (${items.length})</div><div style="display:flex;flex-wrap:wrap;gap:.4rem">${items.map(c => `<span class="tag">${C.esc(c)}</span>`).join('')}</div></div>`
        : '';

      document.getElementById('pr-features-list').innerHTML =
        block('Load & calendar', base) + block('Core weather', coreW) + block('Extended weather', extW)
        || '<p class="dim">No feature columns match your search.</p>';
    }

    function renderTuning() {
      const selMap = lastData?.metrics?.selection_by_model || {};
      const sel = selMap[selectedModel];
      const tbody = document.getElementById('pr-tuning-body');
      const note = document.getElementById('pr-tuning-note');
      if (!sel) {
        tbody.innerHTML = '<tr><td colspan="3" class="dim">Model was not included in this run.</td></tr>';
        note.textContent = '';
        return;
      }
      const unit = C.unitOf(lastData.target);
      const chosenStr = selectedModel === 'ridge'
        ? String(sel.selected_params.alpha)
        : Object.entries(sel.selected_params).map(([k, v]) => `${k}=${v}`).join(', ');
      note.textContent = `Tuned on ${C.fmtInt(sel.paired_days)} paired validation days through ${sel.latest_target_date}.`;

      const entries = Object.entries(sel.candidate_mae || {}).sort((a, b) => a[1] - b[1]);
      tbody.innerHTML = entries.map(([cand, mae]) => {
        const isChosen = cand === chosenStr;
        return `<tr>
          <td style="text-align:left"><code>${C.esc(cand)}</code></td>
          <td class="${isChosen ? 'best' : ''}">${C.fmtNum(mae, 3)} ${C.esc(unit)}</td>
          <td>${isChosen ? '<span class="tag ok">Selected</span>' : ''}</td>
        </tr>`;
      }).join('');
    }

    modelTabs?.addEventListener('click', e => {
      const btn = e.target.closest('button[data-model]');
      if (!btn) return;
      selectedModel = btn.dataset.model;
      renderTuning();
    });
    featureSearchEl?.addEventListener('input', renderFeatures);
    [stateEl, targetEl, horizonEl, weatherEl, variantEl].forEach(el => el?.addEventListener('change', refresh));

    await refresh();
  }

  async function initExport() {
    const catalog = await C.apiGet('/api/catalog');
    const filters = C.loadSharedFilters();

    const dlState = document.getElementById('dl-state');
    const dlTarget = document.getElementById('dl-target');
    const dlHorizon = document.getElementById('dl-horizon');
    const dlWeather = document.getElementById('dl-weather');
    const dlVariant = document.getElementById('dl-variant');
    const dlSplit = document.getElementById('dl-split');

    dlState.value = filters.state === 'All states' ? 'Karnataka' : filters.state;
    dlTarget.value = filters.target;
    dlHorizon.value = filters.horizon === 'all' ? '1' : filters.horizon;
    dlWeather.value = filters.weather_set;
    dlVariant.value = filters.variant;
    dlSplit.value = filters.split;

    function syncDownloads() {
      C.syncAvailability(catalog, { stateEl: dlState, targetEl: dlTarget, horizonEl: dlHorizon, weatherSetEl: dlWeather });
      const q = (kind, fmt) => `/api/export?${new URLSearchParams({
        kind, format: fmt, state: dlState.value, target: dlTarget.value,
        horizon: dlHorizon.value, weather_set: dlWeather.value, variant: dlVariant.value, split: dlSplit.value,
      })}`;
      document.getElementById('dl-comp-csv').href = q('comparison', 'csv');
      document.getElementById('dl-comp-json').href = q('comparison', 'json');
      document.getElementById('dl-pred-csv').href = q('predictions', 'csv');
      document.getElementById('dl-pred-json').href = q('predictions', 'json');
      document.getElementById('dl-metrics-json').href = q('metrics', 'json');
    }
    [dlState, dlTarget, dlHorizon, dlWeather, dlVariant, dlSplit].forEach(el => el?.addEventListener('change', syncDownloads));
    syncDownloads();

    // Live experiment runner
    const runBtn = document.getElementById('run-submit');
    const logPre = document.getElementById('run-log');
    const runStatus = document.getElementById('run-status');

    runBtn?.addEventListener('click', async () => {
      const models = [...document.querySelectorAll('#run-models .chip[aria-pressed="true"]')].map(b => b.dataset.model);
      if (!models.length) {
        runStatus.textContent = 'Select at least one model.';
        return;
      }
      runBtn.disabled = true;
      runStatus.textContent = 'Starting experiment…';
      logPre.textContent = '';

      try {
        const res = await C.apiPost('/api/run', {
          state: document.getElementById('run-state').value,
          target: document.getElementById('run-target').value,
          horizons: document.getElementById('run-horizons').value,
          weather_features: document.getElementById('run-weather').value,
          min_train_years: Number(document.getElementById('run-min-years').value || 3),
          rolling: document.getElementById('run-rolling').getAttribute('aria-pressed') === 'true',
          clip_non_negative: document.getElementById('run-clip').getAttribute('aria-pressed') === 'true',
          models,
        });

        const poll = async () => {
          const job = await C.apiGet(`/api/jobs/${res.job_id}`);
          logPre.textContent = `$ ${job.command}\n\n${(job.logs || []).join('\n')}`;
          logPre.scrollTop = logPre.scrollHeight;
          if (job.status === 'running') {
            runStatus.textContent = `Running (${job.job_id})…`;
            setTimeout(poll, 1500);
          } else {
            runBtn.disabled = false;
            runStatus.textContent = job.status === 'completed'
              ? `Completed (exit 0). Available reports refreshed.`
              : `Failed (exit ${job.exit_code}).`;
            const newCat = await C.apiGet('/api/catalog');
            Object.assign(catalog, newCat);
            syncDownloads();
          }
        };
        setTimeout(poll, 700);
      } catch (err) {
        runBtn.disabled = false;
        runStatus.textContent = `Error: ${err.message}`;
      }
    });
  }

  return { initRolling, initDataQuality, initProtocol, initExport };
})();

