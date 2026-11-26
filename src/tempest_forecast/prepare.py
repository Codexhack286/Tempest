"""Build one quality-flagged electricity record per configured state and day."""

import argparse
import csv
import tomllib
from datetime import date
from pathlib import Path

from .audit import ELECTRICITY_FILES, ONE_DAY, read_observations

DAILY_PATH = Path("data/processed/electricity_daily.csv")


def resolve_value(
    rows: list[dict[str, float | None]], state: str
) -> tuple[float | None, str]:
    if not rows:
        return None, "missing_date"
    values = {row[state] for row in rows if row[state] is not None}
    if not values:
        return None, "missing_value"
    if len(values) > 1:
        return None, "conflict"
    return values.pop(), "duplicate_resolved" if len(rows) > 1 else "observed"


def prepare_daily(config_path: Path) -> list[dict]:
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))["data"]
    states = config["states"]
    if not states or len(states) != len(set(states)):
        raise ValueError("Data config requires a nonempty list of distinct states")
    raw_dir = config_path.parent.parent / config["raw_dir"]
    observations = {
        metric: read_observations(raw_dir / config[file_key], "Date", states)[1]
        for metric, file_key in ELECTRICITY_FILES.items()
    }
    start = min(min(series) for series in observations.values())
    end = max(max(series) for series in observations.values())
    return [
        daily_record(state, start + offset * ONE_DAY, observations)
        for state in states
        for offset in range((end - start).days + 1)
    ]


def daily_record(state: str, day: date, observations: dict) -> dict:
    record = {"state": state, "date": day}
    for metric, series in observations.items():
        value, status = resolve_value(series.get(day, []), state)
        record[metric] = value
        record[f"{metric}_status"] = status
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/karnataka.toml"))
    parser.add_argument("--output", type=Path, default=DAILY_PATH)
    args = parser.parse_args()
    try:
        rows = prepare_daily(args.config)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    except (csv.Error, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"Preparation failed: {error}\n")
    print(f"Wrote {len(rows):,} state-day records to {args.output}")


if __name__ == "__main__":
    main()
