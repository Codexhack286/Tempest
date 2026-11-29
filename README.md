# Tempest

Tempest benchmarks weather-aware electricity forecasting for Indian states. The first modeling milestone is next-day energy met in Karnataka, measured in million units per day (MU/day).

## Run the data audit

Extract the archive directly into your `tempest` directory. Run these commands from that directory with Python 3.12 and [uv](https://docs.astral.sh/uv/) available.

```sh
uv sync --locked
uv run --locked tempest-audit --output reports/audit/karnataka.json
uv run --locked pytest -q tests/test_audit.py tests/test_prepare.py
```

## Run the load-only prototype

```sh
uv sync --locked --group modeling
uv run --locked --group modeling python -m tempest_forecast.prepare
uv run --locked --group modeling python -m tempest_forecast.backtest
uv run --locked --group modeling pytest -q
```

The audit and preparation also run with Python 3.12 alone. In PowerShell, run these commands from the project root.

```powershell
$env:PYTHONPATH = 'src'
python -m tempest_forecast.audit --output reports/audit/karnataka.json
python -m tempest_forecast.prepare
```

## Repository layout

| Path | Purpose |
| --- | --- |
| `configs/karnataka.toml` | Input files, state selection, first forecast settings, and target-date windows |
| `configs/karnataka_full.toml` | Multi-horizon (`1, 7, 14`d) and multi-model configuration for Karnataka |
| `configs/all_states.toml` | Multi-state configuration covering 7 states with weather CSV mappings |
| `src/tempest_forecast/audit.py` | CSV schema, coverage, calendar gaps, conflicting duplicates, and value checks |
| `src/tempest_forecast/prepare.py` | State-day calendar and per-metric duplicate resolution |
| `src/tempest_forecast/features.py` | Issue dates, load cutoffs, baseline source dates, and Ridge features |
| `src/tempest_forecast/models.py` | Model registry (`ridge`, `ridge_hist_gb`, `hist_gb`, `random_forest`, `mlp`) and validation tuning |
| `src/tempest_forecast/weather.py` | Core (temperature/dewpoint) and extended (21-field) weather feature builders |
| `src/tempest_forecast/backtest.py` | Chronological, rolling-origin, and multi-horizon backtests with fold-specific fitting |
| `src/tempest_forecast/evaluate.py` | Paired MAE, RMSE, sMAPE, and largest validation errors |
| `src/tempest_forecast/experiment.py` | Matched load-only vs delayed weather comparisons, block bootstrap uncertainty, and plots |
| `src/tempest_forecast/server.py` | Stdlib HTTP server and `/api/*` backend for the web UI |
| `src/tempest_forecast/web/` | Interactive web dashboard HTML pages and `static/{css,js,fonts}/` assets |
| `docs/` | Project documentation (`progression.md`, `ui-specifications.md`, `ui-handoff.md`) |
| `data/raw/` | Original input files, preserved byte for byte |
| `data/processed/electricity_daily.csv` | Complete daily calendar for the configured states, with one status column per electricity metric |
| `reports/audit/karnataka.json` | Audit report for the bundled CSVs (`all_states.json` covers all 7 weather-equipped states) |
| `reports/predictions/karnataka_load_only.csv` | Validation and benchmark predictions, actuals, source dates, and paired-score eligibility |
| `reports/metrics/karnataka_load_only.json` | Model selection, coverage, labels used for fitting, paired scores, and errors by year |
| `reports/experiments/` | Per-state, multi-horizon, and rolling weather experiment predictions, metrics, uncertainty, and figures |
| `tests/` | Tests for raw data quality, preparation, lags, cutoffs, nonlinear models, rolling folds, and multi-horizon CLI |

The starter archive includes the raw files and the audit report. Git ignores data and generated reports. Run `git init -b main` after extraction if this directory needs a new local Git repository.

## Dataset provenance

The four CSVs are the project inputs from the Hunt and Bloomfield (2025) [Zenodo release](https://zenodo.org/records/14983362), using the filenames and coverage in the supplied files. The three electricity tables cover 1 January 2013 through 28 April 2024 and include national totals and other non-state entities. The audit profiles Karnataka, Rajasthan, Kerala, Uttar Pradesh, and Assam. The Karnataka weather file covers 1 January 1979 through 27 April 2024.

| Raw file | SHA-256 |
| --- | --- |
| `corrected_daily_energy_met_MU.csv` | `b74c61845a35968a6bceaa9456ee682c71719081552dac6893609980a8e9fe46` |
| `corrected_peak_met_MW.csv` | `d2e46e45501d0a77cc13acac42cdd141ada4a8bbadae024897f999ea3d1b44ec` |
| `peak_unmet_MW.csv` | `f134074329a7a3fcda973fe9bb18b02f6d8b6503b1f4ee404ccfe33899dfe3a4` |
| `Karnataka.csv` | `17af215383b8026252446eabee5f3ad1fbbb96ee8a50c54b8ccb34c4a0f877f2` |

Each electricity CSV contains 3,955 rows, 3,900 unique dates, 55 duplicate dates, and 236 missing calendar dates. Karnataka has six conflicting dates in each regression target. The weather file has 16,554 consecutive dates and 21 weather fields. The audit records conflicting dates when a field has multiple distinct numeric values for the same day. Blank values are counted separately.

## Benchmark protocol

Preparation marks an agreeing duplicate `duplicate_resolved` when it yields one distinct observed value. It leaves `conflict`, `missing_date`, and `missing_value` as blank values. A single recorded value is `observed`. The processed table retains reported zeros and negative numbers for review.

The prototype assumes daily electricity records are available at the end of their observation day. For issue day `t` and zero load delay, Ridge uses load on `t`, `t-1`, `t-7`, and `t-28`, plus a trailing seven-day mean ending on `t` with at least five observed values. It also uses the target weekday and cyclic annual features. A configured load delay moves the historical cutoff back for features, baselines, and labels used in model fitting and selection.

Persistence uses the latest available observation. Same-weekday persistence uses the latest available observation matching the target weekday. Ridge is trained with a scaler fitted on the same training rows. Its penalty is selected by paired validation MAE from 0.1, 1, 10, and 100 using only validation outcomes available by the first benchmark issue. The chosen model is refitted on eligible training and validation rows and held fixed across the benchmark while load inputs update daily.

Scores use the intersection of observed targets and all three predictions. A date with incomplete Ridge load features can still have baseline predictions in the CSV. The report lists each model's scorable dates and the shared score counts. The sMAPE contribution is zero when both the actual and prediction are zero.

| Model | Validation MAE | Validation RMSE | Benchmark MAE | Benchmark RMSE |
| --- | ---: | ---: | ---: | ---: |
| Persistence | 7.06 | 9.29 | 9.07 | 11.79 |
| Same-weekday persistence | 13.59 | 17.74 | 16.84 | 22.48 |
| Ridge | 5.03 | 6.71 | 6.61 | 8.58 |

Errors are in MU/day. Validation compares 524 of 668 observed dates in 2020–2021. The historical benchmark compares 825 of 844 observed dates in 2022–April 2024. These results assume the configured load availability and use historical corrected records.

## Weather experiments

Run the matched comparison with historical temperature and dewpoint features.

```sh
uv run --locked --group modeling python -m tempest_forecast.experiment
```

The runner compares load-only Ridge with weather delays of zero, one, and two days. All four variants share fitting and scoring dates, including a common weather-availability mask across delays. Each selects its Ridge penalty using validation MAE. Raw temperature values stay in source units. Features include daily minimum, mean and maximum temperature, mean dewpoint, temperature range, temperature/dewpoint difference, and trailing seven-day temperature and dewpoint means with at least five observations.

Outputs are in `reports/experiments/karnataka_weather/`. The generated `results.md` gives the comparison and uncertainty intervals, `comparison.csv` contains seasonal and high-load subsets, and `protocol.json` records source hashes and assumptions. Predictions retain issue dates and load/weather cutoffs. The high-load threshold is the 90th percentile of training targets. Uncertainty uses 2,000 resamples of 28-calendar-day blocks with seed 42.

The first weather run gives benchmark MAE of 6.336 MU/day at zero delay against 6.616 for matched load-only Ridge, a 4.22% reduction across 824 dates. One- and two-day delays give MAE of 6.490 and 6.496 respectively. These retrospective comparisons assume weather availability as specified and use historical corrected electricity records.

Package installation in the current session is blocked by DNS. The experiments were executed using the existing Python 3.12 environment in `../MetaQuery/.venv/`, with NumPy 2.5.2, pandas 2.3.3, scikit-learn 1.9.0, and Matplotlib 3.11.1. Exact locked-environment reproduction remains pending.

The next experiments (nonlinear model comparisons, 8-fold rolling-origin backtests, direct 7- and 14-day horizons, 21-field extended weather features, `peak_met_mw`, and 7-state runs covering Karnataka, Rajasthan, Kerala, Uttar Pradesh, Assam, Maharashtra, and West Bengal) have been implemented and executed; see [docs/progression.md](docs/progression.md) for the full 7-state benchmark summary.

```powershell
# Multi-horizon, multi-model, and extended weather across states/targets
python -m tempest_forecast.experiment --config configs/all_states.toml --state Rajasthan --target energy_met_mu --weather-features extended
python -m tempest_forecast.experiment --config configs/karnataka.toml --models ridge,ridge_hist_gb,hist_gb,random_forest,mlp --rolling

# Launch the interactive web UI (serves http://127.0.0.1:8765/)
python -m tempest_forecast.server
```
