"""Run the chronological load-only benchmark and record forecast cutoffs."""

import argparse
import json
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn import __version__ as sklearn_version
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .evaluate import MODELS, largest_errors, paired_mask, score, summarize
from .features import build_features
from .prepare import DAILY_PATH

RIDGE_ALPHAS = (0.1, 1.0, 10.0, 100.0)
SPLITS = ("train", "validation", "benchmark")


def split_dates(config: dict) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    windows = {}
    previous_end = pd.Timestamp.min
    for name in SPLITS:
        start = pd.Timestamp(config[f"{name}_start"])
        end = pd.Timestamp(config[f"{name}_end"])
        if start > end or start <= previous_end:
            raise ValueError("Train, validation, and benchmark windows must be chronological and disjoint")
        windows[name] = (start, end)
        previous_end = end
    return windows


def available_labels(rows: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    return rows.loc[rows.index <= cutoff]


def fit_ridge(train: pd.DataFrame, columns: list[str], alpha: float):
    model = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    return model.fit(train[columns], train["actual"])


def predict_fold(model, fold: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    predictions = fold[
        [
            "issue_date", "load_cutoff_date", "actual",
            "persistence", "persistence_source_date",
            "same_weekday", "same_weekday_source_date",
        ]
    ].copy()
    complete = fold[columns].notna().all(axis=1)
    predictions["ridge"] = np.nan
    if complete.any():
        predictions.loc[complete, "ridge"] = model.predict(fold.loc[complete, columns])
    predictions["paired"] = paired_mask(predictions)
    return predictions


def run_backtest(
    load: pd.Series, forecast: dict, splits: dict,
    *, extra_features: pd.DataFrame | None = None,
    eligible_dates: pd.Series | None = None,
) -> tuple[pd.DataFrame, dict]:
    (horizon,) = forecast["horizons_days"]
    delay = forecast["load_delay_days"]
    frame, columns = build_features(
        load,
        horizon=horizon,
        delay=delay,
        lags=forecast["load_lags_days"],
        rolling_window=forecast["rolling_window_days"],
        rolling_min=forecast["rolling_min_observations"],
    )
    if extra_features is not None:
        if set(extra_features.columns) & set(frame.columns):
            raise ValueError("Extra feature names overlap existing columns")
        frame = frame.join(extra_features)
        columns = columns + list(extra_features.columns)
    if eligible_dates is not None:
        eligible = eligible_dates.reindex(frame.index, fill_value=False)
        frame.loc[~eligible, columns] = np.nan
    windows = split_dates(splits)
    if frame.index[0] > windows["train"][0] or frame.index[-1] < windows["benchmark"][1]:
        raise ValueError("Prepared calendar does not cover the configured target windows")
    train, validation, benchmark = (frame.loc[start:end] for start, end in windows.values())
    validation_cutoff = validation["load_cutoff_date"].iloc[0]
    benchmark_cutoff = benchmark["load_cutoff_date"].iloc[0]
    train_rows = available_labels(train, validation_cutoff).dropna(subset=["actual", *columns])
    tuning_rows = available_labels(validation, benchmark_cutoff).dropna(
        subset=["actual", *MODELS[:2], *columns]
    )
    if train_rows.empty or tuning_rows.empty:
        raise ValueError("No usable labels for Ridge training or validation before the forecast cutoff")

    candidates = {}
    models = {}
    for alpha in RIDGE_ALPHAS:
        model = fit_ridge(train_rows, columns, alpha)
        values = pd.Series(model.predict(tuning_rows[columns]), index=tuning_rows.index)
        candidates[alpha] = score(tuning_rows["actual"], values)["mae"]
        models[alpha] = model
    best_alpha = min(candidates, key=candidates.__getitem__)
    validation_predictions = predict_fold(models[best_alpha], validation, columns)

    benchmark_train = available_labels(pd.concat([train, validation]), benchmark_cutoff)
    benchmark_train = benchmark_train.dropna(subset=["actual", *columns])
    benchmark_model = fit_ridge(benchmark_train, columns, best_alpha)
    benchmark_predictions = predict_fold(benchmark_model, benchmark, columns)

    folds = {}
    for name, predictions, fitting_rows in [
        ("validation", validation_predictions, train_rows),
        ("benchmark", benchmark_predictions, benchmark_train),
    ]:
        metrics = summarize(predictions)
        if not metrics["paired_days"]:
            raise ValueError(f"No paired predictions in the {name} window")
        folds[name] = {
            "first_issue_date": predictions["issue_date"].iloc[0].date().isoformat(),
            "label_cutoff_date": predictions["load_cutoff_date"].iloc[0].date().isoformat(),
            "latest_fit_target_date": fitting_rows.index[-1].date().isoformat(),
            "fit_days": len(fitting_rows),
            **metrics,
            "by_target_year": {
                str(year): summarize(group)
                for year, group in predictions.groupby(predictions.index.year)
            },
        }

    predictions = pd.concat(
        [validation_predictions.assign(split="validation"), benchmark_predictions.assign(split="benchmark")]
    )
    return predictions, {
        "state": forecast["state"],
        "target": forecast["target"],
        "horizon_days": horizon,
        "load_delay_days": delay,
        "availability_assumption": "Forecast issued at end of day. Load and labels become available after the configured load delay.",
        "protocol": "Historical backtest with a frozen fitted model in each fold and observed load updated at issue time.",
        "ridge_feature_columns": columns,
        "rolling_window_days": forecast["rolling_window_days"],
        "rolling_min_observations": forecast["rolling_min_observations"],
        "ridge_alpha": best_alpha,
        "selection": {
            "metric": "validation paired MAE",
            "latest_target_date": tuning_rows.index[-1].date().isoformat(),
            "paired_days": len(tuning_rows),
            "candidate_mae": candidates,
        },
        "versions": {"numpy": np.__version__, "pandas": pd.__version__, "scikit_learn": sklearn_version},
        "folds": folds,
        "largest_validation_ridge_errors": largest_errors(validation_predictions),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--input", type=Path, default=DAILY_PATH)
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    args = parser.parse_args()
    try:
        config = tomllib.loads(args.config.read_text(encoding="utf-8"))
        forecast = config["forecast"]
        daily = pd.read_csv(args.input, parse_dates=["date"])
        load = daily.loc[daily["state"] == forecast["state"]].set_index("date")[forecast["target"]]
        if not pd.api.types.is_numeric_dtype(load) or not np.isfinite(load.dropna()).all():
            raise ValueError("Prepared load must be numeric and finite where present")
        predictions, metrics = run_backtest(load, forecast, config["splits"])
        name = f"{args.config.stem}_load_only"
        predictions_path = args.output_dir / "predictions" / f"{name}.csv"
        metrics_path = args.output_dir / "metrics" / f"{name}.json"
        predictions_path.parent.mkdir(parents=True, exist_ok=True)
        metrics_path.parent.mkdir(parents=True, exist_ok=True)
        predictions.to_csv(predictions_path, date_format="%Y-%m-%d")
        metrics_path.write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Backtest failed: {error}\n")
    print(f"Wrote {predictions_path} and {metrics_path}")


if __name__ == "__main__":
    main()
