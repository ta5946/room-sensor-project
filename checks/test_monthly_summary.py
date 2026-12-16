"""Checks for the virtual-time daily summary workflow."""
from datetime import date
from pathlib import Path
import tempfile
import unittest

from dashboard_support import chart_columns, read_snapshot, validate_snapshot
from recording import write_snapshot
from run_configuration import load_run_config
from run_monthly import generate_daily_snapshot

ROOT = Path(__file__).resolve().parents[1]


class MonthlySummaryChecks(unittest.TestCase):
    def config(self):
        config = load_run_config(ROOT / "config" / "dashboard_live.json")
        for sensor in config["simulation"]["sensors"]:
            sensor["interval_seconds"] = 6 * 60 * 60
        return config

    def test_virtual_month_is_saved_as_per_channel_daily_ranges(self):
        result = generate_daily_snapshot(
            self.config(), days=2, start_date=date(2026, 1, 1))

        validate_snapshot(result)
        self.assertEqual(result["aggregation"]["period"], "day")
        self.assertEqual(result["aggregation"]["start_date"], "2026-01-01")
        self.assertEqual(result["aggregation"]["end_date_exclusive"], "2026-01-03")
        self.assertEqual(result["aggregation"]["readings_simulated"], 28)
        self.assertEqual(len(result["channels"]), 4)
        for channel in result["channels"]:
            self.assertEqual(channel["summary"]["count"], 2)
            self.assertEqual(channel["readings_simulated"], 7)
            self.assertEqual(
                [point["time"] for point in channel["points"]],
                ["2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"])
            for point, expected_count in zip(channel["points"], (3, 4)):
                self.assertEqual(point["sample_count"], expected_count)
                self.assertLessEqual(point["minimum"], point["value"])
                self.assertLessEqual(point["value"], point["maximum"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "monthly.latest.json"
            write_snapshot(path, result)
            loaded = read_snapshot(path)
        columns = chart_columns(loaded)
        self.assertEqual(columns["Daily samples"], [3, 4])
        self.assertEqual(len(columns["Daily minimum"]), 2)
        self.assertEqual(len(columns["Daily maximum"]), 2)

    def test_invalid_daily_ranges_are_rejected(self):
        snapshot = generate_daily_snapshot(
            self.config(), days=1, start_date=date(2026, 1, 1))
        snapshot["points"][0]["maximum"] = snapshot["points"][0]["value"] - 1
        with self.assertRaisesRegex(ValueError, "contain the daily mean"):
            validate_snapshot(snapshot)

    def test_days_must_be_positive(self):
        with self.assertRaisesRegex(ValueError, "positive integer"):
            generate_daily_snapshot(self.config(), days=0)

    def test_daily_temperature_means_vary_across_the_month(self):
        config = self.config()
        temperature = next(
            sensor for sensor in config["simulation"]["sensors"]
            if sensor["metric"] == "temperature" and sensor["room"] == "laboratory")
        temperature["interval_seconds"] = 6 * 60 * 60
        snapshot = generate_daily_snapshot(
            config, days=30, start_date=date(2026, 1, 1))
        lab_temperature = next(
            channel for channel in snapshot["channels"]
            if channel["series"]["room"] == "laboratory"
            and channel["series"]["metric"] == "temperature")
        daily_means = [point["value"] for point in lab_temperature["points"]]

        self.assertEqual(len(daily_means), 30)
        self.assertGreater(max(daily_means) - min(daily_means), 1.0)


if __name__ == "__main__":
    unittest.main()
