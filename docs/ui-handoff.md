# Tempest UI — design handoff

Static HTML/CSS/JS front-end shell. No build step: open `index.html` in a browser.
Everything shown with numbers is **sample data**; wire real data from `reports/` and `data/processed/`.

## What's done
- **Design system**: `css/tokens.css` (palette from "Evening rose", type scale, spacing) and `css/site.css` (all components).
- **Background**: `js/field.js` — wind-field particles that react to the pointer, plus plum/clay gradient glows and film grain (CSS, `.atmosphere`). Lighter on app pages via `<body data-calm>`. Respects `prefers-reduced-motion`.
- **Font**: DM Sans only (`fonts/DMSans.ttf`, self-hosted). Hierarchy comes from size, weight 300 for headlines and tight tracking.
- **Pages** (`index.html` landing; `overview, models, forecast, rolling, data, protocol, export` = spec modules A–G).
  Overview and Forecasts are the most complete; the others have layout and labelled placeholders ("todo" boxes naming the exact file/field to bind).
- **Components**: sticky filter bar, selects, segmented control, toggle chips (series on/off), sortable table, stat row, notice (info/warn), tabs, empty/todo block, key-value list, cutoff timeline, SVG line chart with tooltip, mobile menu.

## Palette
rose `#DCA1A1` (accent) · clay `#996666` · plum `#8E4585` · graphite `#4A4A4A` (borders). Dark surfaces `#151013 / #1D161B / #110D10` derived from them. Chart series colours are lightened plum/clay for contrast on dark.

## Still to do (yours)
1. Load real data (CSV/JSON) and replace sample values on every page; keep units from spec §4 (MU/day, MW, %; weather in Kelvin).
2. Overview: horizon-degradation and delay-sensitivity charts (placeholders), data-driven filters; disable combinations that don't exist (core weather = Karnataka; peak_unmet = Karnataka h=1; rolling = Karnataka h=1). Disabled `<option>` pattern is in `build`-free markup: add `disabled` + "(not available)".
3. Models: interval (range) plot for `uncertainty.json`, season/yearly breakdown charts, `high_load_threshold` from `protocol.json`.
4. Forecasts: real multi-series chart, paired vs unpaired fading, signed/absolute error views, error histogram, date-click from "largest errors" table, leakage timeline bound to the selected row.
5. History (rolling): fold tabs, per-fold tables, rolling series chart.
6. Data quality: audit tables, calendar heatmap, status filter, target diagnostics (prominent warning for `peak_unmet_mw`).
7. Method: protocol key-values, SHA-256 list, feature inventory, hyperparameter candidate tables.
8. Export: wire CSV/JSON downloads; optional backend runner form + log.
9. Always show `paired_days` next to `observed_target_days` when comparing (spec §4.2).
10. Accessibility pass on your real charts (text alternatives); dark-only for now (no light theme).
11. Pages repeat the rail/header markup; move to your framework's layout/partials.

## Notes
- Not verified in browsers other than Chromium. Screenshots were checked at 1440px and 390px.
- I can't see your usage quota from here, so I kept scope to the shell and didn't pause at 75%.
