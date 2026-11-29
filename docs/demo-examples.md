# Tempest — Verified Demo Dates & Filter Combinations

Because the Hunt & Bloomfield (2025) dataset ends on **`2024-04-28`**, live forecasts on 2026 are not present in the bundled CSVs. Use the verified historical out-of-sample dates below (`2022–April 2024` benchmark) to demonstrate forecast accuracy, multi-horizon behavior, and agreement with the raw CSVs.

---

## 1. Quick-Reference Verified Examples (`Benchmark` Split, `Extended` Weather)

Every `Actual` value below matches both `data/raw/corrected_daily_energy_met_MU.csv` (or `corrected_peak_met_MW.csv`) and `data/processed/electricity_daily.csv` byte-for-byte.

### Daily Energy Met (`energy_met_mu`, in `MU/day`)

| State | Horizon | Model | Target Date | Issue & Cutoff Date | Actual (CSV) | Persistence (Error) | Load-Only Pred (Error) | Weather Delay 0 Pred (Error) | Error Reduction |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Karnataka** | 1d | `ridge_hist_gb` | `2022-05-17` | `2022-05-16` | `188.70` | `202.20` (`13.50`) | `203.70` (`15.00`) | **`189.40` (`0.70`)** | `−14.29 MU/day` |
| **Karnataka** | 7d | `ridge_hist_gb` | `2023-09-23` | `2023-09-16` | `247.10` | `254.40` (`7.30`) | `232.09` (`15.01`) | **`245.96` (`1.14`)** | `−13.88 MU/day` |
| **Karnataka** | 14d | `ridge` | `2022-07-28` | `2022-07-14` | `182.50` | `155.40` (`27.10`) | `160.88` (`21.62`) | **`182.88` (`0.38`)** | `−21.24 MU/day` |
| **Uttar Pradesh** | 1d | `ridge_hist_gb` | `2022-07-21` | `2022-07-20` | `428.10` | `465.40` (`37.30`) | `454.99` (`26.89`) | **`424.94` (`3.16`)** | `−23.74 MU/day` |
| **Rajasthan** | 1d | `ridge_hist_gb` | `2022-08-17` | `2022-08-16` | `188.40` | `206.90` (`18.50`) | `207.20` (`18.80`) | **`187.76` (`0.64`)** | `−18.17 MU/day` |
| **Assam** | 1d | `ridge_hist_gb` | `2023-04-24` | `2023-04-23` | `26.50` | `22.10` (`4.40`) | `24.21` (`2.29`) | **`26.27` (`0.23`)** | `−2.06 MU/day` |
| **Kerala** | 1d | `ridge` | `2022-02-06` | `2022-02-05` | `67.90` | `75.20` (`7.30`) | `70.63` (`2.73`) | **`68.28` (`0.38`)** | `−2.34 MU/day` |
| **Maharashtra** | 1d | `ridge` | `2022-08-12` | `2022-08-11` | `427.90` | `419.40` (`8.50`) | `412.53` (`15.37`) | **`429.93` (`2.03`)** | `−13.34 MU/day` |
| **West Bengal** | 1d | `ridge` | `2023-09-09` | `2023-09-08` | `196.90` | `189.60` (`7.30`) | `186.88` (`10.02`) | **`195.97` (`0.93`)** | `−9.09 MU/day` |

### Daily Peak Demand Met (`peak_met_mw`, in `MW`)

| State | Horizon | Model | Target Date | Issue & Cutoff Date | Actual (CSV) | Persistence (Error) | Load-Only Pred (Error) | Weather Delay 0 Pred (Error) | Error Reduction |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Karnataka** | 1d | `ridge_hist_gb` | `2022-05-17` | `2022-05-16` | `9,761.0` | `10,483.0` (`722.0`) | `10,300.7` (`539.7`) | **`9,838.7` (`77.7`)** | `−462.0 MW` |
| **Rajasthan** | 1d | `ridge_hist_gb` | `2022-07-02` | `2022-07-01` | `10,390.0` | `10,741.0` (`351.0`) | `11,593.2` (`1,203.2`) | **`10,503.7` (`113.7`)** | `−1,089.6 MW` |
| **Uttar Pradesh** | 1d | `ridge_hist_gb` | `2022-07-21` | `2022-07-20` | `23,312.0` | `25,103.0` (`1,791.0`) | `24,963.3` (`1,651.3`) | **`23,491.5` (`179.5`)** | `−1,471.7 MW` |

---

## 2. Best Website Filter Recipes for Live Demos

### Recipe A — Two-Week Window Comparison (`Forecasts` page)
- **Filters:** State = `Karnataka` · Target = `Energy met (MU/day)` · Horizon = `1 day` · Weather set = `Extended` · Model = `Ridge + HistGB` · Split = `Benchmark` · From = `2022-05-12` · To = `2022-05-24`
- **What it shows:** Across these two weeks, `Load only` (`Ridge + HistGB`) has MAE `8.62 MU/day` while `Delay 0` drops MAE by more than half to **`4.02 MU/day`**. Clicking **`2022-05-17`** on the chart opens the cutoff timeline showing `Load cutoff: 16 May 2022`, `Weather cutoff: 16 May 2022`, `Issue date: 16 May 2022`, `Target date: 17 May 2022`, Actual `188.70 MU/day`, `Load only`: `203.70`, `Delay 0`: `189.40`.

### Recipe B — 7-Day & 14-Day Multi-Horizon Proof (`Forecasts` page)
- **7-day recipe:** State = `Karnataka` · Target = `Energy met (MU/day)` · Horizon = `7 days` · Weather set = `Extended` · Model = `Ridge + HistGB` · Split = `Benchmark` · From = `2023-09-10` · To = `2023-09-30` → Click **`2023-09-23`** (`Issue date` & `Cutoffs` are `16 Sep 2023`, 7 days earlier; `Delay 0` predicts `245.96` vs Actual `247.10`).
- **14-day recipe:** State = `Karnataka` · Target = `Energy met (MU/day)` · Horizon = `14 days` · Weather set = `Extended` · Model = `Ridge` · Split = `Benchmark` · From = `2022-07-15` · To = `2022-08-05` → Click **`2022-07-28`** (`Issue date` & `Cutoffs` are `14 Jul 2022`, 14 days earlier; `Delay 0` predicts `182.88` vs Actual `182.50`).

### Recipe C — Data Quality, Conflicts & Gaps Proof (`Data quality` page)
- **Filters:** State = `Karnataka` · Target = `Energy met (MU/day)`
- **What to show:**
  - Raw calendar gaps (`2013-01-08` to `2013-03-30`, `82` days).
  - Conflicting raw dates in Karnataka energy met (`2014-04-28`, `2015-04-05`, `2016-05-26`, `2016-10-01`, `2017-04-14`, `2019-02-25`) cleanly flagged as `conflict` in `electricity_daily.csv` and excluded from training/scoring.
  - Switch Target to `Peak unmet (MW) · exploratory` to trigger the `target_diagnostics` warning (showing `0` positive validation days).

---

## 3. Verify Directly Against Raw & Processed CSVs (PowerShell)

Run this from `Tempest/` to confirm the raw CSV ground truth matches the UI and prediction files:

```powershell
python -c "
import pandas as pd
raw_e = pd.read_csv('data/raw/corrected_daily_energy_met_MU.csv')
raw_p = pd.read_csv('data/raw/corrected_peak_met_MW.csv')
proc = pd.read_csv('data/processed/electricity_daily.csv')

checks = [
    ('Karnataka', '2022-05-17', 'energy_met_mu'),
    ('Karnataka', '2023-09-23', 'energy_met_mu'),
    ('Karnataka', '2022-07-28', 'energy_met_mu'),
    ('Uttar Pradesh', '2022-07-21', 'energy_met_mu'),
    ('Rajasthan', '2022-08-17', 'energy_met_mu'),
    ('Karnataka', '2022-05-17', 'peak_met_mw'),
    ('Uttar Pradesh', '2022-07-21', 'peak_met_mw'),
]
for state, dt, target in checks:
    raw_df = raw_e if target == 'energy_met_mu' else raw_p
    r_val = raw_df.loc[raw_df['Date'] == dt, state].tolist()
    p_val = proc.loc[(proc['state'] == state) & (proc['date'] == dt), target].iloc[0]
    print(f'{state:14s} {dt} {target:13s} | raw={r_val} | processed={p_val}')
"
```

