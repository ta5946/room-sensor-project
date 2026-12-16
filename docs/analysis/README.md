# Sensor data analysis (team plan, step 2)

`sensor_analysis.py` computes the analysis and next-reading prediction for each sensor
series. Its calculations are pure functions: standard library only, no files, clocks
or Streamlit. The collector (`run_stream.py`) publishes the latest result and archives
each ready prediction separately, so **the dashboard only has to display the results**.

## Where the results are

`latest.json` keeps every field it had before. It also contains:

| Field | Contents |
|---|---|
| `sensor_analysis` | The analysis of the selected series (`series` / `points`). |
| `channels[i].sensor_analysis` | Added automatically for every item in `channels`, one per sensor. Each item needs `series` (with `metric`) and `points`; `expected_interval_seconds` is optional. |
| `prediction` | The selected series' latest next-reading prediction. |
| `channels[i].prediction` | The latest prediction for that channel; predictions never mix sensor series. |

The top-level `prediction` repeats the selected channel's result for convenience.
Every ready prediction is also appended to that session's `predictions.jsonl`. It
contains one JSON object per prediction, including the series identity, issue time,
target time, estimate, sample count and prediction interval. `raw.jsonl` remains
measurements only. Predictions are issued after a channel receives a new measurement;
the target is one configured sensor interval after that measurement.

The prediction uses the channel's already-calibrated recent values. `stream.window_size`
sets the maximum history; at least `min(10, window_size)` samples are needed before
an estimate is ready. A prediction interval is included after 10 samples. A warm-up
result has `status: "warming_up"` and a null `value`; it is not appended as a prediction
record. `session.json` and `latest.json` report `predictions_saved`.

All values use the series' own unit (C for temperature, % for humidity). Times are ISO
8601 in UTC, exactly as in `points`. `null` means "not available", never zero.

## What `sensor_analysis` contains

```text
sensor_analysis
├── metric            "temperature"
├── limits            the limits used (see below)
├── statistics        count, mean, minimum, maximum, median, sample_sd
├── distribution      bin_edges (n+1 numbers), counts (n numbers)  → histogram
├── anomalies         threshold_sd, residual_sd, residuals[], flags[], anomalies[]
├── alerts            low, high, current_level, low_count, high_count, alerts[]
├── comfort           score (0-100), state, band [low, high]
├── sudden_changes    max_jump, largest_jump, alerts[]
├── forecast          minutes_ahead, time, value
└── data_quality      expected_interval_seconds, median_interval_seconds,
                      largest_gap_seconds, gap_count, completeness_percent
```

`prediction` is a separate field, not part of `sensor_analysis`:

```text
prediction
├── method            "rolling_mean"
├── status            "warming_up" or "ready"
├── issued_at         latest measurement time
├── target_time       next expected measurement time
├── horizon_seconds   configured channel interval
├── sample_count      readings used (up to stream.window_size)
├── minimum_samples   warm-up threshold
├── value             mean of the recent readings, or null during warm-up
└── prediction_interval  approximate 95% range for an individual next reading
```

- **statistics**: the same numbers as `summary` (window statistics).
- **distribution**: equal-width classes for a histogram. `counts[i]` is the number of
  values between `bin_edges[i]` and `bin_edges[i+1]`.
- **anomalies** (errors): residual = measured value − linear trend. A point is flagged
  when |residual| > 3 × SD of the residuals (the threshold agreed in `TEAM_PLAN.md`).
  `residuals` and `flags` have one entry per point, aligned with `points`, so they can
  be drawn on the same chart. Each item of `anomalies` has `time`, `value`, `residual`
  and `score_sd`.
- **alerts**: values below `low` or above `high`. `current_level` is `"low"`,
  `"normal"` or `"high"` for the latest reading.
- **comfort**: `score` is the percentage of readings inside the comfortable band;
  `state` is `"cold"`, `"comfortable"` or `"warm"` for the latest reading.
- **sudden_changes**: two consecutive readings that differ by more than `max_jump`.
- **forecast**: the linear trend extended `minutes_ahead` after the last point.
- **prediction**: the mean of the channel's latest window estimates its next
  reading. It is recalculated when that channel produces a reading, with a target
  one configured interval later. After at least 10 samples, the approximate 95%
  prediction interval is `mean ± 1.96 × sample SD × sqrt(1 + 1/n)`. This assumes
  roughly independent, normally distributed noise; it is not a guarantee.
- **data_quality**: missing readings compared with the configured sensor interval. An
  interval longer than 1.5 × the expected one counts as a gap.

`alerts`, `comfort` and `sudden_changes` are `null` for a metric without limits
(currently pressure).

## Limits

Defined in `DEFAULT_LIMITS` at the top of `sensor_analysis.py`:

| Metric | low | high | comfortable band | max_jump |
|---|---|---|---|---|
| temperature (C) | 18 | 26 | 20 – 24 | 1.5 |
| humidity (%) — provisional | 30 | 70 | 40 – 60 | 5 |

To support a new sensor, add one line here. Nothing else has to change.

## Limits of the method (worth saying in the presentation)

- With *n* points one outlier can reach at most (n−1)/√n standard deviations, so the
  3 SD rule needs **at least 11 points** before it can flag anything. With the live
  window of 60 points this is not a problem.
- Normal Gaussian noise passes 3 SD now and then (about 0.3 % of points). In a test
  with the live settings this gave about 0.1 false anomaly per 60-point window, while
  a +3 C spike was detected every time.
- The forecast is a straight-line extrapolation for display, not a physical model.
- The simulated generators add random noise around a configured mean. Scheduled
  temperature also follows a seeded room cycle and slow weather variation, which
  humidity and pressure inherit through their temperature relationship. The
  rolling mean estimates the recent level; it cannot know the exact next value.
  Assess it with a walk-forward comparison against later measurements, separately
  for each channel. `predictions.jsonl` preserves the issued estimates for that
  comparison.

## For the Streamlit page (suggestions)

- Histogram from `distribution`.
- Line chart of `points`, with flagged points (`anomalies.flags`) highlighted.
- Metric cards: mean, comfort score with `state`, `alerts.current_level`, forecast.
- A warning box (`st.warning` / `st.error`) when `alerts.current_level` is not
  `"normal"` or the latest point is an anomaly.

## See it in charts: `analysis_preview.py`

A test page, separate from `dashboard.py`, that shows everything above in charts.
Start the collector in one terminal and the page in another:

```bash
python run.py config/dashboard_live.json
python -m streamlit run analysis_preview.py --server.address=127.0.0.1
```

Choose the newest `output/sessions/.../latest.json` in the sidebar. **Simulate a test
spike** adds a spike to a copy of the points on that page only, to show the anomaly
detection while the simulator cannot produce spikes. The page can be used as an
example for the Streamlit step.

## Checks

```bash
python -m unittest discover -s checks -p "test_sensor_analysis.py" -v
python -m unittest discover -s checks -p "*.py" -v    # whole project
```
