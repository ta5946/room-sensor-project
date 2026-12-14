"""Step 2 (team plan): data analysis for each sensor series; pure functions only.

Nothing here opens a file, reads a clock, logs or imports Streamlit. Every function
receives the already calibrated points of ONE series, as published in latest.json:
``[{"time": "<ISO 8601 with timezone>", "value": <float>}, ...]``.

Analysis and next-reading predictions are calculated per configured series.
Temperature and humidity have provisional limits; metrics without limits still
get statistics, distribution, anomalies, forecast and data quality.
"""
from datetime import timedelta
from math import isfinite, sqrt
from statistics import fmean, median, pstdev, stdev

from analysis import extended_summary
from trend_analysis import finite_number, instant, linear_trend

# Alert and comfort limits per metric, in the metric's own unit.
#   low / high:                    alert when a value is below / above
#   comfort_low / comfort_high:    comfortable band used by the comfort index
#   max_jump:                      alert when two consecutive readings differ by more
DEFAULT_LIMITS = {
    "temperature": {"low": 18.0, "high": 26.0, "comfort_low": 20.0,
                    "comfort_high": 24.0, "max_jump": 1.5},
    # Provisional values for the future humidity sensor (relative humidity, %).
    "humidity": {"low": 30.0, "high": 70.0, "comfort_low": 40.0,
                 "comfort_high": 60.0, "max_jump": 5.0},
}

DEFAULT_THRESHOLD_SD = 3.0      # agreed in docs/TEAM_PLAN.md
DEFAULT_BINS = 10
DEFAULT_FORECAST_MINUTES = 1.0  # keep it short: the window covers ~1 minute
DEFAULT_PREDICTION_WINDOW = 60
MIN_PREDICTION_SAMPLES = 10
GAP_FACTOR = 1.5                # an interval > 1.5 x expected counts as a gap


def _check_points(points: list[dict]) -> tuple[list, list[float]]:
    """Parse times and check values once; reject bad data instead of hiding it."""
    if not isinstance(points, list):
        raise ValueError("points must be a list.")
    times, values = [], []
    for point in points:
        if not finite_number(point["value"]):
            raise ValueError("Analysis input must contain finite numbers.")
        times.append(instant(point["time"]))
        values.append(float(point["value"]))
    if times != sorted(times):
        raise ValueError("Analysis points must be ordered by time.")
    return times, values


def histogram(values: list[float], bins: int = DEFAULT_BINS) -> dict:
    """Distribution: equal-width classes. len(bin_edges) == len(counts) + 1.

The last class includes its right edge, so the maximum is counted. If every value
is equal there is a single class. An empty series gives empty lists.
"""
    if isinstance(bins, bool) or not isinstance(bins, int) or bins < 1:
        raise ValueError("bins must be a positive integer.")
    if not values:
        return {"bin_edges": [], "counts": []}
    low, high = min(values), max(values)
    if low == high:
        return {"bin_edges": [low, high], "counts": [len(values)]}
    width = (high - low) / bins
    edges = [low + i * width for i in range(bins)] + [high]
    counts = [0] * bins
    for value in values:
        index = min(int((value - low) / width), bins - 1)
        counts[index] += 1
    return {"bin_edges": edges, "counts": counts}


def detect_anomalies(points: list[dict],
                     threshold_sd: float = DEFAULT_THRESHOLD_SD) -> dict:
    """Errors: residual = measured value minus linear trend; flag |residual| > k*SD.

SD is the population standard deviation of the residuals. With fewer than three
points (or an undefined trend) nothing can be judged: residuals are None and no
point is flagged. Note: with n points a single outlier can reach at most
(n-1)/sqrt(n) SD, so a 3 SD rule needs at least 11 points to flag anything.
"""
    if not finite_number(threshold_sd) or threshold_sd <= 0:
        raise ValueError("threshold_sd must be a positive number.")
    times, values = _check_points(points)
    result = {"threshold_sd": threshold_sd, "residual_sd": None,
              "residuals": [None] * len(points), "flags": [False] * len(points),
              "anomalies": []}
    fitted = linear_trend(points)["fitted_values"]
    if len(points) < 3 or any(value is None for value in fitted):
        return result
    residuals = [value - fit for value, fit in zip(values, fitted)]
    spread = pstdev(residuals)
    result.update(residuals=residuals, residual_sd=spread)
    # A perfect line has no errors to flag. Its residuals are only rounding noise
    # (around 1e-15), which must not be divided by itself and called anomalies.
    if spread <= 1e-9 * max(1.0, max(abs(value) for value in values)):
        return result
    limit = threshold_sd * spread
    for index, residual in enumerate(residuals):
        if abs(residual) > limit:
            result["flags"][index] = True
            result["anomalies"].append({"time": points[index]["time"],
                                        "value": values[index],
                                        "residual": residual,
                                        "score_sd": residual / spread})
    return result


def threshold_alerts(points: list[dict], low: float, high: float) -> dict:
    """Alerts for values that are too low or too high, plus the current level."""
    if not (finite_number(low) and finite_number(high)) or low >= high:
        raise ValueError("Alert limits need finite numbers with low < high.")
    _, values = _check_points(points)
    alerts = []
    for point, value in zip(points, values):
        if value < low:
            alerts.append({"time": point["time"], "value": value, "level": "low"})
        elif value > high:
            alerts.append({"time": point["time"], "value": value, "level": "high"})
    current = None
    if values:
        current = "low" if values[-1] < low else "high" if values[-1] > high else "normal"
    return {"low": low, "high": high, "current_level": current,
            "low_count": sum(a["level"] == "low" for a in alerts),
            "high_count": sum(a["level"] == "high" for a in alerts),
            "alerts": alerts}


def comfort_index(values: list[float], comfort_low: float, comfort_high: float) -> dict:
    """Comfort score 0-100 = percentage of readings inside the comfortable band.

The state describes the LATEST reading: "cold", "comfortable" or "warm".
An empty series has score None and state None.
"""
    if not (finite_number(comfort_low) and finite_number(comfort_high)) \
            or comfort_low >= comfort_high:
        raise ValueError("Comfort band needs finite numbers with low < high.")
    if not values:
        return {"score": None, "state": None, "band": [comfort_low, comfort_high]}
    inside = sum(comfort_low <= value <= comfort_high for value in values)
    latest = values[-1]
    state = ("cold" if latest < comfort_low else
             "warm" if latest > comfort_high else "comfortable")
    return {"score": 100.0 * inside / len(values), "state": state,
            "band": [comfort_low, comfort_high]}


def sudden_change_alerts(points: list[dict], max_jump: float) -> dict:
    """Sudden changes: |difference between consecutive readings| > max_jump.

A jump is measured in the metric's unit, not per minute: with readings one second
apart, normal noise divided by 1/60 minute would look like a huge rate and raise
false alarms all the time. Choose max_jump well above the sensor noise.
"""
    if not finite_number(max_jump) or max_jump <= 0:
        raise ValueError("max_jump must be a positive number.")
    _, values = _check_points(points)
    jumps, alerts = [], []
    for i in range(1, len(values)):
        jump = values[i] - values[i - 1]
        jumps.append(jump)
        if abs(jump) > max_jump:
            alerts.append({"time": points[i]["time"], "value": values[i], "jump": jump})
    return {"max_jump": max_jump,
            "largest_jump": max(jumps, key=abs) if jumps else None,
            "alerts": alerts}


def forecast(points: list[dict], minutes_ahead: float = DEFAULT_FORECAST_MINUTES) -> dict:
    """Short forecast: extend the linear trend minutes_ahead after the last point.

This is a simple extrapolation for display, not a physical model. Compare it with
later measurements before trusting it. Undefined trend -> value None.
"""
    if not finite_number(minutes_ahead) or minutes_ahead <= 0:
        raise ValueError("minutes_ahead must be a positive number.")
    times, _ = _check_points(points)
    result = {"minutes_ahead": minutes_ahead, "time": None, "value": None}
    trend = linear_trend(points)
    if trend["slope_per_minute"] is None:
        return result
    elapsed = (times[-1] - times[0]).total_seconds() / 60.0 + minutes_ahead
    value = trend["value_at_start"] + trend["slope_per_minute"] * elapsed
    if not isfinite(value):
        raise ValueError("Forecast exceeded the finite numerical range.")
    target = times[-1] + timedelta(minutes=minutes_ahead)
    result.update(time=target.isoformat(), value=value)
    return result


def predict_next(points: list[dict], expected_interval_seconds: float, *,
                 window_size: int = DEFAULT_PREDICTION_WINDOW) -> dict:
    """Estimate the next reading from a bounded history of one sensor series.

The estimate is the rolling mean. Its interval estimates the range for an
individual next reading, assuming approximately normal, independent noise.
"""
    if not finite_number(expected_interval_seconds) or expected_interval_seconds <= 0:
        raise ValueError("expected_interval_seconds must be a positive number.")
    if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
        raise ValueError("window_size must be a positive integer.")

    times, values = _check_points(points)
    sample_values = values[-window_size:]
    sample_count = len(sample_values)
    minimum_samples = min(MIN_PREDICTION_SAMPLES, window_size)
    issued_at = points[-1]["time"] if points else None
    target_time = ((times[-1] + timedelta(seconds=expected_interval_seconds)).isoformat()
                   if times else None)
    result = {
        "method": "rolling_mean",
        "status": "warming_up",
        "issued_at": issued_at,
        "target_time": target_time,
        "horizon_seconds": expected_interval_seconds,
        "sample_count": sample_count,
        "minimum_samples": minimum_samples,
        "value": None,
        "prediction_interval": None,
    }
    if sample_count < minimum_samples:
        return result

    value = fmean(sample_values)
    if not isfinite(value):
        raise ValueError("Prediction exceeded the finite numerical range.")
    result.update(status="ready", value=value)
    if sample_count >= MIN_PREDICTION_SAMPLES:
        margin = 1.96 * stdev(sample_values) * sqrt(1.0 + 1.0 / sample_count)
        lower, upper = value - margin, value + margin
        if not all(isfinite(item) for item in (value, lower, upper)):
            raise ValueError("Prediction exceeded the finite numerical range.")
        result["prediction_interval"] = {
            "level": 0.95, "lower": lower, "upper": upper,
        }
    return result


def data_quality(points: list[dict], expected_interval_seconds: float | None) -> dict:
    """Missing readings: compare the actual spacing with the configured interval.

completeness = readings received / readings expected over the covered time span,
capped at 100. Without an expected interval only the observed spacing is given.
"""
    if expected_interval_seconds is not None and (
            not finite_number(expected_interval_seconds) or expected_interval_seconds <= 0):
        raise ValueError("expected_interval_seconds must be positive or None.")
    times, _ = _check_points(points)
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    result = {"expected_interval_seconds": expected_interval_seconds,
              "median_interval_seconds": median(gaps) if gaps else None,
              "largest_gap_seconds": max(gaps) if gaps else None,
              "gap_count": None, "completeness_percent": None}
    if expected_interval_seconds is None or not gaps:
        return result
    result["gap_count"] = sum(g > GAP_FACTOR * expected_interval_seconds for g in gaps)
    span = (times[-1] - times[0]).total_seconds()
    expected_count = span / expected_interval_seconds + 1
    result["completeness_percent"] = min(100.0, 100.0 * len(points) / expected_count)
    return result


def analyse_series(points: list[dict], metric: str, *,
                   expected_interval_seconds: float | None = None,
                   limits: dict | None = None, bins: int = DEFAULT_BINS,
                   threshold_sd: float = DEFAULT_THRESHOLD_SD,
                   forecast_minutes: float = DEFAULT_FORECAST_MINUTES) -> dict:
    """Everything for ONE series in a single JSON-ready dictionary.

`limits` overrides DEFAULT_LIMITS[metric] key by key. If the metric has no limits,
"alerts", "comfort" and "sudden_changes" are None.
"""
    _, values = _check_points(points)
    merged = {**DEFAULT_LIMITS.get(metric, {}), **(limits or {})}
    has_alerts = "low" in merged and "high" in merged
    has_comfort = "comfort_low" in merged and "comfort_high" in merged
    has_jump = "max_jump" in merged
    return {
        "metric": metric,
        "limits": merged or None,
        "statistics": extended_summary(values),
        "distribution": histogram(values, bins),
        "anomalies": detect_anomalies(points, threshold_sd),
        "alerts": threshold_alerts(points, merged["low"], merged["high"]) if has_alerts else None,
        "comfort": (comfort_index(values, merged["comfort_low"], merged["comfort_high"])
                    if has_comfort else None),
        "sudden_changes": (sudden_change_alerts(points, merged["max_jump"])
                           if has_jump else None),
        "forecast": forecast(points, forecast_minutes) if len(points) >= 2 else
                    {"minutes_ahead": forecast_minutes, "time": None, "value": None},
        "data_quality": data_quality(points, expected_interval_seconds),
    }


def add_sensor_analysis(document: dict, **options) -> dict:
    """Return a copy of a latest.json document with a "sensor_analysis" field.

The selected series ("series"/"points") is always analysed. When the sensors group
adds "channels" (items with "series" and "points"), each item gets its own
"sensor_analysis" too. Existing fields are kept, so the current dashboard works.
"""
    result = document.copy()
    interval = document.get("expected_interval_seconds")
    result["sensor_analysis"] = analyse_series(
        document["points"], document["series"]["metric"],
        expected_interval_seconds=interval, **options)
    if isinstance(document.get("channels"), list):
        analysed = []
        for item in document["channels"]:
            copy = dict(item)
            copy["sensor_analysis"] = analyse_series(
                item["points"], item["series"]["metric"],
                expected_interval_seconds=item.get("expected_interval_seconds"), **options)
            analysed.append(copy)
        result["channels"] = analysed
    return result
