"""Optional real Streamlit AppTest checks. These do not replace a browser test.

Install requirements-dashboard.txt first. Run from the project folder with:
python -m unittest discover -s browser_checks -p 'test_*.py' -v
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HAS_STREAMLIT = importlib.util.find_spec("streamlit") is not None


def chart_marks(app) -> list:
    """Mark types and shapes of the page's time chart, read from its Vega-Lite spec."""
    spec = json.loads(app.get("vega_lite_chart")[0].proto.spec)
    marks = [layer["mark"] for layer in spec.get("layer", [spec])]
    return [mark.get("shape", mark["type"]) for mark in marks]


@unittest.skipUnless(HAS_STREAMLIT, "Streamlit is not installed; dashboard-runtime checks were not run.")
class DashboardAppTests(unittest.TestCase):
    def setUp(self):
        from dashboard_support import chart_columns, read_snapshot
        try:
            chart_columns(read_snapshot(ROOT / "data/dashboard_demo.json"))
        except NotImplementedError as error:
            self.skipTest(str(error))
        from streamlit.testing.v1 import AppTest
        self.app = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=15)

    def test_demo_draws_metrics_without_an_exception(self):
        app = self.app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.metric), 6)
        self.assertEqual(app.metric[2].value, "60")
        self.assertEqual(app.metric[4].value, "—")  # the demo has no sensor_analysis
        self.assertEqual(app.metric[5].value, "—")  # ... and no prediction

    def test_pause_keeps_loaded_view(self):
        app = self.app.run()
        values = [m.value for m in app.metric]
        app.checkbox(key="paused").check().run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual([m.value for m in app.metric], values)
        self.assertTrue(any("paused" in text.value.lower() for text in app.info))

    def test_display_options_do_not_change_statistical_values(self):
        app = self.app.run()
        values = [m.value for m in app.metric]
        app.checkbox(key="show_average").uncheck().run()
        app.checkbox(key="show_trend").uncheck().run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual([m.value for m in app.metric], values)

    def test_live_series_selector_switches_channel(self):
        from dashboard_support import read_snapshot
        from sensor_analysis import add_sensor_analysis, predict_next
        document = read_snapshot(ROOT / "data/dashboard_demo.json")
        second = deepcopy(document)  # an older channel without analysis or prediction
        second["series"] = {"room": "office", "sensor_id": "station-02",
                            "metric": "temperature", "unit": "C"}
        document = add_sensor_analysis(document)
        document["prediction"] = predict_next(document["points"], 5.0)
        document["channels"] = [deepcopy(document), second]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            app = self.app.run()
            app.selectbox(key="snapshot_choice").select("Custom path").run()
            app.text_input(key="snapshot_path").input(str(path)).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.subheader[0].value,
                             "laboratory / station-01 / temperature")
            self.assertNotEqual(app.metric[4].value, "—")

            selector_key = f"series_selection:{path.resolve()}"
            app.selectbox(key=selector_key).select_index(1).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.subheader[0].value,
                             "office / station-02 / temperature")
            self.assertEqual(app.metric[4].value, "—")  # not the first channel's analysis
            self.assertEqual(app.metric[5].value, "—")  # nor its prediction

    def test_published_spike_is_flagged(self):
        from dashboard_support import read_snapshot
        from sensor_analysis import add_sensor_analysis
        document = read_snapshot(ROOT / "data/dashboard_demo.json")
        document["points"][45]["value"] += 5.0  # one clear spike in a calm series
        document = add_sensor_analysis(document)  # as the collector does when publishing

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            app = self.app.run()
            app.selectbox(key="snapshot_choice").select("Custom path").run()
            app.text_input(key="snapshot_path").input(str(path)).run()
        self.assertEqual(len(app.exception), 0)
        self.assertIn("1 anomaly in this window.", [w.value for w in app.warning])
        self.assertNotEqual(app.metric[4].value, "—")
        self.assertEqual(len(app.dataframe), 2)  # anomalies table and window data

    def test_prediction_card_shows_estimate_or_warm_up(self):
        from dashboard_support import read_snapshot
        from sensor_analysis import predict_next
        from streaming import build_snapshot
        from trend_analysis import add_trends
        document = read_snapshot(ROOT / "data/dashboard_demo.json")
        document["prediction"] = predict_next(document["points"], 5.0)
        # A second channel with only four readings, built as the collector does.
        selection = {"room": "office", "sensor_id": "station-02", "metric": "temperature"}
        early = add_trends(build_snapshot(document["points"][:4], selection,
                                          document["calibration"], 60), 5)
        early["prediction"] = predict_next(early["points"], 5.0)
        document["channels"] = [deepcopy(document), early]
        expected = document["prediction"]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            app = self.app.run()
            app.selectbox(key="snapshot_choice").select("Custom path").run()
            app.text_input(key="snapshot_path").input(str(path)).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.metric[5].value, f'{expected["value"]:.3f}')
            interval = expected["prediction_interval"]
            captions = [caption.value for caption in app.caption]
            self.assertIn(f'95 % range: {interval["lower"]:.3f}–{interval["upper"]:.3f}', captions)
            self.assertTrue(any("Orange diamond" in text for text in captions))
            self.assertEqual(chart_marks(app).count("diamond"), 1)
            self.assertIn("rule", chart_marks(app))  # the 95 % range bar

            app.checkbox(key="show_prediction").uncheck().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.metric[5].value, f'{expected["value"]:.3f}')  # card stays
            self.assertFalse(any("Orange diamond" in c.value for c in app.caption))
            self.assertNotIn("diamond", chart_marks(app))
            self.assertNotIn("rule", chart_marks(app))

            app.selectbox(key=f"series_selection:{path.resolve()}").select_index(1).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.metric[5].value, "—")
            self.assertIn("Warming up: 4 / 10 readings", [c.value for c in app.caption])

    def test_prediction_without_range_says_why(self):
        from dashboard_support import read_snapshot
        from sensor_analysis import predict_next
        document = read_snapshot(ROOT / "data/dashboard_demo.json")
        # A window of 5 readings is enough for an estimate but not for a range.
        document["prediction"] = predict_next(document["points"], 5.0, window_size=5)
        self.assertIsNone(document["prediction"]["prediction_interval"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            app = self.app.run()
            app.selectbox(key="snapshot_choice").select("Custom path").run()
            app.text_input(key="snapshot_path").input(str(path)).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.metric[5].value, f'{document["prediction"]["value"]:.3f}')
        self.assertIn("No range: fewer than 10 readings in the window",
                      [caption.value for caption in app.caption])
        self.assertEqual(chart_marks(app).count("diamond"), 1)
        self.assertNotIn("rule", chart_marks(app))

    def test_missing_file_is_a_warning_not_a_crash(self):
        app = self.app.run()
        app.selectbox(key="snapshot_choice").select("Custom path").run()
        with tempfile.TemporaryDirectory() as directory:
            app.text_input(key="snapshot_path").input(str(Path(directory) / "absent.json")).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(len(app.warning))


if __name__ == "__main__":
    unittest.main()
