"""Generate a virtual-time monthly summary for the read-only dashboard."""
import argparse
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from typing import Optional

from analysis import extended_summary
from calibration import calibrate_reading
from dashboard_support import MAX_SNAPSHOT_BYTES, read_snapshot, validate_snapshot
from records import UNITS
from recording import write_snapshot
from run_configuration import load_run_config
from simulation import simulate_sensors
from trend_analysis import add_trends

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config" / "dashboard_live.json"
DEFAULT_OUTPUT = ROOT / "output" / "monthly_summary.latest.json"


class VirtualClock:
    """Advance simulated time immediately while preserving the normal scheduler."""

    def __init__(self, start: datetime):
        self.start = start
        self.elapsed = 0.0

    def __call__(self) -> float:
        return self.elapsed

    def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("Virtual time cannot move backwards.")
        self.elapsed += seconds

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.elapsed)


@dataclass
class DailyAggregate:
    count: int = 0
    mean: float = 0.0
    minimum: Optional[float] = None
    maximum: Optional[float] = None

    def add(self, value: float) -> None:
        self.count += 1
        self.mean += (value - self.mean) / self.count
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)


def generate_daily_snapshot(config: dict, days: int = 30,
                            start_date: Optional[date] = None) -> dict:
    """Simulate a finite period and retain daily calibrated summaries per channel."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError("days must be a positive integer.")
    if start_date is None:
        start_date = datetime.now(timezone.utc).date() - timedelta(days=days)
    if not isinstance(start_date, date) or isinstance(start_date, datetime):
        raise ValueError("start_date must be a calendar date.")
    if config.get("mode") != "simulation":
        raise ValueError("Monthly summaries require a simulation configuration.")

    start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=days)
    duration_seconds = days * 24 * 60 * 60
    clock = VirtualClock(start)
    sensors = config["simulation"]["sensors"]
    keys = ("room", "sensor_id", "metric")
    daily: dict = {}
    readings_simulated = 0
    source = simulate_sensors(sensors, clock=clock, sleep=clock.sleep, now=clock.now)
    try:
        while True:
            raw = next(source)
            if clock() >= duration_seconds:
                break
            reading = (calibrate_reading(
                raw, config["calibration"]["scale"], config["calibration"]["offset"])
                if config["calibration"]["enabled"] else raw)
            identity = tuple(reading[key] for key in keys)
            sample_date = datetime.fromisoformat(reading["time"]).date()
            aggregate = daily.setdefault(identity, {}).setdefault(sample_date, DailyAggregate())
            aggregate.add(reading["value"])
            readings_simulated += 1
    finally:
        source.close()

    metadata = {
        "period": "day",
        "statistic": "mean",
        "range": "minimum to maximum",
        "start_date": start.date().isoformat(),
        "end_date_exclusive": end.date().isoformat(),
        "days_requested": days,
        "readings_simulated": readings_simulated,
    }
    channels = []
    for sensor in sensors:
        identity = tuple(sensor[key] for key in keys)
        selection = {key: sensor[key] for key in keys}
        points = []
        for sample_date, aggregate in sorted(daily.get(identity, {}).items()):
            point_time = datetime.combine(
                sample_date, time.min, tzinfo=timezone.utc).isoformat()
            points.append({
                "time": point_time,
                "value": aggregate.mean,
                "minimum": aggregate.minimum,
                "maximum": aggregate.maximum,
                "sample_count": aggregate.count,
            })
        document = {
            "series": {**selection, "unit": UNITS[sensor["metric"]]},
            "points": points,
            "summary": extended_summary([point["value"] for point in points]),
            "window_capacity": days,
            "calibration_applied": config["calibration"]["enabled"],
            "calibration": config["calibration"].copy(),
            "status": "completed",
            "source_mode": "demo",
            "started_at": start.isoformat(),
            "published_at": end.isoformat(),
            "aggregation": metadata.copy(),
            "readings_simulated": sum(
                aggregate.count for aggregate in daily.get(identity, {}).values()),
        }
        channels.append(add_trends(
            document, config["visualisation"]["moving_average_samples"]))

    selected = tuple(config["selection"][key] for key in keys)
    selected_document = next(
        channel for channel in channels
        if tuple(channel["series"][key] for key in keys) == selected)
    return {**selected_document, "channels": channels}


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.") from error


def main(argv=None) -> Path:
    parser = argparse.ArgumentParser(
        description="Generate a virtual-time daily summary for the Streamlit dashboard.")
    parser.add_argument(
        "config", nargs="?", type=Path, default=DEFAULT_CONFIG,
        help="simulation config (default: config/dashboard_live.json)")
    parser.add_argument("--days", type=int, default=30,
                        help="number of UTC days to simulate (default: 30)")
    parser.add_argument("--start-date", type=_iso_date,
                        help="first UTC date; default is the most recent complete days")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="dashboard snapshot path (default: output/monthly_summary.latest.json)")
    args = parser.parse_args(argv)

    config_path = args.config.resolve()
    config = load_run_config(config_path)
    if config["mode"] != "simulation":
        parser.error("the configuration must use mode 'simulation'")
    if args.days < 1:
        parser.error("--days must be a positive integer")
    output_path = args.output.resolve()
    if output_path == config_path:
        parser.error("the output path must not overwrite the configuration file")

    snapshot = generate_daily_snapshot(config, args.days, args.start_date)
    validate_snapshot(snapshot)
    encoded_size = len((json.dumps(
        snapshot, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
    if encoded_size > MAX_SNAPSHOT_BYTES:
        parser.error(
            f"generated snapshot exceeds the dashboard's {MAX_SNAPSHOT_BYTES}-byte size limit")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_snapshot(output_path, snapshot)
    # Read back through the same boundary used by Streamlit before reporting success.
    read_snapshot(output_path)
    print(f"Monthly summary: {output_path}")
    print(f"Dashboard: python -m streamlit run dashboard.py --server.address=127.0.0.1")
    return output_path


if __name__ == "__main__":
    main()
