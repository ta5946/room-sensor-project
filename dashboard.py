"""A read-only Streamlit page. Start it with `python -m streamlit run dashboard.py`.

Never import or call simulate_sensors here: UI reruns must not own acquisition.
The only retained data is one bounded, last-good snapshot per browser session.
"""
from datetime import datetime, timezone
from pathlib import Path
import sys

import altair as alt
import streamlit as st

from dashboard_support import (analysis_status, anomaly_column, chart_columns, freshness,
                               histogram_rows, prediction_row, read_snapshot)

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="Room sensors", layout="wide")
st.title("Room sensor monitor")
st.caption("Read-only dashboard · switch measurement series while collection continues")

# A new session appears after a full rerun. Do not silently switch the chosen run.
with st.sidebar:
    st.header("Data and display")
    st.button("Rescan session folders")
    candidates = [ROOT / "data" / "dashboard_demo.json"]
    candidates += sorted((ROOT / "output" / "sessions").glob("*/latest.json"), reverse=True)
    candidates += sorted((ROOT / "output").glob("*.latest.json"))
    supplied_path = sys.argv[1] if len(sys.argv) == 2 else ""
    choice = st.selectbox("Snapshot source", ["Custom path"] + [str(p.relative_to(ROOT)) for p in candidates],
                          index=0 if supplied_path else 1, key="snapshot_choice")
    if choice == "Custom path":
        text = st.text_input("Snapshot path", value=supplied_path, key="snapshot_path")
        path = (ROOT / Path(text).expanduser()).resolve() if text.strip() else None
    else:
        path = (ROOT / choice).resolve()
    st.caption("Relative paths start beside dashboard.py. Custom paths can be absolute.")
    paused = st.checkbox("Pause display updates", key="paused")
    interval = st.selectbox("Refresh interval (seconds)", [1, 2, 5], key="refresh_seconds")
    refresh_once = st.button("Read once now")
    show_average = st.checkbox("Show moving average", value=True, key="show_average")
    show_trend = st.checkbox("Show linear trend", value=True, key="show_trend")
    show_prediction = st.checkbox("Show prediction", value=True, key="show_prediction")
    st.caption("Pause affects this browser only. It does not stop the collector.")

# Changing the source must never show cached data from a different session.
if st.session_state.get("active_path") != str(path):
    st.session_state.active_path = str(path)
    st.session_state.last_good = None
    st.session_state.read_problem = None
if refresh_once:
    st.session_state.read_once = True


def number_text(value, digits=3):
    """Display undefined statistics as a dash, not as a numerical zero."""
    return "—" if value is None else f"{value:.{digits}f}"


CURVE_COLOURS = {"Measurement": "#0068c9", "Moving average": "#83c9ff", "Linear trend": "#808080"}
PREDICTION_COLOUR = "#ff8700"  # orange: distinct from the blue line and the red anomalies


def time_chart(columns: dict, curves: list[str], y_title: str, prediction=None):
    """Selected curves as lines, flagged anomalies as red points, and the prediction.

The y axis fits the data instead of starting at zero. Red is kept for anomalies.
The prediction is an orange diamond at its target time; a vertical bar shows its
95 % range when one was published. Its shape keeps it apart from the anomalies.
"""
    times = [time.isoformat() for time in columns["Time (UTC)"]]
    x = alt.X("Time (UTC):T", title="Recorded time")
    if prediction is not None:
        # Padding keeps the prediction, the right-most mark, clear of the plot edge.
        x = alt.X("Time (UTC):T", title="Recorded time", scale=alt.Scale(padding=12))
    y = alt.Y("Value:Q", title=y_title, scale=alt.Scale(zero=False))
    tooltip = [alt.Tooltip("Time (UTC):T"), alt.Tooltip("Value:Q", format=".3f")]
    layers = []
    if "Daily minimum" in columns and "Daily maximum" in columns:
        daily_ranges = [{
            "Time (UTC)": time,
            "Minimum": minimum,
            "Maximum": maximum,
            "Samples": samples,
        } for time, minimum, maximum, samples in zip(
            times, columns["Daily minimum"], columns["Daily maximum"],
            columns["Daily samples"])]
        layers.append(alt.Chart(alt.Data(values=daily_ranges)).mark_rule(
            color="#6baed6", opacity=0.55, strokeWidth=6).encode(
                x=x,
                y=alt.Y("Minimum:Q", title=y_title, scale=alt.Scale(zero=False)),
                y2="Maximum:Q",
                tooltip=[
                    alt.Tooltip("Time (UTC):T", title="UTC day"),
                    alt.Tooltip("Minimum:Q", format=".3f"),
                    alt.Tooltip("Maximum:Q", format=".3f"),
                    alt.Tooltip("Samples:Q", title="Readings that day", format="d"),
                ]))
    lines = []
    for curve in curves:
        for index, (time_value, value) in enumerate(zip(times, columns[curve])):
            if value is None:
                continue
            row = {"Time (UTC)": time_value, "Curve": curve, "Value": value}
            if "Daily samples" in columns:
                row["Samples"] = columns["Daily samples"][index]
            lines.append(row)
    line_tooltip = ["Curve:N"] + tooltip
    if "Daily samples" in columns:
        line_tooltip.append(alt.Tooltip("Samples:Q", title="Readings that day", format="d"))
    layers.append(alt.Chart(alt.Data(values=lines)).mark_line().encode(
        x=x, y=y, color=alt.Color("Curve:N", title=None, scale=alt.Scale(
            domain=curves, range=[CURVE_COLOURS[curve] for curve in curves])),
        tooltip=line_tooltip))
    flagged = [{"Time (UTC)": time, "Value": value}
               for time, value in zip(times, columns.get("Anomaly", [])) if value is not None]
    if flagged:
        layers.append(alt.Chart(alt.Data(values=flagged)).mark_point(
            color="red", filled=True, size=120).encode(x=x, y=y, tooltip=tooltip))
    if prediction is not None:
        row = {**prediction, "Time (UTC)": prediction["Time (UTC)"].isoformat()}
        target = alt.Chart(alt.Data(values=[row]))
        hover = [alt.Tooltip("Time (UTC):T", title="Expected at"),
                 alt.Tooltip("Value:Q", title="Prediction", format=".3f")]
        if prediction["Lower"] is not None:
            hover += [alt.Tooltip("Lower:Q", title="95 % low", format=".3f"),
                      alt.Tooltip("Upper:Q", title="95 % high", format=".3f")]
            layers.append(target.mark_rule(color=PREDICTION_COLOUR, strokeWidth=2).encode(
                x=x, y=alt.Y("Lower:Q", scale=alt.Scale(zero=False)), y2="Upper:Q",
                tooltip=hover))
        layers.append(target.mark_point(shape="diamond", color=PREDICTION_COLOUR,
                                        filled=True, size=140).encode(x=x, y=y, tooltip=hover))
    return alt.layer(*layers).properties(width="container", height=370)


def histogram_chart(rows: list[dict], unit: str):
    """One bar per published class, placed between its edges on a numeric axis."""
    return alt.Chart(alt.Data(values=rows)).mark_bar().encode(
        x=alt.X("From:Q", bin="binned", title=f"Value [{unit}]"), x2="To:Q",
        y=alt.Y("Readings:Q", title="Readings"),
        tooltip=[alt.Tooltip("From:Q", format=".3f"), alt.Tooltip("To:Q", format=".3f"),
                 "Readings:Q"]).properties(width="container", height=300)


@st.fragment(run_every=None if paused else interval)
def display_snapshot():
    """Refresh only the view. Failed reads keep an explicitly labelled old plot."""
    if path is None:
        st.info("Choose a snapshot or paste the path printed by the collector.")
        return
    forced = st.session_state.pop("read_once", False)
    if not paused or forced:
        try:
            st.session_state.last_good = read_snapshot(path)
            st.session_state.read_problem = None
        except NotImplementedError as error:
            st.info(f"Student task: {error}")
            return
        except (OSError, ValueError) as error:
            st.session_state.read_problem = str(error)

    snapshot = st.session_state.last_good
    if paused:
        st.info("Display paused. The collector continues independently. Use 'Read once now' for a single refresh.")
    if st.session_state.read_problem:
        st.warning("Snapshot unavailable; keeping the last valid view. " + st.session_state.read_problem)
    if snapshot is None:
        st.info("No snapshot loaded yet. Start the collector, or select the offline demo.")
        return

    channels = snapshot.get("channels")
    if channels:
        identities = [tuple(channel["series"][key]
                            for key in ("room", "sensor_id", "metric"))
                      for channel in channels]
        initial = tuple(snapshot["series"][key]
                        for key in ("room", "sensor_id", "metric"))
        labels = [f"{index + 1}. {' / '.join(identity)}"
                  for index, identity in enumerate(identities)]
        selected_label = st.selectbox(
            "Measurement series",
            labels,
            index=identities.index(initial) if initial in identities else 0,
            key=f"series_selection:{path}")
        channel = channels[labels.index(selected_label)]
        # A channel never inherits the selected series' analysis or prediction.
        snapshot = {key: value for key, value in snapshot.items()
                    if key not in {"channels", "sensor_analysis", "prediction"}}
        snapshot.update(channel)

    series = snapshot["series"]
    st.subheader(f'{series["room"]} / {series["sensor_id"]} / {series["metric"]}')
    level, message = freshness(snapshot, datetime.now(timezone.utc))
    getattr(st, level)(message)
    st.caption(f"Source: {path}")
    if snapshot.get("analysis_note"):
        st.warning("Trend analysis is unfinished: " + snapshot["analysis_note"])
    if not snapshot["points"]:
        st.info("This snapshot contains no selected measurements yet.")
        return

    summary, unit = snapshot["summary"], series["unit"]
    daily_summary = snapshot.get("aggregation", {}).get("period") == "day"
    sensor_analysis = snapshot.get("sensor_analysis")
    if sensor_analysis:
        for level, message in analysis_status(sensor_analysis, unit):
            getattr(st, level)(message)
    analysis = snapshot.get("analysis")
    slope = analysis["trend"]["slope_per_minute"] if analysis else None
    comfort = sensor_analysis.get("comfort") if sensor_analysis else None
    score = comfort["score"] if comfort else None
    prediction = snapshot.get("prediction")
    predicted = prediction_row(snapshot)
    cards = st.columns(6)
    cards[0].metric(f"{'Latest daily mean' if daily_summary else 'Latest'} [{unit}]",
                    number_text(snapshot["points"][-1]["value"]))
    cards[1].metric(f"{'Mean of daily means' if daily_summary else 'Window mean'} [{unit}]",
                    number_text(summary["mean"]))
    cards[2].metric("Days represented" if daily_summary else "Points in window",
                    str(summary["count"]))
    trend_value = slope * 1440 if daily_summary and slope is not None else slope
    trend_unit = "day" if daily_summary else "min"
    cards[3].metric(f"Trend [{unit}/{trend_unit}]", number_text(trend_value, 4))
    cards[4].metric("Comfort index", "—" if score is None else f"{score:.0f} / 100",
                    help="Share of readings in this window inside the comfortable band.")
    cards[5].metric(f"Next reading [{unit}]", number_text(predicted["Value"] if predicted else None),
                    help="Mean of the recent readings: an estimate of the next one, not a guarantee.")
    if predicted and predicted["Lower"] is not None:
        cards[5].caption(f'95 % range: {number_text(predicted["Lower"])}–{number_text(predicted["Upper"])}')
    elif predicted:
        cards[5].caption("No range: fewer than 10 readings in the window")
    elif prediction and prediction["status"] == "warming_up":
        cards[5].caption(f'Warming up: {prediction["sample_count"]} / '
                         f'{prediction["minimum_samples"]} readings')
    if daily_summary:
        st.caption("Trend is fitted to daily means. Vertical ranges show each day's "
                   "minimum–maximum; hover for its sample count.")
    else:
        st.caption("The slope describes this window; it is not a forecast or a significance test.")

    try:
        columns = chart_columns(snapshot)
    except NotImplementedError as error:
        st.info(f"Student task: {error}")
        return
    if sensor_analysis:
        columns["Anomaly"] = anomaly_column(snapshot)
    curves = ["Measurement"]
    if show_average and "Moving average" in columns:
        curves.append("Moving average")
    if show_trend and "Linear trend" in columns:
        curves.append("Linear trend")
    shown_prediction = predicted if show_prediction else None
    st.altair_chart(time_chart(columns, curves, f'{series["metric"]} [{unit}]', shown_prediction))
    if shown_prediction:
        st.caption("Orange diamond: predicted next reading at its expected time; "
                   "the bar is its approximate 95 % range.")
    st.caption("Recorded timestamps determine spacing. Hover for exact values; chart timezone display can depend on your browser.")
    range_label = "Daily-mean min–max" if daily_summary else "Min–max"
    st.write(f'Median: {number_text(summary["median"])} {unit} · '
             f'{range_label}: {number_text(summary["minimum"])}–{number_text(summary["maximum"])} {unit} · '
             f'Sample SD: {number_text(summary["sample_sd"])} {unit}')
    if daily_summary:
        st.caption(f'Last UTC day: {snapshot["points"][-1]["time"][:10]} | '
                   f'Readings summarized: {snapshot.get("readings_simulated", "unknown")}')
    else:
        st.caption(f'Last measurement: {snapshot["points"][-1]["time"]} | '
                   f'Raw records at publication: {snapshot.get("records_saved", "unknown")} | '
                   f'Selected records: {snapshot.get("selected_records", "unknown")}')
    if sensor_analysis:
        left, right = st.columns(2)
        left.markdown("**Distribution**")
        left.altair_chart(histogram_chart(histogram_rows(sensor_analysis["distribution"]), unit))
        anomalies = sensor_analysis["anomalies"]
        right.markdown(f'**Anomalies** (|value − trend| > {anomalies["threshold_sd"]:g} × SD of residuals)')
        right.dataframe(anomalies["anomalies"] or [{"result": "none"}])
        quality = sensor_analysis["data_quality"]
        completeness, gaps = quality["completeness_percent"], quality["gap_count"]
        largest = quality["largest_gap_seconds"]
        st.caption(f'Data quality: completeness {"—" if completeness is None else f"{completeness:.1f} %"} · '
                   f'gaps: {"—" if gaps is None else gaps} · '
                   f'largest gap: {"—" if largest is None else f"{largest:.1f} s"}')
    with st.expander("Window data and snapshot metadata"):
        st.dataframe(columns)
        st.json({key: value for key, value in snapshot.items()
                 if key not in {"points", "analysis", "channels"}})


display_snapshot()
