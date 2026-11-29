"""Measure forecast errors on identical target dates for every model."""

from collections.abc import Sequence

import numpy as np
import pandas as pd

BASELINES = ["persistence", "same_weekday"]
MODELS = [*BASELINES, "ridge"]


def resolve_models(models: Sequence[str] | None = None) -> list[str]:
    return list(MODELS if models is None else models)


def paired_mask(predictions: pd.DataFrame, models: Sequence[str] | None = None) -> pd.Series:
    columns = resolve_models(models)
    return predictions[["actual", *columns]].notna().all(axis=1)


def score(actual: pd.Series, predicted: pd.Series) -> dict[str, float]:
    actual_values = actual.to_numpy(dtype=float)
    predicted_values = predicted.to_numpy(dtype=float)
    errors = np.abs(actual_values - predicted_values)
    denominator = np.abs(actual_values) + np.abs(predicted_values)
    relative = np.divide(errors, denominator, out=np.zeros_like(errors), where=denominator != 0)
    return {
        "mae": float(errors.mean()),
        "rmse": float(np.sqrt(np.mean(errors**2))),
        "smape_pct": float(200 * relative.mean()),
    }


def summarize(predictions: pd.DataFrame, models: Sequence[str] | None = None) -> dict:
    selected_models = resolve_models(models)
    paired = predictions.loc[paired_mask(predictions, selected_models)]
    usable = predictions["actual"].notna()
    return {
        "calendar_days": len(predictions),
        "observed_target_days": int(usable.sum()),
        "scorable_days_by_model": {
            model: int((usable & predictions[model].notna()).sum()) for model in selected_models
        },
        "paired_days": len(paired),
        "scores": {
            model: score(paired["actual"], paired[model]) for model in selected_models
        } if len(paired) else {},
    }


def largest_errors(
    predictions: pd.DataFrame,
    limit: int = 10,
    model: str = "ridge",
    models: Sequence[str] | None = None,
) -> list[dict]:
    mask = paired_mask(predictions, models)
    rows = predictions.loc[mask, ["actual", model]].copy()
    rows["absolute_error"] = (rows["actual"] - rows[model]).abs()
    rows = rows.nlargest(limit, "absolute_error")
    rows.index = rows.index.strftime("%Y-%m-%d")
    return rows.reset_index(names="target_date").to_dict("records")
