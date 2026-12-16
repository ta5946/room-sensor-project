# Room sensors — data files, simulated sensors and a read-only browser dashboard

**This is the completed solution.** All exercises are implemented: file processing,
configuration (Extension 1), simulated sensors (generators) and the dashboard.

The collector (`run.py`) is an ordinary Python program that reads or simulates sensor
data and saves the results. A second program (`dashboard.py`) displays them in a
browser. Closing, refreshing or pausing the browser does not stop collection or change
the sensor sampling interval.

```text
simulated sensors → raw archive → per-channel windows → statistics/trends
                                           ↓
                                      latest.json
                                           ↓
                             Streamlit → choose a channel
```

When it reads a file instead, the collector makes no raw archive and writes
`summary.latest.json` for the dashboard.

This is a folder of Python modules, **not an installable distribution**: there is no
`pyproject.toml`, database, JavaScript, API server or background worker framework.
The collector needs only Python's standard library.

> **Git:** start with [GIT_START_HERE.md](GIT_START_HERE.md).
> **Working with others:** see [CONTRIBUTING.md](CONTRIBUTING.md).

## 1. Process a data file

Open a terminal inside this folder:

```bash
python run_finite.py               # settings are ordinary Python variables
python run.py                      # reads config/example.json
python run.py config/files.json    # the same, but also states "mode": "files"
```

Use `python3` or `py -3` where that is the name of your interpreter.

Each run uses the 36 sample records in `data/readings.csv`, selects six laboratory
temperatures, and applies scale 1.02 and offset -0.4. The selected mean is approximately
**21.02 C**; the raw mean is **21.0 C**. Source files are not changed. Printed values
can differ slightly in the last digits.

## 2. Collect simulated measurements

```bash
python run.py config/simulation_quick.json          # ten readings, 0.2 s apart
python run.py config/simulation_10_readings.json    # ten readings, 5 s apart
python run.py config/simulation_continuous.json     # several channels, until Ctrl+C
```

The first reading comes after one full interval, so ten readings at five seconds take
roughly fifty seconds. Timing depends on the operating system and is not exact. Settings
are explained in [Configure and run](docs/generators/03_CONFIG_AND_RUNNING.md).

After stopping, use the `Offline analysis:` command printed at the start of the run:

```text
python run.py "<actual-session-directory>/offline_config.json"
```

The offline summary uses the entire recording; the live summary uses only the most
recent readings (`stream.window_size`). They need not match.

To simulate a whole month without waiting, use virtual time:

```bash
python run_monthly.py                               # the last 30 days of config/dashboard_live.json
```

It takes about half a minute and prints nothing until it finishes. It writes
`output/monthly_summary.latest.json`: for each channel and UTC day, the mean,
minimum, maximum and number of readings. Select it in the dashboard's snapshot source
list. Options are explained in [Recording and offline](docs/generators/04_RECORDING_AND_OFFLINE.md).

## 3. Open the dashboard

Use a **Python 3.11+ environment** for the dashboard:

```bash
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard.py --server.address=127.0.0.1
```

Open the local URL printed by Streamlit (normally http://127.0.0.1:8501). The default
is the supplied **offline demo** (`data/dashboard_demo.json`), not a running simulation.

To watch a live recording, run this in another terminal inside the same folder:

```bash
python run.py config/dashboard_live.json
```

Click **Rescan session folders** and choose the new `output/sessions/.../latest.json`
entry. The collector also prints a complete dashboard command with an explicit path.
Stop collection with Ctrl+C. To view results from a file, run `python run.py` and
select `output/summary.latest.json` after rescanning.

Use a separate virtual environment if you do not want Streamlit in your current one.
The dashboard's **Measurement series** selector switches between channels in a live
snapshot; collection continues independently. The collector and dashboard can run in
different environments and share files.

For each channel of a live session, the dashboard also shows the published sensor
analysis: alerts, anomalies (red points on the chart), the comfort index, a histogram
and data quality. It also shows each channel's predicted next reading, with its
approximate 95 % range, as a card and an orange diamond on the chart. The offline demo
and file results have no such analysis or prediction.

## 4. Find the results

| Command | Files created when you run it |
|---|---|
| `python run_finite.py` | `output/finite/`: `calibrated.csv`, `calibrated.jsonl`, `summary.json`, `run.log` |
| `python run.py` | `output/`: `calibrated.csv`, `summary.json`, `summary.latest.json`, `run.log` |
| a simulation config | `output/simulation.log` and a unique `output/sessions/<session>/` |
| `python run_monthly.py` | `output/monthly_summary.latest.json` |

```text
<session>/
    raw.jsonl             All recorded RAW measurements, one object per line
    session.json          Configuration, timing, counts, and final run status
    latest.json           Recent bounded windows for every channel, with statistics and trends
    offline_config.json   Ready-to-run config for analysing this archive later
```

Result files in `output/` are replaced on each run, each simulation gets its own session
folder, and logs are appended. In `summary.json`, `raw_series_summaries` is not
calibrated; `summary` is the selected result. Reading a file stops with an error at the
first invalid measurement.

## 5. Read the code

Codes such as R1 or G3 are exercise labels. G labels are explained in the
[generator guide](docs/generators/01_START_HERE.md), V labels in the
[dashboard guide](docs/dashboard/START_HERE.md), and the others in the
[finite-data task map](PROGRESS.md).

| File | Role |
|---|---|
| `records.py` | Checks one record and returns it in the standard form. |
| `readers.py` | CSV, JSON (R1) and JSON Lines (R2) readers. |
| `calibration.py` | C1: applies scale and offset to a copy of a record. |
| `analysis.py` | E1/S1/S2: data overview and statistics for each room/sensor/metric series. |
| `storage.py` | Writers for CSV (W1), JSON Lines (W2) and JSON result files. |
| `logging_service.py` | L1: console plus append-only file messages. |
| `configuration.py` | X1/X2: checks file-mode settings, resolves paths and prevents overwriting inputs. |
| `processing.py` | X3: selects, calibrates and summarises, with no file access or logging. |
| `run_finite.py` | I1: the file run with its settings written in the Python file. |
| `run.py` | Chooses the file or simulation mode. |
| `file_workflow.py` | X4: the file workflow run by `run.py`. |
| `run_configuration.py` | Loads the configuration, picks the mode and checks simulation settings. |
| `simulation.py` | G1/G2: simulated sensors that wait between readings. |
| `streaming.py` | G3/G4/G5: record-by-record reading, selection and windows of recent readings. |
| `recording.py` | G6: the raw archive and session files. |
| `run_stream.py` | Runs a simulation: collects, records, processes and publishes results. |
| `run_monthly.py` | Simulates many days in virtual time and saves daily summaries for the dashboard. |
| `trend_analysis.py` | V1 moving average and V2 timestamp-based linear trend. |
| `dashboard_support.py` | V3 reads the published JSON and V4 prepares plotting columns. |
| `dashboard.py` | The Streamlit page; keeps the last valid view if a read fails. |
| `visualisation_config.py` | Checks the optional `visualisation` settings and fills in defaults. |

## 6. Check the project

```bash
python -m unittest discover -s checks -p "*.py" -v
```

Expected: **191 tests, all passed, zero skipped** (on Windows the Ctrl+C test is
skipped). Use `-p "test_visualisation.py"` or `-p "test_generator_extension.py"` to run
only the dashboard or only the simulation tests, and append `-k V1` (for example) to
focus on one exercise. A skipped test was not run; it does not count as passed.

The optional browser checks require the dashboard dependencies:

```bash
python -m unittest discover -s browser_checks -p "test_*.py" -v
```

Tests use temporary directories and do not overwrite the project's `data/` or `output/`.

## 7. Find the documentation

The finite, generator and dashboard guides were written while the project was being
built. Where they call a task unfinished or a future step, they describe that time.

| Topic | Read |
|---|---|
| Measurement rules | [Data contract](DATA_CONTRACT.md) |
| Finite pipeline | [Stage README](docs/finite/README.md) · [Assignment](docs/finite/STUDENT_GUIDE.md) · [Extension 1](docs/finite/EXTENSION_1.md) · [Solutions](docs/finite/SOLUTIONS.md) · [Validation](docs/finite/VALIDATION.md) · [Next step](docs/finite/NEXT_STEP.md) |
| Generators | [Stage README](docs/generators/README.md) · [Start here](docs/generators/01_START_HERE.md) · [Step by step](docs/generators/02_GENERATORS_STEP_BY_STEP.md) · [Configuration](docs/generators/03_CONFIG_AND_RUNNING.md) · [Recording](docs/generators/04_RECORDING_AND_OFFLINE.md) · [Towards visualisation](docs/generators/05_VISUALISATION_NEXT.md) · [Checklist](docs/generators/06_TASK_CHECKLIST.md) · [Solutions](docs/generators/SOLUTIONS.md) · [Notes sheet](docs/generators/PROGRESS.md) · [Changes](docs/generators/CHANGES.md) · [Validation](docs/generators/VALIDATION.md) · [Next step](docs/generators/NEXT_STEP.md) |
| Dashboard | [Start here](docs/dashboard/START_HERE.md) · [Solutions](docs/dashboard/SOLUTIONS.md) · [Changes](docs/dashboard/CHANGES.md) · [Checks](docs/dashboard/CHECKS.md) |
| Git | [Start here](GIT_START_HERE.md) · [Commands](docs/git/COMMANDS.md) · [Contributing](CONTRIBUTING.md) |
| Status | [Finite-data task map](PROGRESS.md) · [Validation record](VALIDATION.md) · [Compatibility](docs/COMPATIBILITY.md) |

## 8. Try three small changes

First, switch `input.format` to `json` and `input.path` to `../data/readings.json` in a
copy of `config/example.json` saved in `config/`. The selected calculations should stay
the same.

Second, set `calibration.enabled` to `false`. The selected mean should become
21.0 and `calibration_applied` should be false.

Third, set `selection.room` to a name absent from the data in file mode. The command
should succeed with an empty CSV (header only), count 0, and `null` statistics.

A relative **command-line config path** starts at your terminal's working directory.
Relative **paths inside that config file** start at the config file's own directory.

## 9. Boundaries to keep in mind

**Dashboard:** select a channel from the live snapshot while collection continues.
It uses two local processes and one writer per session; it is not an operating-system
service and has no authentication. Keep it bound to localhost.

**Collection:** simulated sensors produce the next reading only when the program asks
for it; slow processing can delay readings, and missed time slots are skipped. Display
history is bounded, but raw archives and logs can grow without limit. Recent readings
may be lost in a power failure.

**File mode:** loads the whole dataset into memory. Path collision checks are teaching
safeguards, not a security sandbox. A failed run can leave only some output files updated.

**Data:** input units are C, %, and hPa. There is no unit conversion, calibration
fitting, uncertainty propagation, outlier removal, duplicate rejection or timestamp
sorting of input. Calibration coefficients apply only to the selected series.
