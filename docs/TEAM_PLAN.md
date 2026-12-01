# Team plan

We extend the room-sensor project in three steps: more sensors, data analysis, and a
Streamlit dashboard showing everything. The groups work **one after another**. Each
group starts from the merged work of the one before.

| Step | Group | Goal | Members |
|---|---|---|---|
| 1 | Sensors | Publish humidity and the other sensors | Matteo, Adriano |
| 2 | Graphics and data analysis | Mean, distribution and errors for each sensor | Joao, Javier |
| 3 | Streamlit | Display all sensors and their analysis | Tjas |

## Where we start

- Temperature, humidity and pressure are already simulated and recorded in `raw.jsonl`.
- Only one sensor series (laboratory temperature) is written to `latest.json` and shown.
- The dashboard only displays results. Calculations belong in the collector (`run.py`).

## Step 1: Sensors

- [ ] Add an `all_series` list to `latest.json` with humidity and the other sensors.
- [ ] Keep the existing `latest.json` fields, so the current dashboard still works.
- [ ] Give each sensor its own optional calibration settings.
- [ ] Add optional drift and spikes to the simulator (off by default), so there are errors to find.
- [ ] Add tests.

Main files: `simulation.py`, `streaming.py`, `run_stream.py`, `run_configuration.py`

**Done when:** `latest.json` contains every configured sensor and the old dashboard still runs.

## Step 2: Graphics and data analysis

For each sensor:

- [ ] Mean, as well as the other summary statistics that already exist.
- [ ] Distribution: histogram data.
- [ ] Errors: residual = measured value minus trend. Flag points beyond a threshold.
- [ ] Add the results to the `all_series` list in `latest.json`.
- [ ] Add tests.

Main files: `trend_analysis.py` or a new analysis file, `run_stream.py`

Write the calculations as functions without file access, like those in `trend_analysis.py`.

**Done when:** every sensor in `latest.json` has its mean, distribution and errors.

## Step 3: Streamlit

- [ ] Show all sensors, with a selector or tabs.
- [ ] Show the mean, histogram and flagged errors.
- [ ] Fix the flat chart (its temperature axis starts at 0).
- [ ] Update the dashboard checks and add tests.

Main files: `dashboard.py`, `dashboard_support.py`

**Done when:** all sensors are visible live and a simulated spike is flagged.

## To agree before step 1

- **Errors:** suggested threshold is 3 standard deviations of the residuals.

## How we work

1. Update `main` and create a branch, for example `feature/sensors`.
2. Make the change and run `python -m unittest discover -s checks -p "*.py"`.
3. Ask another group for a review, then merge into `main`.
4. The next group updates `main` and starts.

While waiting, review the current step or try ideas on a recorded `raw.jsonl`. See
[CONTRIBUTING.md](../CONTRIBUTING.md) for the team rules.

## Extra, if there is time

- Predictions: a short forecast, compared with later measurements.
- A new sensor type, such as CO₂.
