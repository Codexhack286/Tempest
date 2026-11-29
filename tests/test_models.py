import unittest

import numpy as np
import pandas as pd

from tempest_forecast.backtest import run_backtest
from tempest_forecast.evaluate import BASELINES
from tempest_forecast.models import DEFAULT_MODEL_NAMES, available_models, get_model_spec


class MultiModelTests(unittest.TestCase):
    def test_nonlinear_models_run_on_identical_paired_dates_and_beat_ridge_on_nonlinear_signal(self):
        rng = np.random.default_rng(7)
        dates = pd.date_range("2020-01-01", periods=320, freq="D")
        temp = 295.0 + 8.0 * np.sin(np.arange(320) * 2 * np.pi / 90.0) + rng.normal(0, 0.8, 320)
        # Strong nonlinear U-shaped temperature response on load (cooling + heating demand)
        load_vals = 200.0 + 1.8 * (temp - 295.0) ** 2 + rng.normal(0, 1.0, 320)
        load = pd.Series(load_vals, index=dates)
        # Lagged temperature aligned by target date (t-1 weather)
        extra = pd.DataFrame(
            {"weather_temp_prev": pd.Series(temp, index=dates).shift(1)},
            index=dates,
        )
        forecast = {
            "state": "Karnataka",
            "target": "energy_met_mu",
            "horizons_days": [1],
            "load_delay_days": 0,
            "load_lags_days": [0, 1, 7],
            "rolling_window_days": 7,
            "rolling_min_observations": 5,
        }
        splits = {
            "train_start": dates[0], "train_end": dates[179],
            "validation_start": dates[180], "validation_end": dates[249],
            "benchmark_start": dates[250], "benchmark_end": dates[-1],
        }

        predictions, report = run_backtest(
            load, forecast, splits, extra_features=extra, models=DEFAULT_MODEL_NAMES
        )
        for model in (*BASELINES, *DEFAULT_MODEL_NAMES):
            self.assertIn(model, predictions.columns)
        bench_scores = report["folds"]["benchmark"]["scores"]
        self.assertEqual(set(bench_scores), set((*BASELINES, *DEFAULT_MODEL_NAMES)))
        self.assertLess(bench_scores["hist_gb"]["mae"], bench_scores["ridge"]["mae"])
        self.assertIn(report["best_validation_model"], DEFAULT_MODEL_NAMES)

    def test_clip_non_negative_prevents_negative_predictions(self):
        dates = pd.date_range("2024-01-01", periods=120, freq="D")
        load = pd.Series(np.zeros(120), index=dates)
        load.iloc[:30] = np.linspace(5.0, 0.0, 30)
        forecast = {
            "state": "Karnataka",
            "target": "peak_unmet_mw",
            "horizons_days": [1],
            "load_delay_days": 0,
            "load_lags_days": [0, 1, 7],
            "rolling_window_days": 7,
            "rolling_min_observations": 5,
        }
        splits = {
            "train_start": dates[0], "train_end": dates[59],
            "validation_start": dates[60], "validation_end": dates[89],
            "benchmark_start": dates[90], "benchmark_end": dates[-1],
        }
        predictions, report = run_backtest(
            load, forecast, splits, models=["ridge", "hist_gb"], clip_non_negative=True
        )
        for model in ("ridge", "hist_gb"):
            valid_preds = predictions[model].dropna()
            self.assertTrue((valid_preds >= 0.0).all())
        self.assertEqual(report["target_diagnostics"]["benchmark"]["positive_days"], 0)

    def test_unknown_model_raises_clear_error(self):
        self.assertEqual(set(available_models()), set(DEFAULT_MODEL_NAMES))
        with self.assertRaisesRegex(ValueError, "Unknown model"):
            get_model_spec("nonexistent_model")

