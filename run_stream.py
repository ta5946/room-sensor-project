"""Orchestrate one acquisition session; keep the data flow visible.

This is the effectful outer layer: time, logging and files belong here. Small
transformations stay in streaming.py. No web server or plot loop is started.
"""
from collections import deque
from datetime import datetime, timezone
from itertools import islice
import logging
from pathlib import Path
import time

from calibration import calibrate_reading
from recording import (append_prediction, append_reading, create_session,
                       serialisable_config, write_snapshot)
from sensor_analysis import add_sensor_analysis, predict_next
from simulation import simulate_sensors
from streaming import build_snapshot
from trend_analysis import add_trends
from visualisation_config import DEFAULTS

LOGGER = logging.getLogger(__name__)


def run_simulation(config: dict) -> Path:
    """Run until a count limit or Ctrl+C; archive raw data before processing it."""
    session = create_session(config)
    raw_path = session / "raw.jsonl"
    prediction_path = session / "predictions.jsonl"
    LOGGER.info("Recording session: %s", session)
    print(f"Session: {session}", flush=True)
    print("First reading arrives after its configured interval. Stop with Ctrl+C.", flush=True)
    print(f'Offline analysis: python run.py "{session / "offline_config.json"}"', flush=True)

    count = 0  # Counts ALL raw records, not just the selected plot series.
    selected_count = 0
    started = time.monotonic()
    status = "running"
    metadata = {"started_at": datetime.now(timezone.utc).isoformat(),
                "config": serialisable_config(config), "status": status,
                "records_saved": 0, "selected_records": 0, "predictions_saved": 0}
    view = config.get("visualisation", DEFAULTS)
    sensors = config["simulation"]["sensors"]
    keys = ("room", "sensor_id", "metric")
    selected_identity = tuple(config["selection"][key] for key in keys)
    window_size = config["stream"]["window_size"]
    sensors_by_identity = {
        tuple(sensor[key] for key in keys): sensor for sensor in sensors
    }
    identities = [tuple(sensor[key] for key in keys) for sensor in sensors]
    windows = {}
    channel_counts = {}
    channel_prediction_counts = {}
    channel_documents = {}
    for identity in identities:
        sensor = sensors_by_identity[identity]
        selection = {key: sensor[key] for key in keys}
        windows[identity] = deque(maxlen=window_size)
        channel_counts[identity] = 0
        channel_prediction_counts[identity] = 0
        initial = add_trends(
            build_snapshot([], selection, config["calibration"], window_size),
            view["moving_average_samples"])
        channel_documents[identity] = {
            **initial,
            "prediction": predict_next([], sensor["interval_seconds"],
                                       window_size=window_size),
        }

    def publish():
        """One writer publishes a complete bounded snapshot; no browser is involved."""
        document = channel_documents[selected_identity].copy()
        document.update(schema_version=1, source_mode="simulation", status=status,
                        records_saved=count, selected_records=selected_count,
                        predictions_saved=metadata["predictions_saved"],
                        started_at=metadata["started_at"],
                        published_at=datetime.now(timezone.utc).isoformat(),
                        expected_interval_seconds=sensors_by_identity[
                            selected_identity]["interval_seconds"],
                        channels=[{**channel_documents[identity],
                                   "expected_interval_seconds":
                                       sensors_by_identity[identity]["interval_seconds"],
                                   "selected_records": channel_counts[identity],
                                   "predictions_saved": channel_prediction_counts[identity]}
                                  for identity in identities])
        document = add_sensor_analysis(document)
        write_snapshot(session / "latest.json", document)

    write_snapshot(session / "session.json", metadata)
    publish()
    print(f'Dashboard: python -m streamlit run dashboard.py --server.address=127.0.0.1 -- "{session / "latest.json"}"', flush=True)
    source = simulate_sensors(config["simulation"]["sensors"])
    limit = config["simulation"]["max_readings"]
    incoming = source if limit is None else islice(source, limit)
    try:
        # Exclusive creation protects existing archives; each handle stays open.
        with raw_path.open("x", encoding="utf-8", newline="\n") as output, \
                prediction_path.open("x", encoding="utf-8", newline="\n") as predictions:
            for raw in incoming:
                append_reading(output, raw, config["recording"]["fsync"])
                count += 1
                LOGGER.debug("Recorded %s / %s / %s", raw["room"],
                             raw["sensor_id"], raw["metric"])
                identity = tuple(raw[key] for key in keys)
                corrected = (calibrate_reading(raw, config["calibration"]["scale"],
                                               config["calibration"]["offset"])
                             if config["calibration"]["enabled"] else raw.copy())
                windows[identity].append(corrected)
                channel_counts[identity] += 1
                channel_document = add_trends(
                    build_snapshot(list(windows[identity]),
                                   {key: raw[key] for key in keys},
                                   config["calibration"], window_size),
                    view["moving_average_samples"])
                prediction = predict_next(
                    channel_document["points"],
                    sensors_by_identity[identity]["interval_seconds"],
                    window_size=window_size)
                channel_documents[identity] = {**channel_document,
                                               "prediction": prediction}
                if prediction["value"] is not None:
                    append_prediction(predictions, {
                        "series": channel_document["series"],
                        **prediction,
                    }, config["recording"]["fsync"])
                    metadata["predictions_saved"] += 1
                    channel_prediction_counts[identity] += 1
                if identity == selected_identity:
                    selected_count += 1
                publish()
                current = channel_documents[identity]
                last = corrected
                print(f'{last["time"]} | {last["metric"]}={last["value"]:.3f} '
                      f'{last["unit"]} | window n={current["summary"]["count"]} '
                      f'mean={current["summary"]["mean"]:.3f}', flush=True)
        status = "completed"  # The finite prefix was exhausted normally.
    except KeyboardInterrupt:
        status = "interrupted"
        LOGGER.info("Ctrl+C received; closing the current recording.")
    except Exception as error:
        status = "failed"
        metadata["error"] = f"{type(error).__name__}: {error}"
        raise  # A storage/processing error must produce a non-zero exit status.
    finally:
        source.close()
        metadata.update(status=status, records_saved=count, selected_records=selected_count,
                        finished_at=datetime.now(timezone.utc).isoformat(),
                        elapsed_seconds=time.monotonic() - started)
        # Preserve an original failure even if a full disk prevents final metadata.
        try:
            write_snapshot(session / "session.json", metadata)
            publish()
        except OSError:
            if status != "failed":
                raise
            LOGGER.exception("Could not write final metadata; raw data may still be readable.")
    print(f"Saved {count} raw readings; {selected_count} selected. Status: {status}.", flush=True)
    LOGGER.info("Session %s: %d raw readings saved", status, count)
    return session
