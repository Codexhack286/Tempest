import unittest

import numpy as np
import pandas as pd

from tempest_forecast.backtest import run_backtest
from tempest_forecast.weather import WEATHER_COLUMNS, weather_features


class WeatherTests(unittest.TestCase):
    def test_delayed_weather_cannot_use_later_values(self):
        dates = pd.date_range("2024-01-01", periods=45)
        weather = pd.DataFrame(
            {column: np.arange(45, dtype=float) + 280 for column in WEATHER_COLUMNS},
            index=dates,
        )
        for delay in (0, 1, 2):
            original, cutoffs = weather_features(weather, dates, horizon=7, delay=delay)
            target = dates[-1]
            cutoff = cutoffs.loc[target]
            changed_weather = weather.copy()
            changed_weather.loc[changed_weather.index > cutoff] = 99999
            changed, _ = weather_features(changed_weather, dates, horizon=7, delay=delay)
            pd.testing.assert_series_equal(original.loc[target], changed.loc[target])
            self.assertEqual(original.loc[target, "weather_temperature_mean"], weather.loc[cutoff, "2m_temperature_mean"])
        weather.loc[dates[20], WEATHER_COLUMNS[1]] = np.nan
        features, _ = weather_features(weather, dates, horizon=1, delay=2)
        self.assertTrue(pd.isna(features.loc[dates[23], "weather_temperature_mean"]))

    def test_missing_weather_excludes_same_training_and_scoring_dates(self):
        dates = pd.date_range("2024-01-01", periods=100)
        load = pd.Series(100 + np.sin(np.arange(100)), index=dates)
        extra = pd.DataFrame({"weather_temperature_mean": np.arange(100)}, index=dates)
        eligible = pd.Series(True, index=dates)
        eligible.loc[dates[[25, 55, 85]]] = False
        forecast = {
            "state": "Karnataka", "target": "energy_met_mu", "horizons_days": [1],
            "load_delay_days": 0, "load_lags_days": [0, 1, 7],
            "rolling_window_days": 7, "rolling_min_observations": 5,
        }
        splits = {
            "train_start": dates[0], "train_end": dates[39],
            "validation_start": dates[40], "validation_end": dates[69],
            "benchmark_start": dates[70], "benchmark_end": dates[99],
        }
        baseline, base_report = run_backtest(load, forecast, splits, eligible_dates=eligible)
        augmented, report = run_backtest(
            load, forecast, splits, extra_features=extra, eligible_dates=eligible
        )
        pd.testing.assert_series_equal(baseline["paired"], augmented["paired"])
        self.assertFalse(augmented.loc[dates[85], "paired"])
        for split in ("validation", "benchmark"):
            self.assertEqual(report["folds"][split]["fit_days"], base_report["folds"][split]["fit_days"])
