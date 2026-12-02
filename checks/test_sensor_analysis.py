"""Checks for sensor_analysis.py (team plan, step 2). Pure data, no files."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sensor_analysis import (add_sensor_analysis, analyse_series, comfort_index,
                             data_quality, detect_anomalies, forecast, histogram,
                             sudden_change_alerts, threshold_alerts)

START = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


def series(values, seconds=1.0):
    """Points spaced `seconds` apart, like the simulator's published window."""
    return [{"time": (START + timedelta(seconds=i * seconds)).isoformat(), "value": v}
            for i, v in enumerate(values)]


def noisy(count=60, mean=21.0, sd=0.25, seed=42):
    rng = random.Random(seed)
    return [rng.gauss(mean, sd) for _ in range(count)]


class HistogramTests(unittest.TestCase):
    def test_counts_every_value_including_maximum(self):
        result = histogram([1, 2, 3, 4, 5], bins=2)
        self.assertEqual(result["bin_edges"], [1, 3, 5])
        self.assertEqual(result["counts"], [2, 3])
        self.assertEqual(sum(result["counts"]), 5)

    def test_empty_and_constant_series(self):
        self.assertEqual(histogram([]), {"bin_edges": [], "counts": []})
        self.assertEqual(histogram([20.0, 20.0]), {"bin_edges": [20.0, 20.0], "counts": [2]})

    def test_rejects_invalid_bins(self):
        for bins in (0, -1, True, 2.5):
            with self.assertRaises(ValueError):
                histogram([1, 2], bins=bins)


class AnomalyTests(unittest.TestCase):
    def test_simulated_spike_is_flagged(self):
        values = noisy()
        values[30] += 5.0  # a spike of 20 noise standard deviations
        result = detect_anomalies(series(values))
        self.assertEqual([a["time"] for a in result["anomalies"]], [series(values)[30]["time"]])
        self.assertTrue(result["flags"][30])
        self.assertEqual(sum(result["flags"]), 1)

    def test_plain_noise_and_steady_trend_have_no_anomalies(self):
        # Bounded wiggle: no point is far from the trend. (Gaussian noise alone can
        # pass 3 SD now and then: about 0.3% of points, i.e. a rare false alarm.)
        wiggle = [21.0 + (0.2 if i % 2 else -0.2) for i in range(60)]
        self.assertEqual(detect_anomalies(series(wiggle))["anomalies"], [])
        rising = [20 + 0.01 * i for i in range(60)]  # perfect line: residual SD 0
        self.assertEqual(detect_anomalies(series(rising))["anomalies"], [])

    def test_too_few_points_judges_nothing(self):
        result = detect_anomalies(series([20.0, 30.0]))
        self.assertEqual(result["residuals"], [None, None])
        self.assertIsNone(result["residual_sd"])
        self.assertEqual(detect_anomalies([])["anomalies"], [])

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            detect_anomalies(series([1, float("nan"), 2]))
        with self.assertRaises(ValueError):
            detect_anomalies(list(reversed(series([1, 2, 3]))))
        with self.assertRaises(ValueError):
            detect_anomalies(series([1, 2, 3]), threshold_sd=0)


class AlertAndComfortTests(unittest.TestCase):
    def test_too_low_and_too_high_temperatures(self):
        result = threshold_alerts(series([17.0, 21.0, 27.0]), low=18, high=26)
        self.assertEqual([a["level"] for a in result["alerts"]], ["low", "high"])
        self.assertEqual((result["low_count"], result["high_count"]), (1, 1))
        self.assertEqual(result["current_level"], "high")
        self.assertIsNone(threshold_alerts([], 18, 26)["current_level"])

    def test_limits_at_the_edge_are_normal(self):
        self.assertEqual(threshold_alerts(series([18.0, 26.0]), 18, 26)["alerts"], [])
        with self.assertRaises(ValueError):
            threshold_alerts([], 26, 18)

    def test_comfort_score_and_state(self):
        result = comfort_index([19.0, 21.0, 22.0, 25.0], 20, 24)
        self.assertEqual(result["score"], 50.0)
        self.assertEqual(result["state"], "warm")
        self.assertEqual(comfort_index([19.0], 20, 24)["state"], "cold")
        self.assertEqual(comfort_index([22.0], 20, 24)["state"], "comfortable")
        self.assertIsNone(comfort_index([], 20, 24)["score"])

    def test_sudden_change_alert(self):
        points = series([21.0, 21.1, 24.0, 23.9])  # +2.9 C between two readings
        result = sudden_change_alerts(points, max_jump=1.5)
        self.assertEqual([a["time"] for a in result["alerts"]], [points[2]["time"]])
        self.assertAlmostEqual(result["largest_jump"], 2.9)
        self.assertIsNone(sudden_change_alerts([], 1.5)["largest_jump"])

    def test_normal_noise_raises_no_sudden_change(self):
        self.assertEqual(sudden_change_alerts(series(noisy()), 1.5)["alerts"], [])

class ForecastAndQualityTests(unittest.TestCase):
    def test_forecast_extends_the_trend(self):
        points = series([20.0, 20.5, 21.0], seconds=60)  # +0.5 C per minute
        result = forecast(points, minutes_ahead=2)
        self.assertAlmostEqual(result["value"], 22.0)
        self.assertEqual(result["time"], (START + timedelta(minutes=4)).isoformat())
        self.assertIsNone(forecast(series([20.0]))["value"])

    def test_missing_readings_are_counted(self):
        points = series([20.0] * 4, seconds=1)
        points.append({"time": (START + timedelta(seconds=9)).isoformat(), "value": 20.0})
        result = data_quality(points, expected_interval_seconds=1.0)
        self.assertEqual(result["gap_count"], 1)
        self.assertEqual(result["largest_gap_seconds"], 6.0)
        self.assertAlmostEqual(result["completeness_percent"], 50.0)
        self.assertIsNone(data_quality(points, None)["gap_count"])


class AnalyseSeriesTests(unittest.TestCase):
    def test_temperature_has_every_part_and_is_json_ready(self):
        result = analyse_series(series(noisy()), "temperature", expected_interval_seconds=1.0)
        for name in ("statistics", "distribution", "anomalies", "alerts", "comfort",
                     "sudden_changes", "forecast", "data_quality"):
            self.assertIsNotNone(result[name], name)
        self.assertEqual(result["statistics"]["count"], 60)
        self.assertEqual(sum(result["distribution"]["counts"]), 60)
        json.dumps(result, allow_nan=False)

    def test_metric_without_limits_and_custom_limits(self):
        result = analyse_series(series([1010.0, 1011.0, 1012.0]), "pressure")
        self.assertIsNone(result["alerts"])
        self.assertIsNone(result["comfort"])
        custom = analyse_series(series([25.0]), "temperature", limits={"high": 24.0})
        self.assertEqual(custom["alerts"]["current_level"], "high")

    def test_empty_window_before_the_first_reading(self):
        result = analyse_series([], "temperature")
        self.assertEqual(result["statistics"]["count"], 0)
        self.assertIsNone(result["comfort"]["score"])
        self.assertIsNone(result["forecast"]["value"])


class DocumentTests(unittest.TestCase):
    def snapshot(self):
        return {"series": {"room": "laboratory", "sensor_id": "station-01",
                           "metric": "temperature", "unit": "C"},
                "points": series(noisy(20)), "expected_interval_seconds": 1.0}

    def test_adds_field_without_changing_input(self):
        original = self.snapshot()
        before = json.dumps(original, sort_keys=True)
        result = add_sensor_analysis(original)
        self.assertEqual(json.dumps(original, sort_keys=True), before)
        self.assertEqual(result["sensor_analysis"]["metric"], "temperature")
        self.assertEqual(result["points"], original["points"])

    def test_channel_items_are_analysed(self):
        document = self.snapshot()
        document["channels"] = [
            {"series": {"metric": "humidity", "unit": "%"}, "points": series([45.0, 75.0])}]
        result = add_sensor_analysis(document)
        humidity = result["channels"][0]["sensor_analysis"]
        self.assertEqual(humidity["alerts"]["current_level"], "high")
        self.assertNotIn("sensor_analysis", document["channels"][0])

    def test_dashboard_still_accepts_the_document(self):
        from dashboard_support import validate_snapshot
        from analysis import extended_summary
        document = self.snapshot()
        document.update(summary=extended_summary([p["value"] for p in document["points"]]),
                        status="running", source_mode="simulation")
        validate_snapshot(add_sensor_analysis(document))

    def test_simulation_publishes_sensor_analysis(self):
        """End to end: a short real simulation writes the analysis into latest.json."""
        from contextlib import redirect_stdout
        import io
        from run_configuration import load_run_config
        from run_stream import run_simulation
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "config" / "simulation_quick.json").read_text(encoding="utf-8"))
        config["simulation"]["sensors"][0]["interval_seconds"] = 0.02
        config["recording"]["directory"] = "sessions"
        config["logging"]["path"] = "simulation.log"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                session = run_simulation(load_run_config(path))
            latest = json.loads((session / "latest.json").read_text(encoding="utf-8"))
        analysis = latest["sensor_analysis"]
        self.assertEqual(analysis["metric"], "temperature")
        self.assertEqual(analysis["statistics"]["count"], len(latest["points"]))
        self.assertEqual(analysis["statistics"], latest["summary"])
        self.assertIn(analysis["comfort"]["state"], {"cold", "comfortable", "warm"})

    def test_simulation_analyses_every_sensor_in_channels(self):
        """Each published sensor carries its own analysis, not the selected one's."""
        from contextlib import redirect_stdout
        import io
        from run_configuration import load_run_config
        from run_stream import run_simulation
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "config" / "simulation_quick.json").read_text(encoding="utf-8"))
        temperature = config["simulation"]["sensors"][0]
        temperature["interval_seconds"] = 0.02
        config["simulation"]["sensors"].append(
            dict(temperature, metric="humidity", mean=45.0, noise_std=1.0, seed=43))
        config["recording"]["directory"] = "sessions"
        config["logging"]["path"] = "simulation.log"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                session = run_simulation(load_run_config(path))
            latest = json.loads((session / "latest.json").read_text(encoding="utf-8"))
        items = {item["series"]["metric"]: item for item in latest["channels"]}
        self.assertEqual(set(items), {"temperature", "humidity"})
        for metric, item in items.items():
            self.assertEqual(item["sensor_analysis"]["metric"], metric)
            self.assertEqual(item["sensor_analysis"]["statistics"], item["summary"])
        self.assertEqual(latest["sensor_analysis"], items["temperature"]["sensor_analysis"])

if __name__ == "__main__":
    unittest.main()
