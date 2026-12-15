# Changes from the solved compact generator folder

Both new versions start from **room_sensor_generators_solved_compact.zip**.
Previous generator tasks are solved in the student version too; the new exercises
are only V1–V4. The student and reference folders differ only in those function
bodies, task labels, and the README/version-specific validation notes.

## Added

- `dashboard.py`: one read-only Streamlit page, separately launched.
- `dashboard_support.py`: read/validate snapshots, prepare columns, describe age.
- `trend_analysis.py`: pure moving average and irregular-time least-squares trend.
- `visualisation_config.py`: two optional validated settings and a derived file path.
- Compact working/solution handouts, test commands, new tests, synthetic demo JSON,
  an optional dashboard requirements file, and `config/dashboard_live.json`.

## Small edits to the existing application

`run_configuration.py` removes/validates the optional visualisation section
before reusing the old schemas. It also guards the new finite snapshot path.
`run_stream.py` adds curves, timestamps and status metadata at publication.
`file_workflow.py` publishes a sorted, bounded snapshot alongside its existing
outputs. `recording.py` carries view settings into the offline configuration.

Other existing Python modules, original tests, and original configurations are
unchanged. Existing summary/calibrated outputs retain their previous meaning.
Old validation and README files are preserved in `docs/generators/`.

## Snapshot contract

Existing `series`, `points`, `summary`, `calibration`, and `window_capacity` remain.
New `analysis` contains aligned moving-average and linear-trend arrays plus the
slope in units/minute. `source_mode`, `published_at`, `started_at` (live), and
`expected_interval_seconds` (live) support status display. Counters describe the
last publication, not a continuously updated heartbeat.

A file snapshot is named `<summary stem>.latest.json` beside the full summary.
A live session still uses `latest.json`. It keeps a bounded window and matching
statistics for every configured channel; the dashboard selector switches the
display without restarting the collector. The raw archive remains uncalibrated.

## Sensor analysis on the page (team plan, step 3)

When a snapshot or channel contains `sensor_analysis` (see `docs/analysis/README.md`),
the page also shows: a status line for alerts and anomalies, a comfort-index card,
anomalies as red points on the chart, a histogram with an anomalies table, and one
data-quality line. Sudden changes and the forecast stay in the metadata JSON. The
offline demo and file snapshots have no `sensor_analysis`, so these parts are hidden.

The page only reads these results; it never calculates them. `dashboard_support.py`
adds `analysis_status`, `anomaly_column` and `histogram_rows`, and `validate_snapshot`
checks that the anomaly flags align with the points. The chart now uses Altair
instead of `st.line_chart`, so its y axis fits the data rather than starting at zero.
Red is used only for anomalies.

## Predictions on the page

When a snapshot or channel contains `prediction` (see `docs/analysis/README.md`), a
sixth card shows the next-reading estimate and its approximate 95 % range. Until the
channel has `minimum_samples` readings (10, or `stream.window_size` if smaller) it
says "Warming up: n / minimum_samples readings". No range is published while the
window holds fewer than 10 readings, so then only the estimate is shown. The chart adds the
estimate as an orange diamond at its target time, with a vertical bar for the range;
**Show prediction** hides it from the chart only. A channel never inherits the
selected series' prediction. `dashboard_support.prediction_row` turns the published
result into one plotting row; nothing is recalculated. The 1-minute trend `forecast`
still appears only in the metadata JSON.

## Deliberate limits

One writer per session and a shared local filesystem. No HTTP data API,
authentication, service supervisor, production hardening or automatic restart.
The collector remains consumer-paced; heavy processing can delay sampling.
Archives grow; each channel's live window stays bounded.

The finite workflow still loads its file into memory. A dashboard snapshot is
limited to 8 MiB; do not select an archive. Live-window capacity is your existing
configuration choice. Snapshot replacement is not a power-loss durability promise
or a guarantee for all network filesystems. Browser polling is not a heartbeat.

## Official references

- Streamlit fragments: https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment
- Altair charts: https://docs.streamlit.io/develop/api-reference/charts/st.altair_chart
- Running a page: https://docs.streamlit.io/develop/api-reference/cli/run
- Python/environment setup: https://docs.streamlit.io/get-started/installation/command-line
- Optional AppTest: https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest
