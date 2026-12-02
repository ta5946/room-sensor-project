"""Preview of the sensor analysis (team plan, step 2). A TEST page, not the dashboard.

Start it with:  python -m streamlit run analysis_preview.py --server.address=127.0.0.1

It reads the same latest.json as dashboard.py and shows the "sensor_analysis" field
written by the collector. It is read-only and never starts acquisition. It is also
an example for the Streamlit step: every number shown here comes from
sensor_analysis.py. Two exceptions, both labelled on the page:
  * a snapshot without "sensor_analysis" (e.g. the offline demo) is analysed here;
  * "Simulate a test spike" changes a COPY of the points and analyses that copy,
    because the simulator cannot produce spikes yet. Files are never changed.
"""
from pathlib import Path

import altair as alt
import streamlit as st

from dashboard_support import read_snapshot
from sensor_analysis import analyse_series
from trend_analysis import instant, linear_trend

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="Sensor analysis preview", layout="wide")
st.title("Sensor analysis preview")
st.caption("Test page for sensor_analysis.py · read-only · the collector does the calculations")

with st.sidebar:
    st.header("Data")
    st.button("Rescan session folders")
    candidates = sorted((ROOT / "output" / "sessions").glob("*/latest.json"), reverse=True)
    candidates += [ROOT / "data" / "dashboard_demo.json"]
    choice = st.selectbox("Snapshot source", [str(p.relative_to(ROOT)) for p in candidates])
    path = (ROOT / choice).resolve()
    paused = st.checkbox("Pause updates")
    interval = st.selectbox("Refresh interval (seconds)", [1, 2, 5])
    st.header("Test")
    spike = st.checkbox("Simulate a test spike",
                        help="Adds a spike to a copy of the points to show the detection.")
    spike_size = st.slider("Spike size", -8.0, 8.0, 3.0, 0.5, disabled=not spike)
    st.caption("The spike exists only on this page. The collector and files are unchanged.")


def number(value, digits=2):
    """Show unavailable values as a dash, never as zero."""
    return "—" if value is None else f"{value:.{digits}f}"


def analysis_of(snapshot: dict) -> tuple[list[dict], dict, str | None]:
    """Return the points and analysis to display, plus a note when computed here."""
    points = snapshot["points"]
    metric = snapshot["series"]["metric"]
    interval_s = snapshot.get("expected_interval_seconds")
    if spike and points:
        points = [p.copy() for p in points]
        target = len(points) * 2 // 3
        points[target]["value"] += spike_size
        return points, analyse_series(points, metric, expected_interval_seconds=interval_s), (
            f"Test spike of {spike_size:+.1f} added to point {target + 1} of {len(points)} "
            "(copy only). Analysis recomputed on this page.")
    if "sensor_analysis" in snapshot:
        return points, snapshot["sensor_analysis"], None
    return points, analyse_series(points, metric, expected_interval_seconds=interval_s), (
        "This snapshot has no sensor_analysis field (older file or demo): analysed on this page.")


def time_chart(points, result, unit, metric):
    """Measurements, trend, anomalies (red) and the alert / comfort limits."""
    trend = linear_trend(points)["fitted_values"]
    flags = result["anomalies"]["flags"]
    rows = [{"time": instant(p["time"]), "value": p["value"], "trend": t,
             "anomaly": "Anomaly" if f else "Normal"}
            for p, t, f in zip(points, trend, flags)]
    data = alt.Data(values=[{**r, "time": r["time"].isoformat()} for r in rows])
    x = alt.X("time:T", title="Recorded time")
    y_title = f"{metric} [{unit}]"
    values = [p["value"] for p in points]
    limits = result.get("limits") or {}
    shown = values + [limits[k] for k in ("comfort_low", "comfort_high") if k in limits]
    domain = [min(shown) - 0.5, max(shown) + 0.5]  # do NOT start the axis at zero
    y = alt.Y("value:Q", title=y_title, scale=alt.Scale(domain=domain, zero=False))
    layers = []
    if "comfort_low" in limits:
        band = alt.Chart(alt.Data(values=[{"low": limits["comfort_low"],
                                           "high": limits["comfort_high"]}]))
        layers.append(band.mark_rect(opacity=0.12, color="#2e9e5b").encode(
            y=alt.Y("low:Q", scale=alt.Scale(domain=domain, zero=False)), y2="high:Q"))
    base = alt.Chart(data)
    layers.append(base.mark_line(color="#4a7bd0").encode(x=x, y=y,
                  tooltip=[alt.Tooltip("time:T"), alt.Tooltip("value:Q", format=".3f")]))
    if any(t is not None for t in trend):
        layers.append(base.mark_line(color="#999999", strokeDash=[5, 4]).encode(
            x=x, y=alt.Y("trend:Q", scale=alt.Scale(domain=domain, zero=False))))
    layers.append(base.transform_filter(alt.datum.anomaly == "Anomaly").mark_point(
        color="#d62728", size=140, filled=True).encode(
        x=x, y=y, tooltip=[alt.Tooltip("time:T"), alt.Tooltip("value:Q", format=".3f")]))
    return alt.layer(*layers).properties(height=360)


def histogram_chart(distribution, unit):
    edges, counts = distribution["bin_edges"], distribution["counts"]
    rows = [{"from": edges[i], "to": edges[i + 1], "count": c,
             "label": f"{edges[i]:.2f}–{edges[i + 1]:.2f}"} for i, c in enumerate(counts)]
    return alt.Chart(alt.Data(values=rows)).mark_bar(color="#4a7bd0").encode(
        x=alt.X("label:N", sort=None, title=f"Value [{unit}]"),
        y=alt.Y("count:Q", title="Readings"),
        tooltip=["label:N", "count:Q"]).properties(height=300)


@st.fragment(run_every=None if paused else interval)
def show():
    try:
        snapshot = read_snapshot(path)
    except (OSError, ValueError) as error:
        st.warning(f"Could not read {path.name}: {error}")
        return
    series, unit = snapshot["series"], snapshot["series"]["unit"]
    st.subheader(f'{series["room"]} / {series["sensor_id"]} / {series["metric"]}')
    st.caption(f"Source: {path} · status: {snapshot.get('status')}")
    if not snapshot["points"]:
        st.info("No measurements yet. The first one arrives after one sensor interval.")
        return
    points, result, note = analysis_of(snapshot)
    if note:
        st.info(note)

    alerts, comfort = result.get("alerts"), result.get("comfort")
    anomalies = result["anomalies"]["anomalies"]
    latest_flagged = result["anomalies"]["flags"][-1] if result["anomalies"]["flags"] else False
    if alerts and alerts["current_level"] == "high":
        st.error(f"Too high: latest value is above {alerts['high']:g} {unit}.")
    elif alerts and alerts["current_level"] == "low":
        st.error(f"Too low: latest value is below {alerts['low']:g} {unit}.")
    if anomalies:
        st.warning(f"{len(anomalies)} anomal{'y' if len(anomalies) == 1 else 'ies'} in this window"
                   + (" (including the latest reading)." if latest_flagged else "."))
    if not anomalies and (not alerts or alerts["current_level"] == "normal"):
        st.success("No alerts and no anomalies in this window.")

    stats, fc = result["statistics"], result["forecast"]
    cards = st.columns(4)
    cards[0].metric(f"Latest [{unit}]", number(points[-1]["value"]))
    cards[1].metric(f"Mean [{unit}]", number(stats["mean"]))
    cards[2].metric("Comfort index", "—" if not comfort or comfort["score"] is None
                    else f"{comfort['score']:.0f} / 100",
                    help="Percentage of readings inside the comfortable band.")
    if comfort and comfort["state"]:
        cards[2].caption(f"Now: **{comfort['state']}** "
                         f"(band {comfort['band'][0]:g}–{comfort['band'][1]:g} {unit})")
    cards[3].metric(f"Forecast +{fc['minutes_ahead']:g} min [{unit}]", number(fc["value"]))

    st.markdown("**Measurements** · blue line: values · grey dashes: trend · "
                "red dots: anomalies · green band: comfortable range")
    st.altair_chart(time_chart(points, result, unit, series["metric"]), use_container_width=True)

    left, right = st.columns(2)
    with left:
        st.markdown("**Distribution**")
        st.altair_chart(histogram_chart(result["distribution"], unit), use_container_width=True)
        st.caption(f"Median {number(stats['median'])} · min {number(stats['minimum'])} · "
                   f"max {number(stats['maximum'])} · sample SD {number(stats['sample_sd'], 3)} {unit}")
    with right:
        st.markdown("**Anomalies** (|value − trend| > "
                    f"{result['anomalies']['threshold_sd']:g} × SD of residuals)")
        st.dataframe(anomalies or [{"result": "none"}], use_container_width=True)
        quality = result["data_quality"]
        st.markdown("**Data quality**")
        st.write(f"Completeness: {number(quality['completeness_percent'], 1)} % · "
                 f"gaps: {quality['gap_count'] if quality['gap_count'] is not None else '—'} · "
                 f"largest gap: {number(quality['largest_gap_seconds'], 1)} s")

    with st.expander("Alerts and sudden changes"):
        if alerts:
            st.write(f"Limits {alerts['low']:g} – {alerts['high']:g} {unit}: "
                     f"{alerts['low_count']} too low, {alerts['high_count']} too high.")
            st.dataframe(alerts["alerts"] or [{"result": "none"}], use_container_width=True)
        jumps = result.get("sudden_changes")
        if jumps:
            st.write(f"Jumps above {jumps['max_jump']:g} {unit} between consecutive readings "
                     f"(largest: {number(jumps['largest_jump'])}):")
            st.dataframe(jumps["alerts"] or [{"result": "none"}], use_container_width=True)
    with st.expander("Full sensor_analysis JSON"):
        st.json(result)


show()
