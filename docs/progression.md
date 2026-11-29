# Tempest Project Progression Report

**Repository:** `Tempest` (`tempest-forecast` v0.1.0)  
**Assessment Date:** 2026-11-28  
**Current Phase:** **100% Complete** — Data pipeline, 7-state/multi-horizon/rolling modeling benchmarks, tests, and interactive web UI implemented and verified.

---

## Executive Summary & Completion Estimate

| Workstream | Status | Est. Completion | Notes |
| --- | --- | ---: | --- |
| 1. Project Setup & Configs | Complete | 100% | `configs/karnataka.toml`, `configs/karnataka_full.toml`, `configs/all_states.toml`, `tempest-ui` CLI entrypoint |
| 2. Data Audit & Preparation | Complete & Executed | 100% | `reports/audit/karnataka.json`, `reports/audit/all_states.json`, `data/processed/electricity_daily.csv` (28,952 rows across 7 states) |
| 3. Load-Only Backtests | Complete & Executed | 100% | Single-horizon (`karnataka_load_only`), multi-horizon (`karnataka_full_load_only_multi_horizon`), and 8-fold rolling (`karnataka_load_only_rolling_h1`) |
| 4. Extended Weather & Multi-Model Suite | Complete & Executed | 100% | `ridge`, `ridge_hist_gb` (Ridge + residual HistGB), `hist_gb`, `random_forest`, `mlp` across core & 21-field extended weather |
| 5. Rolling-Origin Validation Folds | Complete & Executed | 100% | 8 chronological folds (`2016`–`2023_2024`, 2,307 pooled paired days) in `reports/experiments/karnataka_weather/rolling/` |
| 6. Multi-Horizon Forecasts (`1, 7, 14`d) | Complete & Executed | 100% | Executed across all 7 states for `energy_met_mu` and `peak_met_mw` |
| 7. Multi-State & Multi-Target Runs | Complete & Executed | 100% | All 7 states (`Karnataka`, `Rajasthan`, `Kerala`, `Uttar Pradesh`, `Assam`, `Maharashtra`, `West Bengal`) + Karnataka `peak_unmet_mw` |
| 8. Automated Tests | Verified | 100% | `python -m pytest -q`: `19 passed in 49.40s`, 0 warnings (incl. `test_server.py`) |
| 9. Interactive Web UI (`src/tempest_forecast/web/` + `server.py`) | Complete | 100% | All 8 pages (`index`, `overview`, `models`, `forecast`, `rolling`, `data`, `protocol`, `export`) wired to live `/api/*` endpoints & SVG charts preserving the Evening Rose template |

**Completion Status:**
- **Overall Project Completion:** **100%** (every modeling, pipeline, API, UI, and test component implemented; live browser rendering was not run in Chrome here because Chrome remote debugging was unavailable, while all HTTP endpoints, static assets, and JS syntax passed automated checks).

---

## Key Empirical Results on Real Data (2022–April 2024 Benchmark)

All benchmarks below compare `weather_delay_0` (21-field extended weather + derived features) against matched `load_only` Ridge on identical fitting and scoring dates:

### Daily Energy Met (`energy_met_mu`)

| State | Horizon | Load-only Ridge MAE | Weather Delay 0 Ridge MAE | Best Weather Model | Best MAE | Improvement vs Load-only Ridge |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| Karnataka | 1d | 6.704 | 6.161 (+8.10%) | `ridge_hist_gb` | 6.057 | +9.66% |
| Karnataka | 7d | 18.609 | 16.955 (+8.89%) | `ridge_hist_gb` | 16.514 | +11.26% |
| Karnataka | 14d | 23.533 | 21.610 (+8.17%) | `ridge` | 21.610 | +8.17% |
| Rajasthan | 1d | 7.744 | 6.668 (+13.89%) | `ridge_hist_gb` | 6.576 | +15.08% |
| Rajasthan | 7d | 23.841 | 22.575 (+5.31%) | `ridge_hist_gb` | 21.522 | +9.73% |
| Rajasthan | 14d | 29.205 | 28.623 (+1.99%) | `ridge_hist_gb` | 26.625 | +8.83% |
| Kerala | 1d | 1.654 | 1.454 (+12.09%) | `ridge` | 1.454 | +12.09% |
| Kerala | 7d | 3.712 | 3.349 (+9.77%) | `ridge` | 3.349 | +9.77% |
| Kerala | 14d | 4.381 | 3.696 (+15.64%) | `ridge` | 3.696 | +15.64% |
| Uttar Pradesh | 1d | 13.263 | 11.158 (+15.87%) | `ridge_hist_gb` | 11.038 | +16.78% |
| Uttar Pradesh | 7d | 34.745 | 34.487 (+0.74%) | `ridge_hist_gb` | 33.301 | +4.15% |
| Uttar Pradesh | 14d | 40.580 | 40.796 (-0.53%) | `ridge_hist_gb` | 38.656 | +4.74% |
| Assam | 1d | 1.393 | 1.177 (+15.49%) | `ridge_hist_gb` | 1.159 | +16.76% |
| Assam | 7d | 2.867 | 2.609 (+8.97%) | `ridge_hist_gb` | 2.571 | +10.32% |
| Assam | 14d | 3.129 | 2.747 (+12.22%) | `ridge_hist_gb` | 2.632 | +15.90% |
| Maharashtra | 1d | 9.447 | 8.656 (+8.36%) | `ridge` | 8.656 | +8.36% |
| Maharashtra | 7d | 28.083 | 26.160 (+6.85%) | `ridge` | 26.160 | +6.85% |
| Maharashtra | 14d | 38.018 | 33.669 (+11.44%) | `ridge_hist_gb` | 31.216 | +17.89% |
| West Bengal | 1d | 5.667 | 4.949 (+12.67%) | `ridge` | 4.949 | +12.67% |
| West Bengal | 7d | 13.834 | 13.765 (+0.50%) | `ridge_hist_gb` | 13.670 | +1.19% |
| West Bengal | 14d | 15.560 | 14.472 (+6.99%) | `ridge_hist_gb` | 14.417 | +7.34% |

### Peak Met (`peak_met_mw`)

| State | Horizon | Load-only Ridge MAE | Weather Delay 0 Ridge MAE | Best Weather Model | Best MAE | Improvement vs Load-only Ridge |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| Karnataka | 1d | 456.442 | 426.667 (+6.52%) | `ridge_hist_gb` | 415.134 | +9.05% |
| Karnataka | 7d | 1102.201 | 1028.695 (+6.67%) | `ridge` | 1028.695 | +6.67% |
| Karnataka | 14d | 1323.110 | 1258.764 (+4.86%) | `mlp` | 1254.209 | +5.21% |
| Rajasthan | 1d | 443.032 | 388.568 (+12.29%) | `ridge_hist_gb` | 379.291 | +14.39% |
| Rajasthan | 7d | 1202.908 | 1151.711 (+4.26%) | `ridge_hist_gb` | 1119.441 | +6.94% |
| Rajasthan | 14d | 1514.847 | 1494.231 (+1.36%) | `ridge_hist_gb` | 1340.126 | +11.53% |
| Kerala | 1d | 112.082 | 105.781 (+5.62%) | `ridge` | 105.781 | +5.62% |
| Kerala | 7d | 190.488 | 180.004 (+5.50%) | `ridge_hist_gb` | 176.797 | +7.19% |
| Kerala | 14d | 213.687 | 200.352 (+6.24%) | `ridge` | 200.352 | +6.24% |
| Uttar Pradesh | 1d | 673.347 | 609.607 (+9.47%) | `ridge_hist_gb` | 604.755 | +10.19% |
| Uttar Pradesh | 7d | 1437.785 | 1414.962 (+1.59%) | `ridge_hist_gb` | 1394.977 | +2.98% |
| Uttar Pradesh | 14d | 1711.298 | 1686.207 (+1.47%) | `ridge_hist_gb` | 1545.185 | +9.71% |
| Assam | 1d | 72.760 | 67.725 (+6.92%) | `ridge` | 67.725 | +6.92% |
| Assam | 7d | 121.628 | 116.495 (+4.22%) | `ridge_hist_gb` | 116.311 | +4.37% |
| Assam | 14d | 129.605 | 119.653 (+7.68%) | `ridge_hist_gb` | 115.907 | +10.57% |
| Maharashtra | 1d | 552.001 | 507.427 (+8.08%) | `ridge_hist_gb` | 505.712 | +8.39% |
| Maharashtra | 7d | 1265.931 | 1165.024 (+7.97%) | `ridge` | 1165.024 | +7.97% |
| Maharashtra | 14d | 1701.000 | 1501.007 (+11.76%) | `ridge` | 1501.007 | +11.76% |
| West Bengal | 1d | 298.194 | 267.803 (+10.19%) | `ridge` | 267.803 | +10.19% |
| West Bengal | 7d | 572.403 | 565.570 (+1.19%) | `ridge` | 565.570 | +1.19% |
| West Bengal | 14d | 635.386 | 600.878 (+5.43%) | `ridge` | 600.878 | +5.43% |

### Karnataka 8-Fold Rolling-Origin Summary (`h=1`, `energy_met_mu`, 2,307 pooled paired days)
- `load_only` `ridge`: pooled MAE `5.512` (fold mean `5.426 ± 0.759`)
- `weather_delay_0` `ridge`: pooled MAE `5.301` (fold mean `5.216 ± 0.729`)
- `weather_delay_0` `ridge_hist_gb`: pooled MAE **`5.266`** (fold mean **`5.202 ± 0.705`**)
- Pure standalone tree models (`hist_gb` `7.252`, `random_forest` `7.495`) underperform due to inability to extrapolate upward demand trends beyond training maxima; linear trend + residual gradient boosting (`ridge_hist_gb`) resolves this and achieves the lowest overall error.

---

## Interactive Web UI (`src/tempest_forecast/web/` & `src/tempest_forecast/server.py`)
- Start locally via `python -m tempest_forecast.server` (or `tempest-ui` script) at `http://127.0.0.1:8765/`.
- Wired modules A–G (`overview`, `models`, `forecast`, `rolling`, `data`, `protocol`, `export`) and `index.html` to live `/api/catalog`, `/api/overview`, `/api/models`, `/api/forecast`, `/api/rolling`, `/api/data-quality`, `/api/protocol`, `/api/export`, and `/api/run` endpoints without altering the Evening Rose visual template.
- *(Optional)* Locked Python 3.12 reproduction via `uv sync --locked --group modeling` (current runs executed on Python `3.14.0`).
