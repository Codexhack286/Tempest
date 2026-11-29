"""Local HTTP server and JSON/CSV API backing the Tempest web UI."""

import argparse
import csv
import functools
import io
import json
import math
import os
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parents[2]
UI_DIR = Path(__file__).resolve().parent / "web"
REPORTS_DIR = ROOT_DIR / "reports"
DATA_DIR = ROOT_DIR / "data"

ALL_STATES = [
    "Karnataka",
    "Rajasthan",
    "Kerala",
    "Uttar Pradesh",
    "Assam",
    "Maharashtra",
    "West Bengal",
]
ALL_TARGETS = ["energy_met_mu", "peak_met_mw", "peak_unmet_mw"]
ALL_HORIZONS = [1, 7, 14]
ALL_VARIANTS = ["load_only", "weather_delay_0", "weather_delay_1", "weather_delay_2"]
ALL_MODELS = [
    "persistence",
    "same_weekday",
    "ridge",
    "ridge_hist_gb",
    "hist_gb",
    "random_forest",
    "mlp",
]
TRAINABLE_MODELS = ["ridge", "ridge_hist_gb", "hist_gb", "random_forest", "mlp"]

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict] = {}


def _state_slug(state: str) -> str:
    return state.strip().lower().replace(" ", "_")


def _safe_float(value) -> float | None:
    if value is None or value == "":
        return None
    num = float(value)
    return num if math.isfinite(num) else None


def _safe_int(value) -> int | None:
    if value is None or value == "":
        return None
    return int(float(value))


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _read_json(path: Path) -> dict | list:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_experiment_folder(
    state: str, target: str, horizon: int, weather_set: str
) -> tuple[Path | None, Path | None]:
    """Return (experiment_root, horizon_dir) for a state/target/horizon/weather_set."""
    slug = _state_slug(state)
    candidates: list[Path] = []
    if slug == "karnataka" and target == "energy_met_mu" and weather_set == "core":
        candidates.append(REPORTS_DIR / "experiments" / "karnataka_weather")
    candidates.append(REPORTS_DIR / "experiments" / f"{slug}_{target}_{weather_set}_weather")

    for root in candidates:
        if not root.exists():
            continue
        h_dir = root / f"h{horizon}"
        if h_dir.exists() and (h_dir / "comparison.csv").exists():
            return root, h_dir
        if (root / "comparison.csv").exists() and (root / "protocol.json").exists():
            proto = _read_json(root / "protocol.json")
            if int(proto.get("horizon_days", 1)) == int(horizon):
                return root, root
    return None, None


def _available_combinations() -> dict:
    combos = []
    for state in ALL_STATES:
        for target in ALL_TARGETS:
            for weather_set in ("extended", "core"):
                horizons_available = []
                for h in ALL_HORIZONS:
                    _, h_dir = _resolve_experiment_folder(state, target, h, weather_set)
                    if h_dir is not None:
                        horizons_available.append(h)
                if horizons_available:
                    combos.append({
                        "state": state,
                        "target": target,
                        "weather_set": weather_set,
                        "horizons": horizons_available,
                    })

    rolling_dirs = []
    rolling_root = REPORTS_DIR / "experiments" / "karnataka_weather" / "rolling"
    if (rolling_root / "rolling_comparison.csv").exists():
        rolling_dirs.append({
            "state": "Karnataka",
            "target": "energy_met_mu",
            "weather_set": "core",
            "horizon": 1,
            "path": str(rolling_root.relative_to(ROOT_DIR)),
        })
    for exp_dir in sorted((REPORTS_DIR / "experiments").glob("*_weather")) if (REPORTS_DIR / "experiments").exists() else []:
        r_dir = exp_dir / "rolling"
        if r_dir != rolling_root and (r_dir / "rolling_comparison.csv").exists():
            rolling_dirs.append({
                "name": exp_dir.name,
                "path": str(r_dir.relative_to(ROOT_DIR)),
            })

    return {
        "states": ALL_STATES,
        "targets": ALL_TARGETS,
        "horizons": ALL_HORIZONS,
        "weather_sets": ["extended", "core"],
        "models": ALL_MODELS,
        "trainable_models": TRAINABLE_MODELS,
        "variants": ALL_VARIANTS,
        "combinations": combos,
        "rolling": rolling_dirs,
        "audit_available": (REPORTS_DIR / "audit" / "all_states.json").exists()
        or (REPORTS_DIR / "audit" / "karnataka.json").exists(),
        "prepared_available": (DATA_DIR / "processed" / "electricity_daily.csv").exists(),
    }


def _parse_comparison_row(row: dict[str, str]) -> dict:
    return {
        "experiment": row["experiment"],
        "model": row["model"],
        "split": row["split"],
        "group": row["group"],
        "days": int(row["days"]),
        "mae": float(row["mae"]),
        "rmse": float(row["rmse"]),
        "smape_pct": float(row["smape_pct"]),
        "load_only_mae": float(row["load_only_mae"]),
        "same_model_load_only_mae": float(row["same_model_load_only_mae"]),
        "mae_improvement_pct": float(row["mae_improvement_pct"]),
        "weather_gain_pct": float(row["weather_gain_pct"]),
        "horizon_days": int(row.get("horizon_days", 1)),
    }


def _load_comparison_rows(h_dir: Path) -> list[dict]:
    return [_parse_comparison_row(r) for r in _read_csv_rows(h_dir / "comparison.csv")]


def _overview_payload(params: dict[str, list[str]]) -> dict:
    target = params.get("target", ["energy_met_mu"])[0]
    horizon_raw = params.get("horizon", ["1"])[0]
    weather_set = params.get("weather_set", ["extended"])[0]
    split = params.get("split", ["benchmark"])[0]
    group = params.get("group", ["all"])[0]
    metric = params.get("metric", ["mae"])[0]
    if metric not in ("mae", "rmse", "smape_pct"):
        metric = "mae"

    horizon = 1 if horizon_raw == "all" else int(horizon_raw)

    state_rows = []
    horizon_series_by_state = {}
    delay_sensitivity_by_state = {}

    for state in ALL_STATES:
        _, h_dir = _resolve_experiment_folder(state, target, horizon, weather_set)
        if h_dir is not None:
            comp = _load_comparison_rows(h_dir)
            subset = [r for r in comp if r["split"] == split and r["group"] == group]
            ridge_load = next(
                (r for r in subset if r["experiment"] == "load_only" and r["model"] == "ridge"),
                None,
            )
            weather_candidates = [
                r for r in subset if r["experiment"].startswith("weather_delay_")
            ]
            if ridge_load and weather_candidates:
                best = min(weather_candidates, key=lambda r: r[metric])
                # Also get paired / observed target days from metrics JSON
                m_path = h_dir / f"{best['experiment']}_metrics.json"
                observed_days = best["days"]
                if m_path.exists():
                    m_json = _read_json(m_path)
                    observed_days = m_json["folds"][split]["observed_target_days"]
                state_rows.append({
                    "state": state,
                    "horizon_days": horizon,
                    "ridge_mae": ridge_load["mae"],
                    "ridge_rmse": ridge_load["rmse"],
                    "ridge_smape_pct": ridge_load["smape_pct"],
                    "ridge_metric": ridge_load[metric],
                    "best_experiment": best["experiment"],
                    "best_model": best["model"],
                    "best_mae": best["mae"],
                    "best_rmse": best["rmse"],
                    "best_smape_pct": best["smape_pct"],
                    "best_metric": best[metric],
                    "gain_vs_ridge_pct": best["mae_improvement_pct"],
                    "same_model_gain_pct": best["weather_gain_pct"],
                    "paired_days": best["days"],
                    "observed_days": observed_days,
                })

            # Delay sensitivity across load_only, weather_delay_0/1/2 for ridge & ridge_hist_gb
            delay_rows = {}
            for exp_name in ALL_VARIANTS:
                exp_subset = {
                    r["model"]: r for r in subset if r["experiment"] == exp_name
                }
                if exp_subset:
                    delay_rows[exp_name] = exp_subset
            if delay_rows:
                delay_sensitivity_by_state[state] = delay_rows

        # Horizon degradation across 1, 7, 14
        hz_points = []
        for h in ALL_HORIZONS:
            _, dir_h = _resolve_experiment_folder(state, target, h, weather_set)
            if dir_h is None:
                continue
            comp_h = _load_comparison_rows(dir_h)
            sub_h = [r for r in comp_h if r["split"] == split and r["group"] == group]
            entry = {"horizon_days": h}
            for exp_name in ("load_only", "weather_delay_0", "weather_delay_1", "weather_delay_2"):
                for model_name in ("ridge", "ridge_hist_gb", "mlp"):
                    hit = next(
                        (r for r in sub_h if r["experiment"] == exp_name and r["model"] == model_name),
                        None,
                    )
                    if hit:
                        entry[f"{exp_name}__{model_name}"] = hit[metric]
            hz_points.append(entry)
        if hz_points:
            horizon_series_by_state[state] = hz_points

    return {
        "target": target,
        "horizon": horizon_raw,
        "resolved_horizon": horizon,
        "weather_set": weather_set,
        "split": split,
        "group": group,
        "metric": metric,
        "states_table": state_rows,
        "horizon_series_by_state": horizon_series_by_state,
        "delay_sensitivity_by_state": delay_sensitivity_by_state,
    }


def _models_payload(params: dict[str, list[str]]) -> dict:
    state = params.get("state", ["Karnataka"])[0]
    target = params.get("target", ["energy_met_mu"])[0]
    horizon_raw = params.get("horizon", ["1"])[0]
    weather_set = params.get("weather_set", ["extended"])[0]
    split = params.get("split", ["benchmark"])[0]
    group = params.get("group", ["all"])[0]
    variant = params.get("variant", ["weather_delay_0"])[0]

    horizon = 1 if horizon_raw == "all" else int(horizon_raw)

    if state == "All states":
        # Aggregate across all states that have this combination
        per_model_acc: dict[str, list[dict]] = {m: [] for m in ALL_MODELS}
        paired_total = 0
        observed_total = 0
        states_used = []
        for s in ALL_STATES:
            _, h_dir = _resolve_experiment_folder(s, target, horizon, weather_set)
            if h_dir is None:
                continue
            m_path = h_dir / f"{variant}_metrics.json"
            if not m_path.exists():
                continue
            states_used.append(s)
            m_json = _read_json(m_path)
            fold_data = m_json["folds"][split]
            paired_total += int(fold_data["paired_days"])
            observed_total += int(fold_data["observed_target_days"])
            comp_rows = _load_comparison_rows(h_dir)
            comp_map = {
                r["model"]: r
                for r in comp_rows
                if r["experiment"] == variant and r["split"] == split and r["group"] == group
            }
            if group == "all":
                for m_name, scores in fold_data["scores"].items():
                    row = {
                        "model": m_name,
                        "mae": scores["mae"],
                        "rmse": scores["rmse"],
                        "smape_pct": scores["smape_pct"],
                        "scorable_days": fold_data["scorable_days_by_model"].get(m_name, fold_data["paired_days"]),
                        "paired_days": fold_data["paired_days"],
                        "observed_days": fold_data["observed_target_days"],
                        "mae_improvement_pct": comp_map[m_name]["mae_improvement_pct"] if m_name in comp_map else None,
                        "weather_gain_pct": comp_map[m_name]["weather_gain_pct"] if m_name in comp_map else None,
                    }
                    per_model_acc.setdefault(m_name, []).append(row)
            else:
                for m_name, r in comp_map.items():
                    per_model_acc.setdefault(m_name, []).append({
                        "model": m_name,
                        "mae": r["mae"],
                        "rmse": r["rmse"],
                        "smape_pct": r["smape_pct"],
                        "scorable_days": r["days"],
                        "paired_days": r["days"],
                        "observed_days": fold_data["observed_target_days"],
                        "mae_improvement_pct": r["mae_improvement_pct"],
                        "weather_gain_pct": r["weather_gain_pct"],
                    })

        leaderboard = []
        for m_name in ALL_MODELS:
            items = per_model_acc.get(m_name, [])
            if not items:
                continue
            n = len(items)
            leaderboard.append({
                "model": m_name,
                "mae": sum(x["mae"] for x in items) / n,
                "rmse": sum(x["rmse"] for x in items) / n,
                "smape_pct": sum(x["smape_pct"] for x in items) / n,
                "scorable_days": sum(x["scorable_days"] for x in items),
                "paired_days": sum(x["paired_days"] for x in items),
                "observed_days": sum(x["observed_days"] for x in items),
                "mae_improvement_pct": (
                    sum(x["mae_improvement_pct"] for x in items if x["mae_improvement_pct"] is not None) / n
                    if all(x["mae_improvement_pct"] is not None for x in items)
                    else None
                ),
                "weather_gain_pct": (
                    sum(x["weather_gain_pct"] for x in items if x["weather_gain_pct"] is not None) / n
                    if all(x["weather_gain_pct"] is not None for x in items)
                    else None
                ),
            })

        return {
            "available": bool(states_used),
            "state": state,
            "states_included": states_used,
            "target": target,
            "horizon": horizon,
            "weather_set": weather_set,
            "split": split,
            "group": group,
            "variant": variant,
            "paired_days": paired_total,
            "observed_days": observed_total,
            "leaderboard": leaderboard,
            "uncertainty": [],
            "seasons": [],
            "yearly": [],
            "high_load_threshold": None,
            "note": "Aggregated mean across states for the selected variant; select a single state for bootstrap intervals, seasonal threshold, and yearly drilldown.",
        }

    _, h_dir = _resolve_experiment_folder(state, target, horizon, weather_set)
    if h_dir is None:
        return {"available": False, "state": state, "target": target, "horizon": horizon, "weather_set": weather_set}

    comp_rows = _load_comparison_rows(h_dir)
    uncertainty = _read_json(h_dir / "uncertainty.json")
    protocol = _read_json(h_dir / "protocol.json")
    metrics_path = h_dir / f"{variant}_metrics.json"
    if not metrics_path.exists():
        return {"available": False, "state": state, "target": target, "horizon": horizon, "weather_set": weather_set}
    metrics = _read_json(metrics_path)
    load_only_metrics = _read_json(h_dir / "load_only_metrics.json") if (h_dir / "load_only_metrics.json").exists() else metrics

    fold_data = metrics["folds"][split]
    lo_fold = load_only_metrics["folds"][split]
    comp_map = {
        r["model"]: r
        for r in comp_rows
        if r["experiment"] == variant and r["split"] == split and r["group"] == group
    }
    lo_comp_map = {
        r["model"]: r
        for r in comp_rows
        if r["experiment"] == "load_only" and r["split"] == split and r["group"] == group
    }

    # Ridge reference MAE for baseline comparison
    ridge_ref_mae = lo_comp_map["ridge"]["mae"] if "ridge" in lo_comp_map else lo_fold["scores"]["ridge"]["mae"]

    leaderboard = []
    if group == "all":
        for m_name in ALL_MODELS:
            if m_name not in fold_data["scores"]:
                continue
            sc = fold_data["scores"][m_name]
            imp = comp_map[m_name]["mae_improvement_pct"] if m_name in comp_map else (100.0 * (ridge_ref_mae - sc["mae"]) / ridge_ref_mae)
            w_gain = comp_map[m_name]["weather_gain_pct"] if m_name in comp_map else None
            leaderboard.append({
                "model": m_name,
                "mae": sc["mae"],
                "rmse": sc["rmse"],
                "smape_pct": sc["smape_pct"],
                "scorable_days": fold_data["scorable_days_by_model"].get(m_name, fold_data["paired_days"]),
                "paired_days": fold_data["paired_days"],
                "observed_days": fold_data["observed_target_days"],
                "mae_improvement_pct": imp,
                "weather_gain_pct": w_gain,
            })
    else:
        for m_name in ALL_MODELS:
            if m_name not in comp_map:
                continue
            r = comp_map[m_name]
            leaderboard.append({
                "model": m_name,
                "mae": r["mae"],
                "rmse": r["rmse"],
                "smape_pct": r["smape_pct"],
                "scorable_days": r["days"],
                "paired_days": r["days"],
                "observed_days": fold_data["observed_target_days"],
                "mae_improvement_pct": r["mae_improvement_pct"],
                "weather_gain_pct": r["weather_gain_pct"],
            })

    seasons = [
        r for r in comp_rows
        if r["experiment"] == variant and r["split"] == split
    ]

    yearly = []
    for yr, yr_info in sorted(fold_data.get("by_target_year", {}).items()):
        yearly.append({
            "year": yr,
            "calendar_days": yr_info["calendar_days"],
            "observed_target_days": yr_info["observed_target_days"],
            "paired_days": yr_info["paired_days"],
            "scores": yr_info["scores"],
        })

    unc_filtered = [u for u in uncertainty if u["split"] == split]

    return {
        "available": True,
        "state": state,
        "target": target,
        "horizon": horizon,
        "weather_set": weather_set,
        "split": split,
        "group": group,
        "variant": variant,
        "paired_days": fold_data["paired_days"],
        "observed_days": fold_data["observed_target_days"],
        "leaderboard": leaderboard,
        "uncertainty": unc_filtered,
        "seasons": seasons,
        "yearly": yearly,
        "high_load_threshold": protocol.get("high_load_threshold_mu"),
        "target_diagnostics": metrics.get("target_diagnostics", {}),
    }


def _forecast_payload(params: dict[str, list[str]]) -> dict:
    state = params.get("state", ["Karnataka"])[0]
    target = params.get("target", ["energy_met_mu"])[0]
    horizon = int(params.get("horizon", ["1"])[0])
    weather_set = params.get("weather_set", ["extended"])[0]
    split = params.get("split", ["benchmark"])[0]
    date_from = params.get("from", [""])[0]
    date_to = params.get("to", [""])[0]
    model = params.get("model", ["ridge"])[0]

    _, h_dir = _resolve_experiment_folder(state, target, horizon, weather_set)
    if h_dir is None:
        return {"available": False, "state": state, "target": target, "horizon": horizon, "weather_set": weather_set}

    variant_frames: dict[str, dict[str, dict[str, str]]] = {}
    dates_ordered: list[str] = []
    available_models: list[str] = []

    for v in ALL_VARIANTS:
        p_path = h_dir / f"{v}_predictions.csv"
        if not p_path.exists():
            continue
        rows = _read_csv_rows(p_path)
        by_date = {}
        for row in rows:
            if split != "all" and row["split"] != split:
                continue
            d = row["target_date"]
            if date_from and d < date_from:
                continue
            if date_to and d > date_to:
                continue
            by_date[d] = row
        variant_frames[v] = by_date
        if not dates_ordered and by_date:
            dates_ordered = sorted(by_date)
            sample = next(iter(by_date.values()))
            available_models = [m for m in ALL_MODELS if m in sample]

    if not dates_ordered:
        return {"available": False, "state": state, "target": target, "horizon": horizon, "weather_set": weather_set}

    if model not in available_models:
        model = "ridge" if "ridge" in available_models else available_models[0]

    series = []
    for d in dates_ordered:
        base_row = variant_frames.get("load_only", variant_frames[next(iter(variant_frames))])[d]
        entry = {
            "target_date": d,
            "issue_date": base_row["issue_date"],
            "load_cutoff_date": base_row["load_cutoff_date"],
            "actual": _safe_float(base_row["actual"]),
            "persistence": _safe_float(base_row.get("persistence")),
            "persistence_source_date": base_row.get("persistence_source_date") or None,
            "same_weekday": _safe_float(base_row.get("same_weekday")),
            "same_weekday_source_date": base_row.get("same_weekday_source_date") or None,
            "paired": base_row["paired"] == "True",
            "split": base_row["split"],
            "variants": {},
            "weather_cutoffs": {},
        }
        for v, by_date in variant_frames.items():
            v_row = by_date.get(d)
            if not v_row:
                continue
            entry["weather_cutoffs"][v] = v_row.get("weather_cutoff_date") or None
            entry["variants"][v] = {
                m: _safe_float(v_row.get(m)) for m in available_models
            }
        series.append(entry)

    largest_errors = {}
    paired_counts = {}
    for v in variant_frames:
        m_path = h_dir / f"{v}_metrics.json"
        if m_path.exists():
            m_json = _read_json(m_path)
            largest_errors[v] = m_json.get(
                "largest_validation_errors",
                m_json.get("largest_validation_ridge_errors", []),
            )
            if split in m_json.get("folds", {}):
                paired_counts[v] = {
                    "paired_days": m_json["folds"][split]["paired_days"],
                    "observed_days": m_json["folds"][split]["observed_target_days"],
                }

    return {
        "available": True,
        "state": state,
        "target": target,
        "horizon": horizon,
        "weather_set": weather_set,
        "split": split,
        "selected_model": model,
        "available_models": available_models,
        "available_variants": list(variant_frames),
        "paired_counts": paired_counts,
        "largest_validation_errors": largest_errors,
        "series": series,
    }


def _rolling_payload(params: dict[str, list[str]]) -> dict:
    target = params.get("target", ["energy_met_mu"])[0]
    weather_set = params.get("weather_set", ["core"])[0]
    state = params.get("state", ["Karnataka"])[0]

    candidates = []
    if _state_slug(state) == "karnataka" and target == "energy_met_mu" and weather_set == "core":
        candidates.append(REPORTS_DIR / "experiments" / "karnataka_weather" / "rolling")
    candidates.append(
        REPORTS_DIR / "experiments" / f"{_state_slug(state)}_{target}_{weather_set}_weather" / "rolling"
    )
    rolling_dir = next((d for d in candidates if (d / "rolling_comparison.csv").exists()), None)
    if rolling_dir is None:
        return {"available": False, "state": state, "target": target, "weather_set": weather_set}

    comparison = []
    for r in _read_csv_rows(rolling_dir / "rolling_comparison.csv"):
        comparison.append({
            "experiment": r["experiment"],
            "model": r["model"],
            "fold_count": int(r["fold_count"]),
            "pooled_paired_days": int(r["pooled_paired_days"]),
            "pooled_mae": float(r["pooled_mae"]),
            "pooled_rmse": float(r["pooled_rmse"]),
            "pooled_smape_pct": float(r["pooled_smape_pct"]),
            "mean_fold_mae": float(r["mean_fold_mae"]),
            "std_fold_mae": float(r["std_fold_mae"]),
        })

    metrics_by_variant = {}
    for v in ALL_VARIANTS:
        m_path = rolling_dir / f"{v}_rolling_metrics.json"
        if m_path.exists():
            metrics_by_variant[v] = _read_json(m_path)

    # Read rolling predictions grouped by fold_id for lightweight transfer
    preds_by_variant = {}
    for v in ALL_VARIANTS:
        p_path = rolling_dir / f"{v}_rolling_predictions.csv"
        if p_path.exists():
            by_fold: dict[str, list[dict]] = {}
            for r in _read_csv_rows(p_path):
                if r["split"] != "benchmark":
                    continue
                fid = r["fold_id"]
                by_fold.setdefault(fid, []).append({
                    "target_date": r["target_date"],
                    "actual": _safe_float(r["actual"]),
                    "paired": r["paired"] == "True",
                    "persistence": _safe_float(r.get("persistence")),
                    "same_weekday": _safe_float(r.get("same_weekday")),
                    "ridge": _safe_float(r.get("ridge")),
                    "ridge_hist_gb": _safe_float(r.get("ridge_hist_gb")),
                    "hist_gb": _safe_float(r.get("hist_gb")),
                    "random_forest": _safe_float(r.get("random_forest")),
                    "mlp": _safe_float(r.get("mlp")),
                })
            preds_by_variant[v] = by_fold

    return {
        "available": True,
        "state": state,
        "target": target,
        "weather_set": weather_set,
        "comparison": comparison,
        "metrics": metrics_by_variant,
        "predictions_by_variant": preds_by_variant,
    }


def _data_quality_payload(params: dict[str, list[str]]) -> dict:
    state = params.get("state", ["Karnataka"])[0]
    target = params.get("target", ["energy_met_mu"])[0]
    status_filter = params.get("status", ["all"])[0]
    year_filter = params.get("year", ["all"])[0]

    audit_path = REPORTS_DIR / "audit" / "all_states.json"
    if not audit_path.exists():
        audit_path = REPORTS_DIR / "audit" / "karnataka.json"
    audit_data = _read_json(audit_path) if audit_path.exists() else {}

    daily_path = DATA_DIR / "processed" / "electricity_daily.csv"
    status_counts = Counter()
    calendar_rows = []
    filtered_rows = []
    if daily_path.exists():
        status_col = f"{target}_status"
        for r in _read_csv_rows(daily_path):
            if state != "All states" and r["state"] != state:
                continue
            st_val = r[status_col]
            status_counts[st_val] += 1
            calendar_rows.append({
                "state": r["state"],
                "date": r["date"],
                "value": _safe_float(r[target]),
                "status": st_val,
            })
            if (status_filter == "all" or st_val == status_filter) and (
                year_filter == "all" or r["date"].startswith(year_filter)
            ):
                filtered_rows.append({
                    "state": r["state"],
                    "date": r["date"],
                    "value": _safe_float(r[target]),
                    "status": st_val,
                })

    # Compact calendar array when single state selected (up to ~4136 days)
    single_state_calendar = (
        [{"date": r["date"], "status": r["status"], "value": r["value"]} for r in calendar_rows]
        if state != "All states"
        else []
    )

    # Target diagnostics from latest experiment metrics if present
    target_diag = None
    diag_state = "Karnataka" if state == "All states" else state
    _, h_dir = _resolve_experiment_folder(diag_state, target, 1, "extended")
    if h_dir is None:
        _, h_dir = _resolve_experiment_folder(diag_state, target, 1, "core")
    if h_dir is not None and (h_dir / "weather_delay_0_metrics.json").exists():
        target_diag = _read_json(h_dir / "weather_delay_0_metrics.json").get("target_diagnostics")

    return {
        "state": state,
        "target": target,
        "audit": audit_data,
        "status_counts": dict(status_counts),
        "calendar": single_state_calendar,
        "rows": filtered_rows[:500],
        "total_filtered_rows": len(filtered_rows),
        "target_diagnostics": target_diag,
    }


def _protocol_payload(params: dict[str, list[str]]) -> dict:
    state = params.get("state", ["Karnataka"])[0]
    target = params.get("target", ["energy_met_mu"])[0]
    horizon = int(params.get("horizon", ["1"])[0])
    weather_set = params.get("weather_set", ["extended"])[0]
    variant = params.get("variant", ["weather_delay_0"])[0]
    if state == "All states":
        state = "Karnataka"

    _, h_dir = _resolve_experiment_folder(state, target, horizon, weather_set)
    if h_dir is None:
        return {"available": False, "state": state, "target": target, "horizon": horizon, "weather_set": weather_set}

    protocol = _read_json(h_dir / "protocol.json")
    metrics_path = h_dir / f"{variant}_metrics.json"
    if not metrics_path.exists():
        metrics_path = h_dir / "weather_delay_0_metrics.json"
    metrics = _read_json(metrics_path)

    return {
        "available": True,
        "state": state,
        "target": target,
        "horizon": horizon,
        "weather_set": weather_set,
        "variant": variant,
        "protocol": protocol,
        "metrics": metrics,
    }


def _export_payload(params: dict[str, list[str]]) -> tuple[bytes, str, str]:
    kind = params.get("kind", ["comparison"])[0]
    fmt = params.get("format", ["csv"])[0]
    state = params.get("state", ["Karnataka"])[0]
    target = params.get("target", ["energy_met_mu"])[0]
    horizon = int(params.get("horizon", ["1"])[0])
    weather_set = params.get("weather_set", ["extended"])[0]
    variant = params.get("variant", ["weather_delay_0"])[0]
    split = params.get("split", ["all"])[0]
    group = params.get("group", ["all"])[0]

    _, h_dir = _resolve_experiment_folder(
        "Karnataka" if state == "All states" else state, target, horizon, weather_set
    )
    if h_dir is None:
        raise FileNotFoundError("No matching experiment directory found")

    slug = f"{_state_slug(state)}_{target}_h{horizon}_{weather_set}"

    if kind == "comparison":
        rows = _load_comparison_rows(h_dir)
        if split != "all":
            rows = [r for r in rows if r["split"] == split]
        if group != "all":
            rows = [r for r in rows if r["group"] == group]
        if fmt == "json":
            return json.dumps(rows, indent=2).encode("utf-8"), "application/json", f"{slug}_comparison.json"
        buf = io.StringIO()
        if rows:
            writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"{slug}_comparison.csv"

    if kind == "predictions":
        p_path = h_dir / f"{variant}_predictions.csv"
        rows = _read_csv_rows(p_path)
        if split != "all":
            rows = [r for r in rows if r["split"] == split]
        if fmt == "json":
            return json.dumps(rows, indent=2).encode("utf-8"), "application/json", f"{slug}_{variant}_predictions.json"
        buf = io.StringIO()
        if rows:
            writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"{slug}_{variant}_predictions.csv"

    if kind == "metrics":
        bundle = {
            "protocol": _read_json(h_dir / "protocol.json"),
            "uncertainty": _read_json(h_dir / "uncertainty.json"),
            "metrics": {
                v: _read_json(h_dir / f"{v}_metrics.json")
                for v in ALL_VARIANTS
                if (h_dir / f"{v}_metrics.json").exists()
            },
        }
        return json.dumps(bundle, indent=2).encode("utf-8"), "application/json", f"{slug}_summary.json"

    raise ValueError(f"Unknown export kind: {kind}")


def _launch_experiment_job(body: dict) -> str:
    state = str(body.get("state", "Karnataka"))
    target = str(body.get("target", "energy_met_mu"))
    horizons_raw = body.get("horizons", "1")
    weather_features = str(body.get("weather_features", "extended"))
    min_train_years = int(body.get("min_train_years", 3))
    rolling = bool(body.get("rolling", False))
    clip_non_negative = bool(body.get("clip_non_negative", True))
    models_raw = body.get("models") or TRAINABLE_MODELS

    if state not in ALL_STATES:
        raise ValueError(f"Invalid state: {state}")
    if target not in ALL_TARGETS:
        raise ValueError(f"Invalid target: {target}")
    if weather_features not in ("core", "extended"):
        raise ValueError(f"Invalid weather_features: {weather_features}")
    if not 1 <= min_train_years <= 8:
        raise ValueError("min_train_years must be between 1 and 8")

    horizons = [int(h.strip()) for h in str(horizons_raw).split(",") if h.strip()]
    if not horizons or any(h < 1 or h > 30 for h in horizons):
        raise ValueError("Invalid horizons")

    models = [str(m) for m in models_raw if str(m) in TRAINABLE_MODELS]
    if not models:
        raise ValueError("Select at least one valid model")

    cmd = [
        sys.executable,
        "-u",
        "-m",
        "tempest_forecast.experiment",
        "--config",
        "configs/all_states.toml",
        "--state",
        state,
        "--target",
        target,
        "--horizons",
        ",".join(str(h) for h in horizons),
        "--models",
        ",".join(models),
        "--weather-features",
        weather_features,
    ]
    if rolling:
        cmd.extend(["--rolling", "--min-train-years", str(min_train_years)])
    if clip_non_negative:
        cmd.append("--clip-non-negative")

    job_id = uuid.uuid4().hex[:12]
    job = {
        "job_id": job_id,
        "command": " ".join(cmd),
        "status": "running",
        "exit_code": None,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "logs": [],
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    def _runner():
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT_DIR / "src")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                with _JOBS_LOCK:
                    job["logs"].append(line.rstrip("\r\n"))
            code = proc.wait()
            with _JOBS_LOCK:
                job["exit_code"] = code
                job["status"] = "completed" if code == 0 else "failed"
        except Exception as exc:  # pragma: no cover - defensive
            with _JOBS_LOCK:
                job["logs"].append(f"Error: {exc}")
                job["exit_code"] = 1
                job["status"] = "failed"

    threading.Thread(target=_runner, daemon=True).start()
    return job_id


class TempestRequestHandler(SimpleHTTPRequestHandler):
    """Serves tempest-ui static files and /api/* endpoints."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass

    def _send_json(self, payload: dict | list, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, data: bytes, content_type: str, filename: str | None = None) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/catalog":
                return self._send_json(_available_combinations())
            if parsed.path == "/api/overview":
                return self._send_json(_overview_payload(params))
            if parsed.path == "/api/models":
                return self._send_json(_models_payload(params))
            if parsed.path == "/api/forecast":
                return self._send_json(_forecast_payload(params))
            if parsed.path == "/api/rolling":
                return self._send_json(_rolling_payload(params))
            if parsed.path == "/api/data-quality":
                return self._send_json(_data_quality_payload(params))
            if parsed.path == "/api/protocol":
                return self._send_json(_protocol_payload(params))
            if parsed.path == "/api/export":
                data, ctype, fname = _export_payload(params)
                return self._send_bytes(data, ctype, fname)
            if parsed.path.startswith("/api/jobs/"):
                job_id = parsed.path.split("/")[-1]
                with _JOBS_LOCK:
                    job = _JOBS.get(job_id)
                if job is None:
                    return self._send_json({"error": "Job not found"}, HTTPStatus.NOT_FOUND)
                return self._send_json(job)
        except (FileNotFoundError, KeyError, ValueError) as exc:
            return self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/run":
            return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            body = json.loads(raw.decode("utf-8"))
            job_id = _launch_experiment_job(body)
            return self._send_json({"job_id": job_id, "status": "running"}, HTTPStatus.ACCEPTED)
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    handler = functools.partial(TempestRequestHandler)
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = create_server(args.host, args.port)
    print(f"Tempest UI serving at http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

