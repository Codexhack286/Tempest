"""Compare load-only Ridge with historical weather at matched dates."""

import argparse
import hashlib
import json
import platform
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd

from .backtest import run_backtest, split_dates
from .evaluate import score
from .prepare import DAILY_PATH
from .weather import read_weather, weather_features

DELAYS = (0, 1, 2)
SEASONS = {
    1: "winter", 2: "winter", 3: "pre_monsoon", 4: "pre_monsoon", 5: "pre_monsoon",
    6: "monsoon", 7: "monsoon", 8: "monsoon", 9: "monsoon",
    10: "post_monsoon", 11: "post_monsoon", 12: "winter",
}


def comparisons(predictions: dict[str, pd.DataFrame], high_load_threshold: float) -> list[dict]:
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
            for group, subset in groups.items():
                if subset.empty:
                    continue
                baseline_values = baseline.loc[subset.index, "ridge"]
                baseline_mae = score(subset["actual"], baseline_values)["mae"]
                values = score(subset["actual"], subset["ridge"])
                rows.append({
                    "experiment": name, "split": split, "group": group, "days": len(subset),
                    **values, "load_only_mae": baseline_mae,
                    "mae_improvement_pct": 100 * (baseline_mae - values["mae"]) / baseline_mae,
                })
    return rows


def improvement_intervals(predictions: dict[str, pd.DataFrame]) -> list[dict]:
    """Resample calendar blocks to retain short-range dependence in daily errors."""
    baseline = predictions["load_only"]
    intervals = []
    for name, frame in predictions.items():
        if name == "load_only":
            continue
        for split in ("validation", "benchmark"):
            selected = frame.loc[(frame["split"] == split) & frame["paired"]]
            base_errors = (selected["actual"] - baseline.loc[selected.index, "ridge"]).abs()
            improvement = base_errors - (selected["actual"] - selected["ridge"]).abs()
            block = (selected.index - selected.index.min()).days // 28
            aggregates = improvement.groupby(block).agg(["sum", "count"])
            rng = np.random.default_rng(42)
            draws = rng.integers(0, len(aggregates), size=(2000, len(aggregates)))
            means = aggregates["sum"].to_numpy()[draws].sum(axis=1) / aggregates["count"].to_numpy()[draws].sum(axis=1)
            lower, upper = np.quantile(means, [0.025, 0.975])
            intervals.append({
                "experiment": name, "split": split, "calendar_blocks": len(aggregates),
                "mae_improvement_mu": float(improvement.mean()),
                "lower_95": float(lower), "upper_95": float(upper),
            })
    return intervals


def write_report(summary: pd.DataFrame, intervals: list[dict], destination: Path) -> None:
    lines = [
        "# Karnataka weather experiment",
        "",
        "Next-day energy met with historical load, calendar features, and temperature/dewpoint history.",
        "All variants use identical fitting and scoring dates. Each Ridge penalty is selected on validation MAE.",
        "Validation scores describe model selection performance. The 2022–April 2024 historical benchmark is used for reporting.",
        "",
        "| Variant | Validation days | Validation MAE | Benchmark days | Benchmark MAE | Benchmark improvement |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    all_rows = summary.loc[summary["group"] == "all"]
    for name in all_rows["experiment"].unique():
        rows = all_rows.loc[all_rows["experiment"] == name].set_index("split")
        validation, benchmark = rows.loc["validation"], rows.loc["benchmark"]
        lines.append(
            f"| {name} | {int(validation['days'])} | {validation['mae']:.3f} | "
            f"{int(benchmark['days'])} | {benchmark['mae']:.3f} | {benchmark['mae_improvement_pct']:.2f}% |"
        )
    lines += [
        "", "MAE is measured in MU/day. Positive improvement means a smaller error than matched load-only Ridge.",
        "Weather is historical reanalysis. Availability is assumed at the end of its observation day plus the stated delay.",
        "The weather intersection removes dates with missing required inputs. UTCI is excluded from this experiment.",
        "", "## Uncertainty", "",
        "The intervals resample 28-calendar-day blocks 2,000 times with seed 42.",
        "They describe paired MAE differences conditional on the fitted models and scored dates.",
        "Selection uncertainty and revision/publication delays are outside these intervals.",
        "",
        "| Benchmark variant | MAE improvement, MU/day | 95% interval |",
        "| --- | ---: | --- |",
    ]
    for row in intervals:
        if row["split"] == "benchmark":
            lines.append(
                f"| {row['experiment']} | {row['mae_improvement_mu']:.3f} | "
                f"[{row['lower_95']:.3f}, {row['upper_95']:.3f}] |"
            )
    lines += [
        "", "## Outputs", "",
        "comparison.csv contains aggregate, seasonal, and high-load scores.",
        "Each variant has date-level predictions and metrics with label cutoffs, fit counts, yearly scores, and selected penalties.",
        "protocol.json records source hashes, feature definitions, availability assumptions, and the training-derived high-load threshold.",
        "comparison.png shows MAE and a fixed validation example.",
        "", "## Next experiment", "",
        "Compare a nonlinear model on these same features and dates, using validation for model selection.",
        "Follow with earlier rolling-origin folds to check whether the weather gain persists across periods.",
    ]
    (destination / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_figure(predictions: dict, summary: pd.DataFrame, destination: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(2, 1, figsize=(11, 8), layout="constrained")
    rows = summary.loc[summary["group"] == "all"]
    names = list(predictions)
    positions = np.arange(len(names))
    for offset, split in [(-0.18, "validation"), (0.18, "benchmark")]:
        values = rows.loc[rows["split"] == split].set_index("experiment").loc[names, "mae"]
        axes[0].bar(positions + offset, values, width=0.36, label=split)
    axes[0].set_xticks(positions, names)
    axes[0].set_ylabel("MAE (MU/day)")
    axes[0].set_title("Karnataka next-day energy met — matched dates")
    axes[0].legend()
    baseline = predictions["load_only"]
    selected = baseline.loc[(baseline["split"] == "validation") & baseline["paired"]]
    selected = selected.loc["2021-03-01":"2021-05-31"]
    axes[1].plot(selected.index, selected["actual"], color="black", label="Observed", linewidth=1.7)
    for name in ("load_only", "weather_delay_0"):
        axes[1].plot(selected.index, predictions[name].loc[selected.index, "ridge"], label=name, alpha=0.8)
    axes[1].set_ylabel("Energy met (MU/day)")
    axes[1].set_title("Fixed validation example, March–May 2021")
    axes[1].legend()
    figure.savefig(destination, dpi=160)
    plt.close(figure)


def run(config_path: Path, input_path: Path, output_dir: Path) -> pd.DataFrame:
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    forecast = config["forecast"]
    daily = pd.read_csv(input_path, parse_dates=["date"])
    load = daily.loc[daily["state"] == forecast["state"]].set_index("date")[forecast["target"]]
    raw_dir = config_path.parent.parent / config["data"]["raw_dir"]
    weather_path = raw_dir / config["data"]["weather_file"]
    weather = read_weather(weather_path)
    (horizon,) = forecast["horizons_days"]
    weather_sets = {
        delay: weather_features(weather, load.index, horizon, delay) for delay in DELAYS
    }
    eligible = pd.concat(
        [features.notna().all(axis=1) for features, _ in weather_sets.values()], axis=1
    ).all(axis=1)
    windows = split_dates(config["splits"])
    high_threshold = float(load.loc[slice(*windows["train"])].quantile(0.9))
    predictions, reports = {}, {}
    variants = {"load_only": None} | {
        f"weather_delay_{delay}": features for delay, (features, _) in weather_sets.items()
    }
    destination = output_dir / f"{config_path.stem}_weather"
    destination.mkdir(parents=True, exist_ok=True)
    for name, features in variants.items():
        result, report = run_backtest(
            load, forecast, config["splits"], extra_features=features, eligible_dates=eligible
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
    summary = pd.DataFrame(comparisons(predictions, high_threshold))
    summary.to_csv(destination / "comparison.csv", index=False)
    intervals = improvement_intervals(predictions)
    (destination / "uncertainty.json").write_text(
        json.dumps(intervals, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    write_report(summary, intervals, destination)
    metadata = {
        "python": platform.python_version(),
        "input_sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in (config_path, input_path, weather_path)},
        "weather_features": list(weather_sets[0][0].columns),
        "native_temperature_units": "Preserved from source. Absolute values are approximately 290–310, consistent with kelvin.",
        "matching": "All variants share complete weather availability across delays 0/1/2, load features, fit dates, and score dates.",
        "selection": "Each variant selects Ridge alpha on validation MAE from the same four candidates. Benchmark is used only for reporting.",
        "high_load_threshold_mu": high_threshold,
        "high_load_threshold_definition": "90th percentile of observed training targets",
        "weather_scope": "Historical reanalysis with assumed availability at end of day plus the experiment delay.",
        "uncertainty": "Paired MAE difference, 2000 resamples of 28-calendar-day blocks, seed 42.",
        "validation_example": "2021-03-01 through 2021-05-31 selected before examining weather results",
    }
    (destination / "protocol.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    make_figure(predictions, summary, destination / "comparison.png")
    print(f"Saved experiments to {destination}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--input", type=Path, default=DAILY_PATH)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/experiments"))
    args = parser.parse_args()
    summary = run(args.config, args.input, args.output_dir)
    print(summary.loc[summary["group"] == "all"].to_string(index=False))


if __name__ == "__main__":
    main()
