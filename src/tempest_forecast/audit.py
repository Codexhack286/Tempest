"""Inspect the raw electricity and weather CSVs without modifying them."""

import argparse
import csv
import json
import math
import tomllib
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ONE_DAY = timedelta(days=1)
ELECTRICITY_FILES = {
    "energy_met_mu": "energy_file",
    "peak_met_mw": "peak_file",
    "peak_unmet_mw": "shortfall_file",
}


def read_observations(
    path: Path, date_column: str, value_columns: list[str] | None = None
) -> tuple[list[str], dict[date, list[dict[str, float | None]]]]:
    observations = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        headers = reader.fieldnames or []
        if len(set(headers)) != len(headers):
            raise ValueError(f"{path}: duplicate column names")
        columns = value_columns if value_columns is not None else [
            name for name in headers if name != date_column
        ]
        missing = set([date_column, *columns]) - set(headers)
        if missing:
            raise ValueError(f"{path}: missing columns {', '.join(sorted(missing))}")
        if not columns:
            raise ValueError(f"{path}: no value columns")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}:{reader.line_num}: unexpected number of fields")
            try:
                day = date.fromisoformat(row[date_column].strip())
                values = {name: parse_number(row[name]) for name in columns}
            except ValueError as error:
                raise ValueError(f"{path}:{reader.line_num}: {error}") from error
            observations[day].append(values)
    if not observations:
        raise ValueError(f"{path}: no data rows")
    return columns, dict(observations)


def parse_number(value: str) -> float | None:
    value = value.strip()
    if not value:
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"non-finite numeric value {value!r}")
    return number


def describe_csv(
    path: Path, date_column: str, value_columns: list[str] | None = None
) -> dict:
    columns, observations = read_observations(path, date_column, value_columns)
    days = sorted(observations)
    duplicates = [day for day in days if len(observations[day]) > 1]
    days_by_year = Counter(day.year for day in days)
    gaps = [
        {
            "start": (previous + ONE_DAY).isoformat(),
            "end": (following - ONE_DAY).isoformat(),
            "days": (following - previous).days - 1,
        }
        for previous, following in zip(days, days[1:])
        if following - previous > ONE_DAY
    ]
    field_audits = {}
    for column in columns:
        counts = dict.fromkeys(["missing_rows", "zero_rows", "negative_rows"], 0)
        missing_by_year = Counter()
        conflict_dates = []
        for day, rows in observations.items():
            present = set()
            for row in rows:
                value = row[column]
                if value is None:
                    counts["missing_rows"] += 1
                    missing_by_year[day.year] += 1
                    continue
                counts["zero_rows"] += value == 0
                counts["negative_rows"] += value < 0
                present.add(value)
            if len(present) > 1:
                conflict_dates.append(day.isoformat())
        field_audits[column] = {
            **counts,
            "missing_rows_by_year": dict(sorted(missing_by_year.items())),
            "conflicting_dates": sorted(conflict_dates),
        }

    return {
        "file": path.name,
        "raw_rows": sum(map(len, observations.values())),
        "unique_dates": len(days),
        "first_date": days[0].isoformat(),
        "last_date": days[-1].isoformat(),
        "duplicate_dates": len(duplicates),
        "excess_duplicate_rows": sum(len(observations[day]) - 1 for day in duplicates),
        "missing_calendar_dates": sum(gap["days"] for gap in gaps),
        "unique_dates_by_year": dict(sorted(days_by_year.items())),
        "calendar_gaps": gaps,
        "fields": field_audits,
    }


def audit_data(config_path: Path) -> dict:
    with config_path.open("rb") as source:
        data_config = tomllib.load(source)["data"]
    raw_dir = config_path.parent.parent / data_config["raw_dir"]
    electricity = {
        metric: describe_csv(raw_dir / data_config[file_key], "Date", data_config["states"])
        for metric, file_key in ELECTRICITY_FILES.items()
    }
    report: dict = {
        "electricity": electricity,
        "weather": describe_csv(raw_dir / data_config["weather_file"], "date"),
    }
    if "weather_files" in data_config:
        report["weather_by_state"] = {
            state: describe_csv(raw_dir / filename, "date")
            for state, filename in data_config["weather_files"].items()
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--output", type=Path, default=None, help="Write a JSON report to this path.")
    args = parser.parse_args()
    try:
        report = json.dumps(audit_data(args.config), indent=2) + "\n"
        if args.output is None:
            print(report, end="")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(report, encoding="utf-8")
    except (csv.Error, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Audit failed: {error}\n")


if __name__ == "__main__":
    main()
