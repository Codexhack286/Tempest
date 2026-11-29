/* Shared formatting, URL/session filter sync, API client, and availability rules. */
window.TempestCore = (() => {
  const TARGET_UNITS = {
    energy_met_mu: 'MU/day',
    peak_met_mw: 'MW',
    peak_unmet_mw: 'MW',
  };

  const TARGET_LABELS = {
    energy_met_mu: 'Energy met',
    peak_met_mw: 'Peak met',
    peak_unmet_mw: 'Peak unmet (exploratory)',
  };

  const MODEL_LABELS = {
    persistence: 'Persistence',
    same_weekday: 'Same weekday',
    ridge: 'Ridge',
    ridge_hist_gb: 'Ridge + HistGB',
    hist_gb: 'HistGB',
    random_forest: 'Random forest',
    mlp: 'MLP',
  };

  const VARIANT_LABELS = {
    load_only: 'Load only',
    weather_delay_0: 'Delay 0',
    weather_delay_1: 'Delay 1',
    weather_delay_2: 'Delay 2',
  };

  const GROUP_LABELS = {
    all: 'All days',
    winter: 'Winter',
    pre_monsoon: 'Pre-monsoon',
    monsoon: 'Monsoon',
    post_monsoon: 'Post-monsoon',
    high_load: 'High load',
  };

  const STATUS_LABELS = {
    observed: 'Observed',
    duplicate_resolved: 'Duplicate resolved',
    conflict: 'Conflict',
    missing_date: 'Missing date',
    missing_value: 'Missing value',
  };

  const SERIES_COLORS = {
    actual: 'var(--text)',
    load_only: 'var(--series-d)',
    weather_delay_0: 'var(--series-a)',
    weather_delay_1: 'var(--series-b)',
    weather_delay_2: 'var(--series-c)',
    persistence: 'var(--series-d)',
    same_weekday: 'var(--series-e)',
    ridge: 'var(--series-a)',
    ridge_hist_gb: 'var(--series-b)',
    hist_gb: 'var(--series-c)',
    random_forest: 'var(--warn)',
    mlp: 'var(--good)',
  };

  function esc(val) {
    return String(val ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function unitOf(target) {
    return TARGET_UNITS[target] || 'MU/day';
  }

  function metricUnit(metric, target) {
    return metric === 'smape_pct' ? '%' : unitOf(target);
  }

  function metricLabel(metric) {
    if (metric === 'rmse') return 'RMSE';
    if (metric === 'smape_pct') return 'sMAPE %';
    return 'MAE';
  }

  function fmtNum(value, decimals = 2) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    const num = Number(value);
    const abs = Math.abs(num);
    const d = abs >= 100 ? 1 : decimals;
    return num.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function fmtInt(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    return Number(value).toLocaleString('en-US');
  }

  function fmtPct(value, signed = false) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
    const num = Number(value);
    const prefix = signed && num > 0 ? '+' : '';
    return `${prefix}${num.toFixed(2)}%`;
  }

  function fmtDateShort(iso) {
    if (!iso) return '—';
    const dt = new Date(`${iso}T00:00:00Z`);
    if (Number.isNaN(dt.getTime())) return iso;
    return dt.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  }

  function loadSharedFilters(defaults = {}) {
    const qs = new URLSearchParams(window.location.search);
    let stored = {};
    try {
      stored = JSON.parse(sessionStorage.getItem('tempest_filters') || '{}');
    } catch {
      stored = {};
    }
    const merged = {
      state: 'Karnataka',
      target: 'energy_met_mu',
      horizon: '1',
      weather_set: 'extended',
      split: 'benchmark',
      group: 'all',
      metric: 'mae',
      variant: 'weather_delay_0',
      ...stored,
      ...defaults,
    };
    for (const k of Object.keys(merged)) {
      if (qs.has(k) && qs.get(k)) merged[k] = qs.get(k);
    }
    return merged;
  }

  function saveSharedFilters(patch) {
    const current = loadSharedFilters();
    const next = { ...current, ...patch };
    try {
      sessionStorage.setItem('tempest_filters', JSON.stringify(next));
    } catch {
      // ignore storage quota errors
    }
    return next;
  }

  async function apiGet(path, params = {}) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    }
    const url = qs.toString() ? `${path}?${qs}` : path;
    const res = await fetch(url, { cache: 'no-store' });
    if (!res.ok) {
      const msg = await res.text();
      throw new Error(msg || `HTTP ${res.status}`);
    }
    return res.json();
  }

  async function apiPost(path, body) {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function hasCombo(catalog, state, target, horizon, weatherSet) {
    if (!catalog?.combinations) return true;
    const hNum = horizon === 'all' ? null : Number(horizon);
    return catalog.combinations.some(c => {
      if (state && state !== 'All states' && c.state !== state) return false;
      if (target && c.target !== target) return false;
      if (weatherSet && c.weather_set !== weatherSet) return false;
      if (hNum !== null && !c.horizons.includes(hNum)) return false;
      return true;
    });
  }

  function syncAvailability(catalog, { stateEl, targetEl, horizonEl, weatherSetEl }) {
    if (!catalog) return;
    const state = stateEl ? stateEl.value : 'Karnataka';
    const target = targetEl ? targetEl.value : 'energy_met_mu';
    const horizon = horizonEl ? horizonEl.value : '1';
    const weatherSet = weatherSetEl ? weatherSetEl.value : 'extended';

    const updateSelect = (el, checkFn) => {
      if (!el) return;
      [...el.options].forEach(opt => {
        if (!opt.dataset.baseLabel) opt.dataset.baseLabel = opt.textContent;
        const ok = checkFn(opt.value);
        opt.disabled = !ok;
        opt.textContent = ok ? opt.dataset.baseLabel : `${opt.dataset.baseLabel} (not available)`;
      });
      if (el.selectedOptions[0]?.disabled) {
        const firstOk = [...el.options].find(o => !o.disabled);
        if (firstOk) el.value = firstOk.value;
      }
    };

    updateSelect(targetEl, val => hasCombo(catalog, state, val, null, null));
    const curTarget = targetEl ? targetEl.value : target;
    updateSelect(weatherSetEl, val => hasCombo(catalog, state, curTarget, null, val));
    const curWeather = weatherSetEl ? weatherSetEl.value : weatherSet;
    updateSelect(horizonEl, val => val === 'all'
      ? hasCombo(catalog, state, curTarget, '7', curWeather)
      : hasCombo(catalog, state, curTarget, val, curWeather));
  }

  return {
    TARGET_UNITS,
    TARGET_LABELS,
    MODEL_LABELS,
    VARIANT_LABELS,
    GROUP_LABELS,
    STATUS_LABELS,
    SERIES_COLORS,
    esc,
    unitOf,
    metricUnit,
    metricLabel,
    fmtNum,
    fmtInt,
    fmtPct,
    fmtDateShort,
    loadSharedFilters,
    saveSharedFilters,
    apiGet,
    apiPost,
    hasCombo,
    syncAvailability,
  };
})();

