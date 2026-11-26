"""Construct historical load and calendar features indexed by target date."""

from math import ceil, tau

import numpy as np
import pandas as pd


def build_features(
    load: pd.Series,
    *,
    horizon: int,
    delay: int,
    lags: list[int],
    rolling_window: int,
    rolling_min: int,
) -> tuple[pd.DataFrame, list[str]]:
    if horizon < 1 or delay < 0 or not lags or min(lags) < 0:
        raise ValueError("Forecast horizon must be positive and load delays/lags nonnegative")
    if len(lags) != len(set(lags)) or not 1 <= rolling_min <= rolling_window:
        raise ValueError("Use distinct lags and 1 <= rolling minimum <= rolling window")
    dates = load.index
    if not len(dates) or not dates.equals(pd.date_range(dates[0], periods=len(dates), freq="D")):
        raise ValueError("Prepared load must contain one row per calendar day in date order")

    offset = horizon + delay
    weekday = dates.dayofweek
    load_date = dates.to_series().where(load.notna())
    week_offset = 7 * ceil(offset / 7)
    frame = pd.DataFrame(
        {
            "actual": load,
            "issue_date": dates - np.timedelta64(horizon, "D"),
            "load_cutoff_date": dates - np.timedelta64(offset, "D"),
            "persistence": load.ffill().shift(offset),
            "persistence_source_date": load_date.ffill().shift(offset),
            "same_weekday": load.groupby(weekday).ffill().shift(week_offset),
            "same_weekday_source_date": load_date.groupby(weekday).ffill().shift(week_offset),
        },
        index=dates.rename("target_date"),
    )
    features = {f"load_lag_{lag}": load.shift(offset + lag) for lag in lags}
    rolling = load.rolling(rolling_window, min_periods=rolling_min)
    features["load_rolling_mean"] = rolling.mean().shift(offset)
    features.update({f"weekday_{day}": (weekday == day).astype(int) for day in range(7)})
    angle = tau * (dates.dayofyear - 1) / 365.25
    features["annual_sin"] = np.sin(angle)
    features["annual_cos"] = np.cos(angle)
    for name, values in features.items():
        frame[name] = values
    return frame, list(features)
