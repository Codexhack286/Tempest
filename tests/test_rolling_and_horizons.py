import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from tempest_forecast import audit, backtest, experiment, prepare
from tempest_forecast.backtest import (
    generate_rolling_folds,
    run_multi_horizon_backtest,
    run_rolling_backtest,
)
from tempest_forecast.weather import WEATHER_COLUMNS, read_weather, weather_features


class RollingAndHorizonTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.date_range("2018-01-01", "2023-12-31", freq="D")
        t = np.arange(len(self.dates), dtype=float)
        self.load = pd.Series(220.0 + 20.0 * np.sin(t * 2 * np.pi / 365.25) + 0.01 * t, index=self.dates)
        self.forecast = {
            "state": "Karnataka",
            "target": "energy_met_mu",
            "horizons_days": [1],
            "load_delay_days": 0,
            "load_lags_days": [0, 1, 7, 28],
            "rolling_window_days": 7,
            "rolling_min_observations": 5,
        }

    def test_rolling_folds_generation_and_leakage_isolation(self):
        folds = generate_rolling_folds(
            "2018-01-01", "2023-12-31", min_train_years=2, val_years=1, test_years=1
        )
        self.assertEqual([f["fold_id"] for f in folds], ["2021", "2022", "2023"])

        splits = {"train_start": "2018-01-01", "benchmark_end": "2023-12-31"}
        preds, report = run_rolling_backtest(
            self.load, self.forecast, splits, models=["ridge", "hist_gb"], min_train_years=2
        )
        self.assertEqual(report["fold_count"], 3)
        self.assertIn("pooled_benchmark", report)
        self.assertIn("across_folds_benchmark", report)

        # Mutate labels strictly after fold 1's benchmark window -> fold 1 benchmark must be identical
        mutated = self.load.copy()
        mutated.loc["2022-01-01":] = 99999.0
        preds_mutated, _ = run_rolling_backtest(
            mutated, self.forecast, splits, models=["ridge", "hist_gb"], min_train_years=2
        )
        fold1_orig = preds.loc[(preds["fold_id"] == "2021") & (preds["split"] == "benchmark"), "ridge"]
        fold1_mut = preds_mutated.loc[
            (preds_mutated["fold_id"] == "2021") & (preds_mutated["split"] == "benchmark"), "ridge"
        ]
        pd.testing.assert_series_equal(fold1_orig, fold1_mut)

    def test_multi_horizon_forecasts_enforce_horizon_cutoffs(self):
        splits = {
            "train_start": "2018-01-01", "train_end": "2021-12-31",
            "validation_start": "2022-01-01", "validation_end": "2022-12-31",
            "benchmark_start": "2023-01-01", "benchmark_end": "2023-12-31",
        }
        preds_by_h, report = run_multi_horizon_backtest(
            self.load, self.forecast, splits, horizons=[1, 7, 14], models=["ridge", "random_forest"]
        )
        self.assertEqual(set(preds_by_h), {1, 7, 14})
        self.assertEqual(report["horizons_days"], [1, 7, 14])
        for h in (1, 7, 14):
            bench = preds_by_h[h].loc[preds_by_h[h]["split"] == "benchmark"]
            first_target = bench.index[0]
            self.assertEqual(bench.loc[first_target, "issue_date"], first_target - pd.Timedelta(days=h))
            self.assertEqual(bench.loc[first_target, "load_cutoff_date"], first_target - pd.Timedelta(days=h))


class ExtendedWeatherAndCLITests(unittest.TestCase):
    def test_extended_weather_features_and_end_to_end_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "raw").mkdir()
            (root / "configs").mkdir()
            dates = pd.date_range("2018-01-01", "2022-12-31", freq="D")
            t = np.arange(len(dates), dtype=float)
            ka_energy = 200.0 + 15.0 * np.sin(t * 2 * np.pi / 365.25)
            rj_peak = 12000.0 + 500.0 * np.cos(t * 2 * np.pi / 365.25)

            energy_df = pd.DataFrame({
                "Date": dates.strftime("%Y-%m-%d"),
                "Karnataka": ka_energy,
                "Rajasthan": ka_energy * 1.1,
            })
            peak_df = pd.DataFrame({
                "Date": dates.strftime("%Y-%m-%d"),
                "Karnataka": rj_peak * 0.9,
                "Rajasthan": rj_peak,
            })
            shortfall_df = pd.DataFrame({
                "Date": dates.strftime("%Y-%m-%d"),
                "Karnataka": np.zeros(len(dates)),
                "Rajasthan": np.maximum(0.0, 50.0 * np.sin(t * 2 * np.pi / 180.0)),
            })
            weather_df = pd.DataFrame({
                "date": dates.strftime("%Y-%m-%d"),
                "2m_temperature_min": 290.0 + np.sin(t / 30.0),
                "2m_temperature_mean": 295.0 + np.sin(t / 30.0),
                "2m_temperature_max": 301.0 + np.sin(t / 30.0),
                "2m_dewpoint_temperature_mean": 286.0 + np.cos(t / 30.0),
                "utci_mean": 298.0 + 2.0 * np.sin(t / 30.0),
                "total_precipitation_sum": np.abs(np.sin(t / 10.0)),
            })

            energy_df.to_csv(root / "raw" / "energy.csv", index=False)
            peak_df.to_csv(root / "raw" / "peak.csv", index=False)
            shortfall_df.to_csv(root / "raw" / "shortfall.csv", index=False)
            weather_df.to_csv(root / "raw" / "Rajasthan.csv", index=False)

            cfg_path = root / "configs" / "test.toml"
            cfg_path.write_text(
                '[data]\nraw_dir = "raw"\nstates = ["Karnataka", "Rajasthan"]\n'
                'energy_file = "energy.csv"\npeak_file = "peak.csv"\n'
                'shortfall_file = "shortfall.csv"\nweather_file = "Rajasthan.csv"\n'
                '[forecast]\nstate = "Rajasthan"\ntarget = "peak_met_mw"\n'
                'horizons_days = [1]\nload_lags_days = [0, 1, 7]\n'
                'rolling_window_days = 7\nrolling_min_observations = 5\n'
                'load_delay_days = 0\nweather_delay_days = 0\n'
                '[splits]\ntrain_start = 2018-01-01\ntrain_end = 2020-12-31\n'
                'validation_start = 2021-01-01\nvalidation_end = 2021-12-31\n'
                'benchmark_start = 2022-01-01\nbenchmark_end = 2022-12-31\n',
                encoding="utf-8",
            )

            # Extended weather reader includes UTCI + precipitation
            w_all = read_weather(root / "raw" / "Rajasthan.csv", columns="all")
            self.assertIn("utci_mean", w_all.columns)
            ext_feats, _ = weather_features(w_all, dates, horizon=1, delay=0, feature_set="extended")
            self.assertIn("weather_utci_mean", ext_feats.columns)
            self.assertIn("weather_utci_mean_7d", ext_feats.columns)
            core_feats, _ = weather_features(w_all[WEATHER_COLUMNS], dates, horizon=1, delay=0, feature_set="core")
            self.assertEqual(len(core_feats.columns), 8)

            # Run CLI pipeline end-to-end: audit -> prepare -> backtest (multi-horizon + models) -> experiment
            audit_out = root / "reports" / "audit.json"
            daily_out = root / "processed" / "daily.csv"
            with patch.object(sys, "argv", ["audit", "--config", str(cfg_path), "--output", str(audit_out)]):
                audit.main()
            self.assertTrue(audit_out.exists())

            with patch.object(sys, "argv", ["prepare", "--config", str(cfg_path), "--output", str(daily_out)]):
                prepare.main()
            self.assertTrue(daily_out.exists())

            reports_dir = root / "reports"
            with patch.object(
                sys,
                "argv",
                [
                    "backtest",
                    "--config", str(cfg_path),
                    "--input", str(daily_out),
                    "--output-dir", str(reports_dir),
                    "--horizons", "1,7",
                    "--models", "ridge,hist_gb",
                ],
            ):
                backtest.main()
            mh_json = reports_dir / "metrics" / "test_load_only_multi_horizon.json"
            self.assertTrue(mh_json.exists())
            mh_data = json.loads(mh_json.read_text(encoding="utf-8"))
            self.assertEqual(mh_data["horizons_days"], [1, 7])
            self.assertEqual(mh_data["models"], ["ridge", "hist_gb"])

            exp_dir = root / "reports" / "experiments"
            with patch.object(
                sys,
                "argv",
                [
                    "experiment",
                    "--config", str(cfg_path),
                    "--input", str(daily_out),
                    "--output-dir", str(exp_dir),
                    "--models", "ridge,hist_gb",
                    "--weather-features", "extended",
                ],
            ):
                experiment.main()
            out_folder = exp_dir / "rajasthan_peak_met_mw_extended_weather"
            self.assertTrue((out_folder / "comparison.csv").exists())
            self.assertTrue((out_folder / "uncertainty.json").exists())
            self.assertTrue((out_folder / "results.md").exists())
            self.assertTrue((out_folder / "comparison.png").exists())

            with patch.object(
                sys,
                "argv",
                [
                    "experiment",
                    "--config", str(cfg_path),
                    "--input", str(daily_out),
                    "--output-dir", str(exp_dir),
                    "--models", "ridge,hist_gb",
                    "--rolling",
                    "--min-train-years", "2",
                ],
            ):
                experiment.main()
            rolling_folder = exp_dir / "test_weather" / "rolling"
            self.assertTrue((rolling_folder / "rolling_comparison.csv").exists())
            self.assertTrue((rolling_folder / "load_only_rolling_metrics.json").exists())
            self.assertTrue((rolling_folder / "weather_delay_0_rolling_metrics.json").exists())

