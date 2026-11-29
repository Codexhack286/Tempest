"""Compare linear and nonlinear models with and without weather at matched dates."""

import argparse
import hashlib
import json
import platform
import tomllib
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from .backtest import (
    load_prepared_series,
    run_backtest,
    run_rolling_backtest,
    split_dates,
)
from .evaluate import score
from .models import DEFAULT_MODEL_NAMES
from .prepare import DAILY_PATH
from .weather import read_weather, weather_features

DELAYS = (0, 1, 2)
SEASONS = {
    1: "winter", 2: "winter", 3: "pre_monsoon", 4: "pre_monsoon", 5: "pre_monsoon",
    6: "monsoon", 7: "monsoon", 8: "monsoon", 9: "monsoon",
    10: "post_monsoon", 11: "post_monsoon", 12: "winter",
}


def comparisons(
    predictions: dict[str, pd.DataFrame],
    high_load_threshold: float,
    models: Sequence[str] = ("ridge",),
) -> list[dict]:
    baseline = predictions["load_only"]
    rows = []
    for name, frame in predictions.items():
        for split in ("validation", "benchmark"):
            selected = frame.loc[(frame["split"] == split) & frame["paired"]]
            groups = {"all": selected}
            groups.update({
                season: selected.loc[selected.index.month.map(SEASONS) == season]
                for season in sorted(set(SEASONS.values()))
            })
            groups["high_load"] = selected.loc[selected["actual"] >= high_load_threshold]
            for model in models:
                baseline_col = "ridge" if "ridge" in baseline.columns else models[0]
                for group, subset in groups.items():
                    if subset.empty:
                        continue
                    ref_mae = score(subset["actual"], baseline.loc[subset.index, baseline_col])["mae"]
                    same_model_base_mae = score(subset["actual"], baseline.loc[subset.index, model])["mae"]
                    values = score(subset["actual"], subset[model])
                    rows.append({
                        "experiment": name,
                        "model": model,
                        "split": split,
                        "group": group,
                        "days": len(subset),
                        **values,
                        "load_only_mae": ref_mae,
                        "same_model_load_only_mae": same_model_base_mae,
                        "mae_improvement_pct": 100 * (ref_mae - values["mae"]) / ref_mae if ref_mae else 0.0,
                        "weather_gain_pct": (
                            100 * (same_model_base_mae - values["mae"]) / same_model_base_mae
                            if same_model_base_mae
                            else 0.0
                        ),
                    })
    return rows


def improvement_intervals(
    predictions: dict[str, pd.DataFrame],
    models: Sequence[str] = ("ridge",),
) -> list[dict]:
    """Resample calendar blocks to retain short-range dependence in daily errors."""
    baseline = predictions["load_only"]
    baseline_col = "ridge" if "ridge" in baseline.columns else models[0]
    intervals = []
    for name, frame in predictions.items():
        for model in models:
            if name == "load_only" and model == baseline_col:
                continue
            for split in ("validation", "benchmark"):
                selected = frame.loc[(frame["split"] == split) & frame["paired"]]
                if selected.empty:
                    continue
                base_errors = (selected["actual"] - baseline.loc[selected.index, baseline_col]).abs()
                improvement = base_errors - (selected["actual"] - selected[model]).abs()
                block = (selected.index - selected.index.min()).days // 28
                aggregates = improvement.groupby(block).agg(["sum", "count"])
                rng = np.random.default_rng(42)
                draws = rng.integers(0, len(aggregates), size=(2000, len(aggregates)))
                means = (
                    aggregates["sum"].to_numpy()[draws].sum(axis=1)
                    / aggregates["count"].to_numpy()[draws].sum(axis=1)
                )
                lower, upper = np.quantile(means, [0.025, 0.975])
                intervals.append({
                    "experiment": name,
                    "model": model,
                    "split": split,
                    "calendar_blocks": len(aggregates),
                    "mae_improvement_mu": float(improvement.mean()),
                    "lower_95": float(lower),
                    "upper_95": float(upper),
                })
    return intervals


def write_report(
    summary: pd.DataFrame,
    intervals: list[dict],
    destination: Path,
    *,
    state: str,
    target: str,
    horizon: int,
    weather_feature_set: str,
) -> None:
    lines = [
        f"# {state} {target} weather experiment (horizon={horizon}d, features={weather_feature_set})",
        "",
        "Forecast comparison with historical load, calendar features, and weather history.",
        "All variants and models use identical fitting and scoring dates. Hyperparameters are selected on validation MAE.",
        "",
        "| Variant | Model | Validation days | Validation MAE | Benchmark days | Benchmark MAE | Improvement vs load-only baseline |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    all_rows = summary.loc[summary["group"] == "all"]
    for (name, model), group_df in all_rows.groupby(["experiment", "model"], sort=False):
        rows = group_df.set_index("split")
        validation, benchmark = rows.loc["validation"], rows.loc["benchmark"]
        lines.append(
            f"| {name} | {model} | {int(validation['days'])} | {validation['mae']:.3f} | "
            f"{int(benchmark['days'])} | {benchmark['mae']:.3f} | {benchmark['mae_improvement_pct']:.2f}% |"
        )
    lines += [
        "", "Positive improvement means a smaller error than matched load-only baseline.",
        "Weather is historical reanalysis. Availability is assumed at the end of its observation day plus the stated delay.",
        "", "## Uncertainty", "",
        "The intervals resample 28-calendar-day blocks 2,000 times with seed 42.",
        "They describe paired MAE differences conditional on the fitted models and scored dates.",
        "",
        "| Benchmark variant | Model | MAE improvement | 95% interval |",
        "| --- | --- | ---: | --- |",
    ]
    for row in intervals:
        if row["split"] == "benchmark":
            lines.append(
                f"| {row['experiment']} | {row['model']} | {row['mae_improvement_mu']:.3f} | "
                f"[{row['lower_95']:.3f}, {row['upper_95']:.3f}] |"
            )
    lines += [
        "", "## Outputs", "",
        "comparison.csv contains aggregate, seasonal, and high-load scores.",
        "Each variant has date-level predictions and metrics with label cutoffs, fit counts, yearly scores, and selected hyperparameters.",
        "protocol.json records source hashes, feature definitions, availability assumptions, and the training-derived high-load threshold.",
        "comparison.png shows MAE across variants/models and a validation slice.",
    ]
    (destination / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_figure(
    predictions: dict,
    summary: pd.DataFrame,
    destination: Path,
    *,
    state: str,
    target: str,
    horizon: int,
    models: Sequence[str],
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(2, 1, figsize=(11, 8), layout="constrained")
    rows = summary.loc[summary["group"] == "all"].copy()
    rows["label"] = rows["experiment"] + "\n" + rows["model"]
    labels = rows.loc[rows["split"] == "benchmark", "label"].tolist()
    positions = np.arange(len(labels))
    for offset, split in [(-0.18, "validation"), (0.18, "benchmark")]:
        values = rows.loc[rows["split"] == split].set_index("label").loc[labels, "mae"]
        axes[0].bar(positions + offset, values, width=0.36, label=split)
    axes[0].set_xticks(positions, labels, rotation=20 if len(labels) > 4 else 0)
    axes[0].set_ylabel("MAE")
    axes[0].set_title(f"{state} {target} (h={horizon}d) — matched dates")
    axes[0].legend()

    baseline = predictions["load_only"]
    selected = baseline.loc[(baseline["split"] == "validation") & baseline["paired"]]
    fixed_slice = selected.loc["2021-03-01":"2021-05-31"]
    if fixed_slice.empty:
        fixed_slice = selected.iloc[: min(92, len(selected))]
    axes[1].plot(fixed_slice.index, fixed_slice["actual"], color="black", label="Observed", linewidth=1.7)
    primary_model = "ridge" if "ridge" in models else models[0]
    for name in ("load_only", "weather_delay_0"):
        if name in predictions:
            axes[1].plot(
                fixed_slice.index,
                predictions[name].loc[fixed_slice.index, primary_model],
                label=f"{name}:{primary_model}",
                alpha=0.8,
            )
    if len(models) > 1 and "weather_delay_0" in predictions:
        best_non_ridge = [m for m in models if m != primary_model][0]
        axes[1].plot(
            fixed_slice.index,
            predictions["weather_delay_0"].loc[fixed_slice.index, best_non_ridge],
            label=f"weather_delay_0:{best_non_ridge}",
            alpha=0.8,
            linestyle="--",
        )
    axes[1].set_ylabel(target)
    axes[1].set_title("Validation example window")
    axes[1].legend()
    figure.savefig(destination, dpi=160)
    plt.close(figure)


def _run_single_horizon_experiment(
    *,
    load: pd.Series,
    weather: pd.DataFrame,
    forecast: dict,
    splits: dict,
    horizon: int,
    models: Sequence[str] | None,
    delays: Sequence[int],
    weather_feature_set: str,
    clip_non_negative: bool,
    destination: Path,
    config_path: Path,
    input_path: Path,
    weather_path: Path,
) -> pd.DataFrame:
    model_list = ["ridge"] if models is None else list(models)
    weather_sets = {
        delay: weather_features(
            weather, load.index, horizon, delay, feature_set=weather_feature_set
        )
        for delay in delays
    }
    eligible = pd.concat(
        [features.notna().all(axis=1) for features, _ in weather_sets.values()], axis=1
    ).all(axis=1)
    windows = split_dates(splits)
    high_threshold = float(load.loc[slice(*windows["train"])].quantile(0.9))

    predictions, reports = {}, {}
    variants = {"load_only": None} | {
        f"weather_delay_{delay}": features for delay, (features, _) in weather_sets.items()
    }
    destination.mkdir(parents=True, exist_ok=True)
    for name, features in variants.items():
        result, report = run_backtest(
            load,
            forecast,
            splits,
            extra_features=features,
            eligible_dates=eligible,
            horizon=horizon,
            models=models,
            clip_non_negative=clip_non_negative,
        )
        if features is not None:
            delay = int(name.rsplit("_", 1)[1])
            result["weather_cutoff_date"] = weather_sets[delay][1].reindex(result.index)
            report["weather_delay_days"] = delay
        predictions[name], reports[name] = result, report
        result.to_csv(destination / f"{name}_predictions.csv", date_format="%Y-%m-%d")
        (destination / f"{name}_metrics.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )

    baseline_dates = predictions["load_only"].index[predictions["load_only"]["paired"]]
    for name, result in predictions.items():
        if not baseline_dates.equals(result.index[result["paired"]]):
            raise ValueError(f"Scoring dates differ for {name}")
        for split in ("validation", "benchmark"):
            if reports[name]["folds"][split]["fit_days"] != reports["load_only"]["folds"][split]["fit_days"]:
                raise ValueError(f"Training dates differ for {name}")

    summary = pd.DataFrame(comparisons(predictions, high_threshold, model_list))
    summary["horizon_days"] = horizon
    summary.to_csv(destination / "comparison.csv", index=False)
    intervals = improvement_intervals(predictions, model_list)
    (destination / "uncertainty.json").write_text(
        json.dumps(intervals, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    write_report(
        summary,
        intervals,
        destination,
        state=forecast["state"],
        target=forecast["target"],
        horizon=horizon,
        weather_feature_set=weather_feature_set,
    )
    metadata = {
        "python": platform.python_version(),
        "state": forecast["state"],
        "target": forecast["target"],
        "horizon_days": horizon,
        "models": model_list,
        "weather_feature_set": weather_feature_set,
        "input_sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (config_path, input_path, weather_path)
        },
        "weather_features": list(weather_sets[delays[0]][0].columns),
        "native_temperature_units": "Preserved from source. Absolute values are approximately 290–310, consistent with kelvin.",
        "matching": "All variants and models share complete weather availability across tested delays, load features, fit dates, and score dates.",
        "selection": "Each variant and model selects hyperparameters on validation MAE. Benchmark is used only for reporting.",
        "high_load_threshold_mu": high_threshold,
        "high_load_threshold_definition": "90th percentile of observed training targets",
        "weather_scope": "Historical reanalysis with assumed availability at end of day plus the experiment delay.",
        "uncertainty": "Paired MAE difference, 2000 resamples of 28-calendar-day blocks, seed 42.",
    }
    (destination / "protocol.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    make_figure(
        predictions,
        summary,
        destination / "comparison.png",
        state=forecast["state"],
        target=forecast["target"],
        horizon=horizon,
        models=model_list,
    )
    print(f"Saved experiments to {destination}")
    return summary


def run_rolling_experiment(
    *,
    load: pd.Series,
    weather: pd.DataFrame,
    forecast: dict,
    splits: dict,
    horizon: int,
    models: Sequence[str] | None,
    delays: Sequence[int],
    weather_feature_set: str,
    clip_non_negative: bool,
    min_train_years: int,
    destination: Path,
) -> pd.DataFrame:
    model_list = ["ridge"] if models is None else list(models)
    weather_sets = {
        delay: weather_features(
            weather, load.index, horizon, delay, feature_set=weather_feature_set
        )
        for delay in delays
    }
    eligible = pd.concat(
        [features.notna().all(axis=1) for features, _ in weather_sets.values()], axis=1
    ).all(axis=1)
    variants = {"load_only": None} | {
        f"weather_delay_{delay}": features for delay, (features, _) in weather_sets.items()
    }
    destination.mkdir(parents=True, exist_ok=True)
    rows = []
    reports = {}
    for name, features in variants.items():
        preds, report = run_rolling_backtest(
            load,
            forecast,
            splits,
            extra_features=features,
            eligible_dates=eligible,
            horizon=horizon,
            models=models,
            min_train_years=min_train_years,
            clip_non_negative=clip_non_negative,
        )
        reports[name] = report
        preds.to_csv(destination / f"{name}_rolling_predictions.csv", date_format="%Y-%m-%d")
        (destination / f"{name}_rolling_metrics.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        for model in model_list:
            pooled = report["pooled_benchmark"]["scores"][model]
            across = report["across_folds_benchmark"][model]
            rows.append({
                "experiment": name,
                "model": model,
                "fold_count": report["fold_count"],
                "pooled_paired_days": report["pooled_benchmark"]["paired_days"],
                "pooled_mae": pooled["mae"],
                "pooled_rmse": pooled["rmse"],
                "pooled_smape_pct": pooled["smape_pct"],
                "mean_fold_mae": across["mean_mae"],
                "std_fold_mae": across["std_mae"],
            })
    summary = pd.DataFrame(rows)
    summary.to_csv(destination / "rolling_comparison.csv", index=False)
    print(f"Saved rolling experiments to {destination}")
    return summary


def run(
    config_path: Path,
    input_path: Path,
    output_dir: Path,
    *,
    state: str | None = None,
    target: str | None = None,
    weather_file: str | None = None,
    horizons: Sequence[int] | None = None,
    models: Sequence[str] | None = None,
    delays: Sequence[int] = DELAYS,
    weather_feature_set: str = "core",
    rolling: bool = False,
    min_train_years: int = 3,
    clip_non_negative: bool = False,
) -> pd.DataFrame:
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    forecast = dict(config["forecast"])
    if state:
        forecast["state"] = state
    if target:
        forecast["target"] = target
    horizon_list = list(forecast["horizons_days"] if horizons is None else horizons)
    if models is None and "models" in forecast:
        models = list(forecast["models"])
    clip = clip_non_negative or bool(forecast.get("clip_non_negative", False))

    load = load_prepared_series(input_path, forecast["state"], forecast["target"])
    raw_dir = config_path.parent.parent / config["data"]["raw_dir"]
    weather_files_map = config["data"].get("weather_files", {})
    weather_name = weather_file or weather_files_map.get(
        forecast["state"], config["data"]["weather_file"]
    )
    weather_path = raw_dir / weather_name
    weather = read_weather(
        weather_path, columns="all" if weather_feature_set == "extended" else None
    )

    is_default_target_state = (
        state is None and target is None and weather_file is None and weather_feature_set == "core"
    )
    base_slug = (
        f"{config_path.stem}_weather"
        if is_default_target_state
        else f"{forecast['state'].lower().replace(' ', '_')}_{forecast['target']}_{weather_feature_set}_weather"
    )
    base_dest = output_dir / base_slug

    if rolling:
        return run_rolling_experiment(
            load=load,
            weather=weather,
            forecast=forecast,
            splits=config["splits"],
            horizon=horizon_list[0],
            models=models,
            delays=delays,
            weather_feature_set=weather_feature_set,
            clip_non_negative=clip,
            min_train_years=min_train_years,
            destination=base_dest / "rolling",
        )

    if len(horizon_list) == 1:
        return _run_single_horizon_experiment(
            load=load,
            weather=weather,
            forecast=forecast,
            splits=config["splits"],
            horizon=horizon_list[0],
            models=models,
            delays=delays,
            weather_feature_set=weather_feature_set,
            clip_non_negative=clip,
            destination=base_dest,
            config_path=config_path,
            input_path=input_path,
            weather_path=weather_path,
        )

    summaries = []
    for horizon in horizon_list:
        h_summary = _run_single_horizon_experiment(
            load=load,
            weather=weather,
            forecast=forecast,
            splits=config["splits"],
            horizon=horizon,
            models=models,
            delays=delays,
            weather_feature_set=weather_feature_set,
            clip_non_negative=clip,
            destination=base_dest / f"h{horizon}",
            config_path=config_path,
            input_path=input_path,
            weather_path=weather_path,
        )
        summaries.append(h_summary)
    combined = pd.concat(summaries, ignore_index=True)
    combined.to_csv(base_dest / "horizon_comparison.csv", index=False)
    return combined


def _parse_csv_arg(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--input", type=Path, default=DAILY_PATH)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/experiments"))
    parser.add_argument("--state", type=str, default=None)
    parser.add_argument("--target", type=str, default=None)
    parser.add_argument("--weather-file", type=str, default=None)
    parser.add_argument("--horizons", type=str, default=None, help="Comma-separated horizons (e.g. 1,7,14).")
    parser.add_argument(
        "--models",
        type=str,
        default=None,
        help=f"Comma-separated models (e.g. {','.join(DEFAULT_MODEL_NAMES)}).",
    )
    parser.add_argument("--weather-features", choices=("core", "extended"), default="core")
    parser.add_argument("--rolling", action="store_true")
    parser.add_argument("--min-train-years", type=int, default=3)
    parser.add_argument("--clip-non-negative", action="store_true")
    args = parser.parse_args()
    horizons = [int(x) for x in _parse_csv_arg(args.horizons) or []] or None
    models = _parse_csv_arg(args.models)
    summary = run(
        args.config,
        args.input,
        args.output_dir,
        state=args.state,
        target=args.target,
        weather_file=args.weather_file,
        horizons=horizons,
        models=models,
        weather_feature_set=args.weather_features,
        rolling=args.rolling,
        min_train_years=args.min_train_years,
        clip_non_negative=args.clip_non_negative,
    )
    if "group" in summary.columns:
        print(summary.loc[summary["group"] == "all"].to_string(index=False))
    else:
        print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
