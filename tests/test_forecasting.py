import unittest

import numpy as np
import pandas as pd

from tempest_forecast.backtest import run_backtest
from tempest_forecast.evaluate import MODELS
from tempest_forecast.features import build_features


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.load = pd.Series(
            np.arange(1, 23, dtype=float),
            index=pd.date_range("2024-01-01", periods=22),
        )
        self.settings = dict(horizon=1, delay=0, lags=[0, 1, 7], rolling_window=7, rolling_min=5)

    def test_calendar_lags_and_baselines_across_a_gap(self):
        self.load.loc["2024-01-08"] = np.nan
        self.load.loc["2024-01-14"] = np.nan
        features, _ = build_features(self.load, **self.settings)
        row = features.loc["2024-01-15"]
        self.assertEqual(row["issue_date"], pd.Timestamp("2024-01-14"))
        self.assertTrue(pd.isna(row["load_lag_0"]))
        self.assertEqual(row["load_lag_1"], 13)
        self.assertEqual(row["load_lag_7"], 7)
        self.assertEqual(row["load_rolling_mean"], 11)
        self.assertEqual(row["persistence_source_date"], pd.Timestamp("2024-01-13"))
        self.assertEqual(row["same_weekday_source_date"], pd.Timestamp("2024-01-01"))
        self.assertEqual(row["same_weekday"], 1)

    def test_features_ignore_values_after_the_issue_lookback_cutoff(self):
        settings = self.settings | {"horizon": 7, "delay": 1}
        original, _ = build_features(self.load, **settings)
        target = pd.Timestamp("2024-01-22")
        cutoff = pd.Timestamp("2024-01-14")
        self.load.loc[self.load.index > cutoff] = 999
        changed, _ = build_features(self.load, **settings)
        pd.testing.assert_series_equal(
            original.loc[target].drop("actual"), changed.loc[target].drop("actual")
        )
        row = changed.loc[target]
        self.assertEqual(row["issue_date"], pd.Timestamp("2024-01-15"))
        self.assertEqual(row["load_cutoff_date"], cutoff)
        self.assertEqual(row["load_lag_0"], 14)
        self.assertEqual(row["same_weekday_source_date"], pd.Timestamp("2024-01-08"))

    def test_rejects_a_calendar_with_an_absent_day(self):
        with self.assertRaisesRegex(ValueError, "one row per calendar day"):
            build_features(self.load.drop(pd.Timestamp("2024-01-08")), **self.settings)


class BacktestTests(unittest.TestCase):
    def test_cutoffs_and_metrics_exclude_future_labels_and_unpaired_dates(self):
        dates = pd.date_range("2024-01-01", periods=100)
        load = pd.Series(np.arange(100, dtype=float) + 10, index=dates)
        forecast = {
            "state": "Karnataka",
            "target": "energy_met_mu",
            "horizons_days": [1],
            "load_delay_days": 3,
            "load_lags_days": [0, 1, 7],
            "rolling_window_days": 7,
            "rolling_min_observations": 5,
        }
        splits = {
            "train_start": dates[0], "train_end": dates[39],
            "validation_start": dates[40], "validation_end": dates[69],
            "benchmark_start": dates[70], "benchmark_end": dates[99],
        }
        load.loc[dates[80]] = np.nan
        predictions, metrics = run_backtest(load, forecast, splits)
        benchmark = metrics["folds"]["benchmark"]
        self.assertEqual(metrics["folds"]["validation"]["latest_fit_target_date"], dates[36].date().isoformat())
        self.assertEqual(metrics["selection"]["latest_target_date"], dates[66].date().isoformat())
        self.assertEqual(benchmark["latest_fit_target_date"], dates[66].date().isoformat())
        self.assertFalse(predictions.loc[dates[80], "paired"])
        self.assertFalse(predictions.loc[dates[84], "paired"])
        self.assertTrue(pd.notna(predictions.loc[dates[84], "persistence"]))
        paired = predictions.loc[(predictions["split"] == "benchmark") & predictions["paired"]]
        self.assertEqual(benchmark["paired_days"], len(paired))
        for model in MODELS:
            expected = (paired[model] - paired["actual"]).abs().mean()
            self.assertAlmostEqual(benchmark["scores"][model]["mae"], expected)

        changed = load.copy()
        changed.loc[dates[67]:] = 100_000
        new_predictions, new_metrics = run_backtest(changed, forecast, splits)
        self.assertEqual(new_metrics["selection"], metrics["selection"])
        self.assertAlmostEqual(
            new_predictions.loc[dates[70], "ridge"], predictions.loc[dates[70], "ridge"]
        )
