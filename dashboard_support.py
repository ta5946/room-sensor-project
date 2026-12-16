"""The browser boundary: read a snapshot, check its shape, prepare display data.

This module has no Streamlit dependency and NEVER starts sensor acquisition.
V3 and V4 are the small reader/presentation exercises. Other helpers are supplied.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from records import UNITS
from trend_analysis import finite_number, instant

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def _validate_prediction(prediction: dict, points: list[dict]) -> None:
    """Check that the published next-reading estimate belongs to this window."""
    if not isinstance(prediction, dict) or prediction.get("method") != "rolling_mean":
        raise ValueError("Invalid prediction method.")
    if prediction.get("status") not in {"warming_up", "ready"}:
        raise ValueError("Invalid prediction status.")
    sample_count = prediction["sample_count"]
    minimum_samples = prediction["minimum_samples"]
    if isinstance(sample_count, bool) or not isinstance(sample_count, int) or sample_count < 0:
        raise ValueError("Invalid prediction field: sample_count.")
    if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) \
            or minimum_samples < 1:
        raise ValueError("Invalid prediction field: minimum_samples.")
    if prediction["sample_count"] > len(points):
        raise ValueError("Prediction sample count exceeds the displayed window.")
    if (prediction["status"] == "ready") != (sample_count >= minimum_samples):
        raise ValueError("Prediction status does not match its warm-up sample count.")
    horizon = prediction["horizon_seconds"]
    if not finite_number(horizon) or horizon <= 0:
        raise ValueError("Prediction horizon must be positive.")
    issued_at, target_time = prediction["issued_at"], prediction["target_time"]
    if points:
        issued = instant(issued_at)
        if issued != instant(points[-1]["time"]):
            raise ValueError("Prediction must start at the latest displayed measurement.")
        try:
            expected_target = issued + timedelta(seconds=horizon)
        except OverflowError as error:
            raise ValueError("Prediction horizon exceeds the supported timestamp range.") from error
        if instant(target_time) != expected_target:
            raise ValueError("Prediction target time does not match its horizon.")
    elif issued_at is not None or target_time is not None:
        raise ValueError("An empty window cannot have prediction timestamps.")

    value = prediction["value"]
    interval = prediction["prediction_interval"]
    if value is None:
        if prediction["status"] != "warming_up" or interval is not None:
            raise ValueError("A missing prediction value must be warming up without an interval.")
    else:
        if prediction["status"] != "ready" or not finite_number(value):
            raise ValueError("A ready prediction must contain a finite value.")
        if interval is not None:
            if not isinstance(interval, dict) or interval.get("level") != 0.95:
                raise ValueError("Invalid prediction interval.")
            lower, upper = interval["lower"], interval["upper"]
            if not (finite_number(lower) and finite_number(upper)
                    and lower <= value <= upper):
                raise ValueError("Prediction interval must contain its estimate.")


def validate_snapshot(document: dict) -> dict:
    """WORKED: check the fields used by the page; allow additional metadata.

Reject inconsistent counts or curve lengths rather than drawing a misleading
plot. This checks the interface, not whether the publisher's arithmetic is right.
"""
    try:
        series, points, summary = (document[k] for k in ("series", "points", "summary"))
        if not all(isinstance(series[k], str) and series[k].strip()
                   for k in ("room", "sensor_id", "metric", "unit")):
            raise ValueError("The series identity must contain non-empty text.")
        if UNITS.get(series["metric"]) != series["unit"]:
            raise ValueError("Unsupported metric/unit pair.")
        if not isinstance(points, list):
            raise ValueError("points must be an array.")
        times = []
        for point in points:
            times.append(instant(point["time"]))
            if not finite_number(point["value"]):
                raise ValueError("Point values must be finite numbers.")
            range_fields = {"minimum", "maximum", "sample_count"}
            present_range_fields = range_fields.intersection(point)
            if present_range_fields:
                if present_range_fields != range_fields:
                    raise ValueError("Daily range points need minimum, maximum and sample_count.")
                if not finite_number(point["minimum"]) or not finite_number(point["maximum"]):
                    raise ValueError("Daily range bounds must be finite numbers.")
                if not point["minimum"] <= point["value"] <= point["maximum"]:
                    raise ValueError("Daily range bounds must contain the daily mean.")
                count = point["sample_count"]
                if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                    raise ValueError("Daily sample_count must be a positive integer.")
        if times != sorted(times):
            raise ValueError("Snapshot points must be ordered by time.")
        count = summary["count"]
        if isinstance(count, bool) or not isinstance(count, int) or count != len(points):
            raise ValueError("Summary count must equal the number of displayed points.")
        for name in ("mean", "minimum", "maximum", "median", "sample_sd"):
            value = summary[name]
            if value is not None and not finite_number(value):
                raise ValueError(f"Invalid summary field: {name}.")
        if document.get("status") not in {"running", "completed", "interrupted", "failed"}:
            raise ValueError("Unrecognised recorded run status.")
        if document.get("source_mode", "simulation") not in {"files", "simulation", "demo"}:
            raise ValueError("Unrecognised source mode.")
        for name in ("published_at", "started_at"):
            if document.get(name) is not None:
                instant(document[name])
        interval = document.get("expected_interval_seconds")
        if interval is not None and (not finite_number(interval) or interval <= 0):
            raise ValueError("The expected interval must be positive.")
        if "prediction" in document:
            _validate_prediction(document["prediction"], points)
        analysis = document.get("analysis")
        if analysis is not None:
            size = analysis["moving_average_samples"]
            if isinstance(size, bool) or not isinstance(size, int) or size < 1:
                raise ValueError("Invalid moving-average sample count.")
            for curve in (analysis["moving_average"], analysis["trend"]["fitted_values"]):
                if not isinstance(curve, list) or len(curve) != len(points):
                    raise ValueError("Analysis curves must align with displayed points.")
                if not all(v is None or finite_number(v) for v in curve):
                    raise ValueError("Analysis curves must contain finite values or null.")
            for name in ("slope_per_minute", "value_at_start"):
                v = analysis["trend"][name]
                if v is not None and not finite_number(v):
                    raise ValueError("Invalid linear-trend result.")
        sensor_analysis = document.get("sensor_analysis")
        if sensor_analysis is not None:
            if len(sensor_analysis["anomalies"]["flags"]) != len(points):
                raise ValueError("Anomaly flags must align with displayed points.")
            distribution = sensor_analysis["distribution"]
            counts = distribution["counts"]
            if len(distribution["bin_edges"]) != (len(counts) + 1 if counts else 0):
                raise ValueError("A histogram needs one more bin edge than counts.")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Not a dashboard snapshot: required fields are missing or malformed.") from error
    if "channels" in document:
        channels = document["channels"]
        if not isinstance(channels, list) or not channels:
            raise ValueError("channels must be a non-empty array.")
        identities = set()
        # A channel never inherits the selected series' analysis or prediction.
        parent = {key: value for key, value in document.items()
                  if key not in {"channels", "sensor_analysis", "prediction"}}
        for channel in channels:
            if not isinstance(channel, dict) or "channels" in channel:
                raise ValueError("Each channel must be a single-series snapshot.")
            merged = {**parent, **channel}
            validate_snapshot(merged)
            identity = tuple(merged["series"][key]
                             for key in ("room", "sensor_id", "metric"))
            if identity in identities:
                raise ValueError("Channel identities must be unique.")
            identities.add(identity)
    return document


def read_snapshot(path: Path) -> dict:
    """SOLUTION V3: read ONE JSON document, then validate it. Do not cache the file.

Read at most MAX_SNAPSHOT_BYTES + 1 bytes; reject an oversized file. The caller
handles missing/invalid files and retains the last good view. Do not return {} on
failure: that would hide an error. Do not modify or write the source file.
"""
    with Path(path).open("rb") as stream:
        content = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(content) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot too large. Select latest.json, not raw.jsonl.")
    return validate_snapshot(json.loads(content.decode("utf-8")))


def chart_columns(snapshot: dict) -> dict:
    """SOLUTION V4: arrange existing results into equal-length plotting columns.

Convert timestamp strings to aware UTC datetimes. Always include the measured
values. Add moving-average and fitted-trend columns only when analysis exists.
Do not calculate statistics again, change the snapshot, or invent timestamps.
"""
    points = snapshot["points"]
    columns = {"Time (UTC)": [instant(p["time"]) for p in points],
               "Measurement": [p["value"] for p in points]}
    if points and all({"minimum", "maximum", "sample_count"} <= point.keys()
                      for point in points):
        columns.update({
            "Daily minimum": [point["minimum"] for point in points],
            "Daily maximum": [point["maximum"] for point in points],
            "Daily samples": [point["sample_count"] for point in points],
        })
    analysis = snapshot.get("analysis")
    if analysis is not None:
        columns["Moving average"] = list(analysis["moving_average"])
        columns["Linear trend"] = list(analysis["trend"]["fitted_values"])
    return columns


def anomaly_column(snapshot: dict) -> list[float | None]:
    """The measured value at each flagged point and None elsewhere, aligned with points.

The flags come from the published sensor_analysis; nothing is recalculated here.
"""
    flags = snapshot["sensor_analysis"]["anomalies"]["flags"]
    return [point["value"] if flagged else None
            for point, flagged in zip(snapshot["points"], flags)]


def prediction_row(snapshot: dict) -> dict | None:
    """The published next-reading estimate as one plotting row, or None.

None when the snapshot has no prediction (offline demo, file results) or is still
warming up. "Lower" and "Upper" are None when no 95 % interval was published.
Nothing is recalculated here; the target time becomes an aware UTC datetime.
"""
    prediction = snapshot.get("prediction")
    if not prediction or prediction["status"] != "ready":
        return None
    interval = prediction["prediction_interval"] or {}
    return {"Time (UTC)": instant(prediction["target_time"]),
            "Value": prediction["value"],
            "Lower": interval.get("lower"), "Upper": interval.get("upper")}


def histogram_rows(distribution: dict) -> list[dict]:
    """One row per published histogram class: its edges and its count."""
    edges = distribution["bin_edges"]
    return [{"From": edges[i], "To": edges[i + 1], "Readings": count}
            for i, count in enumerate(distribution["counts"])]


def analysis_status(sensor_analysis: dict, unit: str) -> list[tuple[str, str]]:
    """Describe alerts and anomalies as (level, message) pairs, like freshness().

Alerts are None for a metric without limits (pressure); then only anomalies count.
"""
    messages = []
    alerts = sensor_analysis.get("alerts")
    if alerts and alerts["current_level"] == "high":
        messages.append(("error", f"Too high: the latest value is above {alerts['high']:g} {unit}."))
    elif alerts and alerts["current_level"] == "low":
        messages.append(("error", f"Too low: the latest value is below {alerts['low']:g} {unit}."))
    count = len(sensor_analysis["anomalies"]["anomalies"])
    if count:
        messages.append(("warning", f"{count} anomal{'y' if count == 1 else 'ies'} in this window."))
    if not messages:
        messages.append(("success", "No alerts and no anomalies in this window."))
    return messages


def freshness(snapshot: dict, now: datetime) -> tuple[str, str]:
    """WORKED: describe measurement age, not an invented collector heartbeat.

Completed file results are historical, not broken live feeds. A saved 'running'
status alone is never proof that the collector is still alive.
"""
    status = snapshot["status"]
    if status == "failed":
        return "error", "Collector reported a failure. These are the last saved results."
    if snapshot.get("source_mode") in {"files", "demo"}:
        return "info", "Offline result: historical timestamps are expected."
    if status != "running":
        return "info", f"Acquisition {status}. This is the final saved window."
    points = snapshot["points"]
    stamp = points[-1]["time"] if points else snapshot.get("started_at", snapshot.get("published_at"))
    if stamp is None:
        return "warning", "Running is the last saved status; data age is unavailable."
    age = (now.astimezone(timezone.utc) - instant(stamp)).total_seconds()
    if age < -2:
        return "warning", "Timestamp is in the future. Check the computer clocks."
    threshold = max(5.0, 3.0 * (snapshot.get("expected_interval_seconds") or 5.0))
    if age > threshold:
        return "warning", f"Stale data: no selected measurement for {age:.1f} s (limit {threshold:g} s)."
    if not points:
        return "info", "Waiting for the first selected measurement."
    return "success", f"Recent measurement: {max(age, 0):.1f} s old. Saved status: running."
