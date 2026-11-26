"""Create historical temperature features at explicit weather cutoffs."""

from pathlib import Path

import numpy as np
import pandas as pd

from .audit import read_observations

WEATHER_COLUMNS = [
    "2m_temperature_min", "2m_temperature_mean", "2m_temperature_max",
    "2m_dewpoint_temperature_mean",
]


def read_weather(path: Path) -> pd.DataFrame:
    columns, observations = read_observations(path, "date", WEATHER_COLUMNS)
    resolved = {}
    for day, rows in observations.items():
        values = {}
        for column in columns:
            present = {row[column] for row in rows if row[column] is not None}
            values[column] = next(iter(present)) if len(present) == 1 else np.nan
        resolved[pd.Timestamp(day)] = values
    weather = pd.DataFrame.from_dict(resolved, orient="index").sort_index()
    return weather.reindex(pd.date_range(weather.index.min(), weather.index.max(), freq="D"))


def weather_features(
    weather: pd.DataFrame, targets: pd.DatetimeIndex, horizon: int, delay: int
) -> tuple[pd.DataFrame, pd.Series]:
    if horizon < 1 or delay < 0:
        raise ValueError("Weather horizon must be positive and delay nonnegative")
    expected = pd.date_range(weather.index.min(), weather.index.max(), freq="D")
    if not weather.index.equals(expected):
        raise ValueError("Weather must use a complete daily calendar")
    features = weather[WEATHER_COLUMNS].copy()
    features.columns = ["temperature_min", "temperature_mean", "temperature_max", "dewpoint_mean"]
    features["temperature_range"] = features["temperature_max"] - features["temperature_min"]
    features["temperature_dewpoint_difference"] = features["temperature_mean"] - features["dewpoint_mean"]
    features["temperature_mean_7d"] = features["temperature_mean"].rolling(7, min_periods=5).mean()
    features["dewpoint_mean_7d"] = features["dewpoint_mean"].rolling(7, min_periods=5).mean()
    cutoff = pd.Series(
        targets - np.timedelta64(horizon + delay, "D"), index=targets, name="weather_cutoff_date"
    )
    aligned = features.reindex(pd.DatetimeIndex(cutoff))
    aligned.index = targets
    return aligned.add_prefix("weather_"), cutoff
