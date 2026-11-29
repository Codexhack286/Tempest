"""Run chronological, rolling-origin, and multi-horizon benchmarks."""

import argparse
import json
import tomllib
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn import __version__ as sklearn_version

from .evaluate import BASELINES, MODELS, largest_errors, paired_mask, score, summarize
from .features import build_features
from .models import (
    DEFAULT_MODEL_NAMES,
    RIDGE_ALPHAS,
    fit_estimator,
    predict_values,
    select_model,
)
from .prepare import DAILY_PATH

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
    return fit_estimator("ridge", train, columns, {"alpha": alpha})


def predict_fold(
    fitted_models: dict[str, object] | object,
    fold: pd.DataFrame,
    columns: list[str],
    *,
    model_names: Sequence[str] | None = None,
    clip_non_negative: bool = False,
) -> pd.DataFrame:
    predictions = fold[
        [
            "issue_date", "load_cutoff_date", "actual",
            "persistence", "persistence_source_date",
            "same_weekday", "same_weekday_source_date",
        ]
    ].copy()
    if not isinstance(fitted_models, dict):
        model_map = {"ridge": fitted_models}
        eval_models = MODELS
    else:
        model_map = fitted_models
        names = list(model_map) if model_names is None else list(model_names)
        eval_models = [*BASELINES, *names]

    complete = fold[columns].notna().all(axis=1)
    for name, estimator in model_map.items():
        predictions[name] = np.nan
        if complete.any():
            predictions.loc[complete, name] = predict_values(
                estimator, fold.loc[complete], columns, clip_non_negative=clip_non_negative
            )
    predictions["paired"] = paired_mask(predictions, eval_models)
    return predictions


def _target_diagnostics(predictions: pd.DataFrame) -> dict[str, dict[str, int | float]]:
    diagnostics = {}
    for split in ("validation", "benchmark"):
        subset = predictions.loc[predictions["split"] == split, "actual"].dropna()
        diagnostics[split] = {
            "observed_days": int(len(subset)),
            "positive_days": int((subset > 0).sum()),
            "zero_days": int((subset == 0).sum()),
            "negative_days": int((subset < 0).sum()),
        }
    return diagnostics


def _validate_model_list(models: Sequence[str]) -> list[str]:
    model_list = list(models)
    if not model_list or len(model_list) != len(set(model_list)):
        raise ValueError("Models must be a nonempty list of distinct model names")
    overlap = set(model_list) & set(BASELINES)
    if overlap:
        raise ValueError(f"Model names overlap baseline columns: {', '.join(sorted(overlap))}")
    return model_list


def run_backtest(
    load: pd.Series,
    forecast: dict,
    splits: dict,
    *,
    extra_features: pd.DataFrame | None = None,
    eligible_dates: pd.Series | None = None,
    horizon: int | None = None,
    models: Sequence[str] | None = None,
    clip_non_negative: bool = False,
) -> tuple[pd.DataFrame, dict]:
    if horizon is None:
        horizons = forecast["horizons_days"]
        if len(horizons) != 1:
            raise ValueError(
                "run_backtest requires a single horizon; pass horizon=<int> or use run_multi_horizon_backtest"
            )
        (horizon,) = horizons

    single_ridge_mode = models is None
    model_list = ["ridge"] if single_ridge_mode else _validate_model_list(models)
    eval_models = [*BASELINES, *model_list]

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
        subset=["actual", *BASELINES, *columns]
    )
    if train_rows.empty or tuning_rows.empty:
        raise ValueError("No usable labels for model training or validation before the forecast cutoff")

    val_estimators = {}
    selected_params = {}
    candidate_scores = {}
    for name in model_list:
        best_params, best_estimator, candidates = select_model(
            name,
            train_rows,
            tuning_rows,
            columns,
            score,
            clip_non_negative=clip_non_negative,
        )
        val_estimators[name] = best_estimator
        selected_params[name] = best_params
        candidate_scores[name] = candidates

    validation_predictions = predict_fold(
        val_estimators,
        validation,
        columns,
        model_names=model_list,
        clip_non_negative=clip_non_negative,
    )

    benchmark_train = available_labels(pd.concat([train, validation]), benchmark_cutoff)
    benchmark_train = benchmark_train.dropna(subset=["actual", *columns])
    benchmark_estimators = {
        name: fit_estimator(name, benchmark_train, columns, selected_params[name])
        for name in model_list
    }
    benchmark_predictions = predict_fold(
        benchmark_estimators,
        benchmark,
        columns,
        model_names=model_list,
        clip_non_negative=clip_non_negative,
    )

    folds = {}
    for split_name, predictions, fitting_rows in [
        ("validation", validation_predictions, train_rows),
        ("benchmark", benchmark_predictions, benchmark_train),
    ]:
        metrics = summarize(predictions, eval_models)
        if not metrics["paired_days"]:
            raise ValueError(f"No paired predictions in the {split_name} window")
        folds[split_name] = {
            "first_issue_date": predictions["issue_date"].iloc[0].date().isoformat(),
            "label_cutoff_date": predictions["load_cutoff_date"].iloc[0].date().isoformat(),
            "latest_fit_target_date": fitting_rows.index[-1].date().isoformat(),
            "fit_days": len(fitting_rows),
            **metrics,
            "by_target_year": {
                str(year): summarize(group, eval_models)
                for year, group in predictions.groupby(predictions.index.year)
            },
        }

    predictions = pd.concat(
        [validation_predictions.assign(split="validation"), benchmark_predictions.assign(split="benchmark")]
    )
    best_validation_model = min(
        model_list, key=lambda name: folds["validation"]["scores"][name]["mae"]
    )
    best_benchmark_model = min(
        model_list, key=lambda name: folds["benchmark"]["scores"][name]["mae"]
    )

    report = {
        "state": forecast["state"],
        "target": forecast["target"],
        "horizon_days": horizon,
        "load_delay_days": delay,
        "clip_non_negative": clip_non_negative,
        "availability_assumption": "Forecast issued at end of day. Load and labels become available after the configured load delay.",
        "protocol": "Historical backtest with a frozen fitted model in each fold and observed load updated at issue time.",
        "feature_columns": columns,
        "ridge_feature_columns": columns,
        "rolling_window_days": forecast["rolling_window_days"],
        "rolling_min_observations": forecast["rolling_min_observations"],
        "models": model_list,
        "best_validation_model": best_validation_model,
        "best_benchmark_model": best_benchmark_model,
        "selected_params": selected_params,
        "selection_by_model": {
            name: {
                "metric": "validation paired MAE",
                "latest_target_date": tuning_rows.index[-1].date().isoformat(),
                "paired_days": len(tuning_rows),
                "selected_params": selected_params[name],
                "candidate_mae": {str(k): v for k, v in candidate_scores[name].items()},
            }
            for name in model_list
        },
        "target_diagnostics": _target_diagnostics(predictions),
        "versions": {"numpy": np.__version__, "pandas": pd.__version__, "scikit_learn": sklearn_version},
        "folds": folds,
        "largest_validation_errors": largest_errors(
            validation_predictions, model=best_validation_model, models=eval_models
        ),
    }

    if "ridge" in model_list:
        report["ridge_alpha"] = selected_params["ridge"]["alpha"]
        report["selection"] = {
            "metric": "validation paired MAE",
            "latest_target_date": tuning_rows.index[-1].date().isoformat(),
            "paired_days": len(tuning_rows),
            "candidate_mae": candidate_scores["ridge"],
        }
    if single_ridge_mode:
        report["largest_validation_ridge_errors"] = largest_errors(
            validation_predictions, model="ridge", models=eval_models
        )
    return predictions, report


def generate_rolling_folds(
    start: pd.Timestamp | str,
    end: pd.Timestamp | str,
    *,
    min_train_years: int = 3,
    val_years: int = 1,
    test_years: int = 1,
    step_years: int = 1,
    min_test_days: int = 30,
) -> list[dict[str, pd.Timestamp | str]]:
    """Create chronological expanding-window train/validation/benchmark folds."""
    if min_train_years < 1 or val_years < 1 or test_years < 1 or step_years < 1:
        raise ValueError("Rolling fold year counts and step must be >= 1")
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    if start_ts >= end_ts:
        raise ValueError("Rolling range start must precede end")

    folds = []
    train_end_year = start_ts.year + min_train_years - 1
    while True:
        val_start_year = train_end_year + 1
        val_end_year = val_start_year + val_years - 1
        test_start_year = val_end_year + 1
        test_end_year = test_start_year + test_years - 1

        train_end = pd.Timestamp(year=train_end_year, month=12, day=31)
        val_start = pd.Timestamp(year=val_start_year, month=1, day=1)
        val_end = pd.Timestamp(year=val_end_year, month=12, day=31)
        test_start = pd.Timestamp(year=test_start_year, month=1, day=1)
        test_end = min(pd.Timestamp(year=test_end_year, month=12, day=31), end_ts)

        if test_start > end_ts or (test_end - test_start).days + 1 < min_test_days:
            break
        folds.append(
            {
                "fold_id": f"{test_start.year}" if test_start.year == test_end.year else f"{test_start.year}_{test_end.year}",
                "train_start": start_ts,
                "train_end": train_end,
                "validation_start": val_start,
                "validation_end": val_end,
                "benchmark_start": test_start,
                "benchmark_end": test_end,
            }
        )
        train_end_year += step_years
    if not folds:
        raise ValueError("Date range is too short to construct any rolling-origin fold")
    return folds


def _aggregate_fold_scores(
    fold_reports: list[dict], pooled_predictions: pd.DataFrame, eval_models: list[str]
) -> dict:
    pooled_summary = summarize(pooled_predictions, eval_models)
    per_model_stats = {}
    for model in eval_models:
        maes = [report["folds"]["benchmark"]["scores"][model]["mae"] for report in fold_reports]
        rmses = [report["folds"]["benchmark"]["scores"][model]["rmse"] for report in fold_reports]
        smapes = [report["folds"]["benchmark"]["scores"][model]["smape_pct"] for report in fold_reports]
        per_model_stats[model] = {
            "mean_mae": float(np.mean(maes)),
            "std_mae": float(np.std(maes)),
            "mean_rmse": float(np.mean(rmses)),
            "mean_smape_pct": float(np.mean(smapes)),
        }
    return {
        "fold_count": len(fold_reports),
        "pooled_benchmark": pooled_summary,
        "across_folds_benchmark": per_model_stats,
    }


def run_rolling_backtest(
    load: pd.Series,
    forecast: dict,
    folds_or_splits: list[dict] | dict,
    *,
    extra_features: pd.DataFrame | None = None,
    eligible_dates: pd.Series | None = None,
    horizon: int | None = None,
    models: Sequence[str] | None = None,
    min_train_years: int = 3,
    val_years: int = 1,
    test_years: int = 1,
    step_years: int = 1,
    clip_non_negative: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """Run chronological backtests across multiple rolling-origin folds."""
    if isinstance(folds_or_splits, dict):
        folds = generate_rolling_folds(
            folds_or_splits["train_start"],
            folds_or_splits["benchmark_end"],
            min_train_years=min_train_years,
            val_years=val_years,
            test_years=test_years,
            step_years=step_years,
        )
    else:
        folds = folds_or_splits

    model_list = ["ridge"] if models is None else _validate_model_list(models)
    eval_models = [*BASELINES, *model_list]

    fold_predictions = []
    fold_reports = []
    for index, fold_splits in enumerate(folds, start=1):
        fold_id = str(fold_splits.get("fold_id", f"fold_{index}"))
        split_window = {k: fold_splits[k] for k in (
            "train_start", "train_end", "validation_start", "validation_end",
            "benchmark_start", "benchmark_end",
        )}
        preds, report = run_backtest(
            load,
            forecast,
            split_window,
            extra_features=extra_features,
            eligible_dates=eligible_dates,
            horizon=horizon,
            models=models,
            clip_non_negative=clip_non_negative,
        )
        preds = preds.assign(fold_id=fold_id)
        fold_predictions.append(preds)
        report["fold_id"] = fold_id
        fold_reports.append(report)

    combined = pd.concat(fold_predictions)
    pooled_benchmark = combined.loc[combined["split"] == "benchmark"]
    aggregate = _aggregate_fold_scores(fold_reports, pooled_benchmark, eval_models)
    best_pooled_model = min(
        model_list, key=lambda name: aggregate["pooled_benchmark"]["scores"][name]["mae"]
    )
    return combined, {
        "state": forecast["state"],
        "target": forecast["target"],
        "horizon_days": fold_reports[0]["horizon_days"],
        "models": model_list,
        "best_pooled_benchmark_model": best_pooled_model,
        **aggregate,
        "rolling_folds": [
            {
                "fold_id": r["fold_id"],
                "best_validation_model": r["best_validation_model"],
                "best_benchmark_model": r["best_benchmark_model"],
                "selected_params": r["selected_params"],
                "validation": r["folds"]["validation"],
                "benchmark": r["folds"]["benchmark"],
            }
            for r in fold_reports
        ],
    }


def run_multi_horizon_backtest(
    load: pd.Series,
    forecast: dict,
    splits: dict,
    *,
    horizons: Sequence[int] | None = None,
    models: Sequence[str] | None = None,
    extra_features_by_horizon: dict[int, pd.DataFrame] | None = None,
    eligible_dates: pd.Series | None = None,
    clip_non_negative: bool = False,
) -> tuple[dict[int, pd.DataFrame], dict]:
    """Run direct forecasts across multiple lead horizons."""
    horizon_list = list(forecast["horizons_days"] if horizons is None else horizons)
    if not horizon_list or len(horizon_list) != len(set(horizon_list)):
        raise ValueError("horizons must be a nonempty list of distinct integers")

    predictions_by_horizon = {}
    reports_by_horizon = {}
    summary_rows = []
    for horizon in horizon_list:
        extra = None if extra_features_by_horizon is None else extra_features_by_horizon.get(horizon)
        preds, report = run_backtest(
            load,
            forecast,
            splits,
            extra_features=extra,
            eligible_dates=eligible_dates,
            horizon=horizon,
            models=models,
            clip_non_negative=clip_non_negative,
        )
        predictions_by_horizon[horizon] = preds
        reports_by_horizon[str(horizon)] = report
        for split in ("validation", "benchmark"):
            for model, metrics in report["folds"][split]["scores"].items():
                summary_rows.append(
                    {
                        "horizon_days": horizon,
                        "split": split,
                        "model": model,
                        "paired_days": report["folds"][split]["paired_days"],
                        **metrics,
                    }
                )
    return predictions_by_horizon, {
        "state": forecast["state"],
        "target": forecast["target"],
        "horizons_days": horizon_list,
        "models": list(models) if models is not None else ["ridge"],
        "summary": summary_rows,
        "by_horizon": reports_by_horizon,
    }


def load_prepared_series(input_path: Path, state: str, target: str) -> pd.Series:
    daily = pd.read_csv(input_path, parse_dates=["date"])
    subset = daily.loc[daily["state"] == state]
    if subset.empty:
        raise ValueError(f"No rows found for state {state!r} in {input_path}")
    if target not in subset.columns:
        raise ValueError(f"Target column {target!r} not found in {input_path}")
    load = subset.set_index("date")[target].sort_index()
    if not pd.api.types.is_numeric_dtype(load) or not np.isfinite(load.dropna()).all():
        raise ValueError("Prepared load must be numeric and finite where present")
    return load


def _parse_csv_arg(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--input", type=Path, default=DAILY_PATH)
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--state", type=str, default=None, help="Override configured state.")
    parser.add_argument("--target", type=str, default=None, help="Override configured target column.")
    parser.add_argument("--horizons", type=str, default=None, help="Comma-separated horizons (e.g. 1,7,14).")
    parser.add_argument(
        "--models",
        type=str,
        default=None,
        help=f"Comma-separated models (e.g. {','.join(DEFAULT_MODEL_NAMES)}). Defaults to ridge-only.",
    )
    parser.add_argument("--rolling", action="store_true", help="Run expanding-window rolling-origin folds.")
    parser.add_argument("--min-train-years", type=int, default=3)
    parser.add_argument("--clip-non-negative", action="store_true")
    args = parser.parse_args()
    try:
        config = tomllib.loads(args.config.read_text(encoding="utf-8"))
        forecast = dict(config["forecast"])
        if args.state:
            forecast["state"] = args.state
        if args.target:
            forecast["target"] = args.target
        if args.horizons:
            forecast["horizons_days"] = [int(x) for x in _parse_csv_arg(args.horizons) or []]
        elif isinstance(forecast.get("horizons_days"), int):
            forecast["horizons_days"] = [forecast["horizons_days"]]

        model_list = _parse_csv_arg(args.models)
        if model_list is None and "models" in forecast:
            model_list = list(forecast["models"])
        clip = args.clip_non_negative or bool(forecast.get("clip_non_negative", False))

        load = load_prepared_series(args.input, forecast["state"], forecast["target"])
        slug_parts = [args.config.stem]
        if args.state:
            slug_parts.append(forecast["state"].lower().replace(" ", "_"))
        if args.target:
            slug_parts.append(forecast["target"])
        base_name = "_".join(slug_parts) + "_load_only"

        predictions_dir = args.output_dir / "predictions"
        metrics_dir = args.output_dir / "metrics"
        predictions_dir.mkdir(parents=True, exist_ok=True)
        metrics_dir.mkdir(parents=True, exist_ok=True)

        if args.rolling:
            horizon = forecast["horizons_days"][0]
            predictions, metrics = run_rolling_backtest(
                load,
                forecast,
                config["splits"],
                horizon=horizon,
                models=model_list,
                min_train_years=args.min_train_years,
                clip_non_negative=clip,
            )
            predictions_path = predictions_dir / f"{base_name}_rolling_h{horizon}.csv"
            metrics_path = metrics_dir / f"{base_name}_rolling_h{horizon}.json"
            predictions.to_csv(predictions_path, date_format="%Y-%m-%d")
            metrics_path.write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            print(f"Wrote {predictions_path} and {metrics_path}")
        elif len(forecast["horizons_days"]) > 1:
            preds_by_h, metrics = run_multi_horizon_backtest(
                load,
                forecast,
                config["splits"],
                models=model_list,
                clip_non_negative=clip,
            )
            for h, preds in preds_by_h.items():
                p_path = predictions_dir / f"{base_name}_h{h}.csv"
                preds.to_csv(p_path, date_format="%Y-%m-%d")
            metrics_path = metrics_dir / f"{base_name}_multi_horizon.json"
            metrics_path.write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            print(f"Wrote multi-horizon predictions and {metrics_path}")
        else:
            predictions, metrics = run_backtest(
                load,
                forecast,
                config["splits"],
                models=model_list,
                clip_non_negative=clip,
            )
            if model_list is not None and base_name == f"{args.config.stem}_load_only":
                base_name = f"{args.config.stem}_load_only_models"
            predictions_path = predictions_dir / f"{base_name}.csv"
            metrics_path = metrics_dir / f"{base_name}.json"
            predictions.to_csv(predictions_path, date_format="%Y-%m-%d")
            metrics_path.write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            print(f"Wrote {predictions_path} and {metrics_path}")
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Backtest failed: {error}\n")


if __name__ == "__main__":
    main()
