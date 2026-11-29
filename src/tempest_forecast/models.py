"""Model registry and validation-based hyperparameter selection."""

from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.compose import TransformedTargetRegressor
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

RIDGE_ALPHAS = (0.1, 1.0, 10.0, 100.0)
DEFAULT_MODEL_NAMES = ("ridge", "ridge_hist_gb", "hist_gb", "random_forest", "mlp")


class RidgeResidualRegressor(BaseEstimator, RegressorMixin):
    """Two-stage estimator: linear Ridge trend/autoregression + tree residual correction."""

    def __init__(
        self,
        ridge_alpha: float = 10.0,
        max_depth: int = 3,
        learning_rate: float = 0.03,
        min_samples_leaf: int = 30,
        l2_regularization: float = 5.0,
        max_iter: int = 200,
        random_state: int = 42,
    ):
        self.ridge_alpha = ridge_alpha
        self.max_depth = max_depth
        self.learning_rate = learning_rate
        self.min_samples_leaf = min_samples_leaf
        self.l2_regularization = l2_regularization
        self.max_iter = max_iter
        self.random_state = random_state

    def fit(self, X, y):
        self.linear_ = make_pipeline(StandardScaler(), Ridge(alpha=self.ridge_alpha))
        self.linear_.fit(X, y)
        residuals = np.asarray(y, dtype=float) - self.linear_.predict(X)
        self.residual_ = HistGradientBoostingRegressor(
            max_depth=self.max_depth,
            learning_rate=self.learning_rate,
            min_samples_leaf=self.min_samples_leaf,
            l2_regularization=self.l2_regularization,
            max_iter=self.max_iter,
            random_state=self.random_state,
        )
        self.residual_.fit(X, residuals)
        return self

    def predict(self, X):
        return self.linear_.predict(X) + self.residual_.predict(X)


@dataclass(frozen=True)
class ModelSpec:
    """Factory and hyperparameter grid for a forecasting regressor."""

    name: str
    builder: Callable[[dict[str, Any]], Any]
    param_grid: tuple[dict[str, Any], ...]


def _build_ridge(params: dict[str, Any]):
    return make_pipeline(StandardScaler(), Ridge(**params))


def _build_ridge_hist_gb(params: dict[str, Any]):
    return RidgeResidualRegressor(**params)


def _build_hist_gb(params: dict[str, Any]):
    return HistGradientBoostingRegressor(random_state=42, max_iter=200, **params)


def _build_random_forest(params: dict[str, Any]):
    return RandomForestRegressor(random_state=42, n_jobs=1, **params)


def _build_mlp(params: dict[str, Any]):
    pipeline = make_pipeline(
        StandardScaler(),
        MLPRegressor(
            random_state=42,
            solver="adam",
            learning_rate_init=0.005,
            max_iter=500,
            tol=1e-4,
            early_stopping=True,
            validation_fraction=0.15,
            n_iter_no_change=20,
            **params,
        ),
    )
    return TransformedTargetRegressor(regressor=pipeline, transformer=StandardScaler())


MODEL_REGISTRY: dict[str, ModelSpec] = {
    "ridge": ModelSpec(
        name="ridge",
        builder=_build_ridge,
        param_grid=tuple({"alpha": alpha} for alpha in RIDGE_ALPHAS),
    ),
    "ridge_hist_gb": ModelSpec(
        name="ridge_hist_gb",
        builder=_build_ridge_hist_gb,
        param_grid=(
            {"ridge_alpha": 1.0, "max_depth": 3, "learning_rate": 0.03, "min_samples_leaf": 30, "l2_regularization": 5.0},
            {"ridge_alpha": 10.0, "max_depth": 3, "learning_rate": 0.03, "min_samples_leaf": 30, "l2_regularization": 5.0},
            {"ridge_alpha": 10.0, "max_depth": 4, "learning_rate": 0.05, "min_samples_leaf": 20, "l2_regularization": 2.0},
            {"ridge_alpha": 100.0, "max_depth": 3, "learning_rate": 0.03, "min_samples_leaf": 30, "l2_regularization": 5.0},
        ),
    ),
    "hist_gb": ModelSpec(
        name="hist_gb",
        builder=_build_hist_gb,
        param_grid=(
            {"max_depth": 3, "learning_rate": 0.05, "min_samples_leaf": 20, "l2_regularization": 1.0},
            {"max_depth": 4, "learning_rate": 0.05, "min_samples_leaf": 20, "l2_regularization": 1.0},
            {"max_depth": 5, "learning_rate": 0.03, "min_samples_leaf": 30, "l2_regularization": 5.0},
            {"max_depth": 4, "learning_rate": 0.08, "min_samples_leaf": 15, "l2_regularization": 0.1},
        ),
    ),
    "random_forest": ModelSpec(
        name="random_forest",
        builder=_build_random_forest,
        param_grid=(
            {"n_estimators": 150, "max_depth": 6, "min_samples_leaf": 10},
            {"n_estimators": 150, "max_depth": 10, "min_samples_leaf": 5},
            {"n_estimators": 200, "max_depth": 8, "min_samples_leaf": 20},
            {"n_estimators": 200, "max_depth": None, "min_samples_leaf": 10},
        ),
    ),
    "mlp": ModelSpec(
        name="mlp",
        builder=_build_mlp,
        param_grid=(
            {"hidden_layer_sizes": (32,), "alpha": 1.0},
            {"hidden_layer_sizes": (32, 16), "alpha": 1.0},
            {"hidden_layer_sizes": (32, 16), "alpha": 10.0},
            {"hidden_layer_sizes": (64, 32), "alpha": 10.0},
        ),
    ),
}


def available_models() -> list[str]:
    return list(MODEL_REGISTRY)


def get_model_spec(name: str) -> ModelSpec:
    if name not in MODEL_REGISTRY:
        supported = ", ".join(MODEL_REGISTRY)
        raise ValueError(f"Unknown model {name!r}; expected one of: {supported}")
    return MODEL_REGISTRY[name]


def _param_label(params: dict[str, Any]) -> str:
    if list(params) == ["alpha"] and isinstance(params["alpha"], (int, float)):
        return str(params["alpha"])
    return ", ".join(f"{key}={value}" for key, value in params.items())


def fit_estimator(name: str, train: pd.DataFrame, columns: list[str], params: dict[str, Any]):
    spec = get_model_spec(name)
    estimator = spec.builder(params)
    return estimator.fit(train[columns], train["actual"])


def predict_values(
    estimator, frame: pd.DataFrame, columns: list[str], *, clip_non_negative: bool = False
) -> np.ndarray:
    values = np.asarray(estimator.predict(frame[columns]), dtype=float)
    if clip_non_negative:
        values = np.maximum(values, 0.0)
    return values


def select_model(
    name: str,
    train: pd.DataFrame,
    tuning: pd.DataFrame,
    columns: list[str],
    score_fn: Callable[[pd.Series, pd.Series], dict[str, float]],
    *,
    clip_non_negative: bool = False,
) -> tuple[dict[str, Any], Any, dict[Any, float]]:
    """Tune hyperparameters on validation paired MAE and return best params and model."""
    spec = get_model_spec(name)
    candidates: dict[Any, float] = {}
    fitted: dict[Any, tuple[dict[str, Any], Any]] = {}
    for params in spec.param_grid:
        estimator = fit_estimator(name, train, columns, params)
        predictions = pd.Series(
            predict_values(estimator, tuning, columns, clip_non_negative=clip_non_negative),
            index=tuning.index,
        )
        key = params["alpha"] if name == "ridge" else _param_label(params)
        candidates[key] = score_fn(tuning["actual"], predictions)["mae"]
        fitted[key] = (params, estimator)
    best_key = min(candidates, key=candidates.__getitem__)
    best_params, best_estimator = fitted[best_key]
    return best_params, best_estimator, candidates
