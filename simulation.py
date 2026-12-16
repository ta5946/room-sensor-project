"""Create infinite simulated measurements; the consumer decides when to stop.

G1 generates numbers without waiting. G2 waits without generating data. The
supplied scheduler combines them for several sensor channels and shares
room-level temperature variation. All clocks can be replaced in tests, but
normal runs use actual elapsed time.
"""
from datetime import datetime, timezone
from math import cos, isfinite, pi
import random
import time
from typing import Callable, Iterator, Optional

from records import UNITS, parse_record

WEATHER_PERSISTENCE = 0.85
WEATHER_INNOVATION_STD = 0.45
DAILY_TEMPERATURE_AMPLITUDE = 1.2
SECONDS_PER_DAY = 24 * 60 * 60


class _RoomTemperatureModel:
    """Provide a seeded, slowly changing weather offset plus a daily room cycle."""

    def __init__(self, seed: int):
        self._rng = random.Random(seed ^ 0x5EED)
        self._origin_date = None
        self._daily_offsets = [0.0]

    def __call__(self, when: datetime) -> float:
        when = when.astimezone(timezone.utc)
        if self._origin_date is None:
            self._origin_date = when.date()
        day_index = (when.date() - self._origin_date).days
        while len(self._daily_offsets) <= day_index + 1:
            previous = self._daily_offsets[-1]
            self._daily_offsets.append(
                WEATHER_PERSISTENCE * previous
                + self._rng.gauss(0.0, WEATHER_INNOVATION_STD))

        fraction = (when.hour * 3600 + when.minute * 60 + when.second
                    + when.microsecond / 1_000_000) / SECONDS_PER_DAY
        today = self._daily_offsets[day_index]
        tomorrow = self._daily_offsets[day_index + 1]
        weather = today + (tomorrow - today) * fraction
        daily_cycle = DAILY_TEMPERATURE_AMPLITUDE * cos(2 * pi * (fraction - 15 / 24))
        adjustment = weather + daily_cycle
        if not isfinite(adjustment):
            raise ValueError("The simulated room temperature variation overflowed.")
        return adjustment


def sensor_values(
        sensor: dict,
        mean_adjustment: Optional[Callable[[], float]] = None) -> Iterator[float]:
    """SOLUTION G1: yield seeded noisy values forever, retaining no history.

Use a private Random instance, not random.seed(). Temperature is in C, humidity
in percent, pressure in hPa. The clipping is a teaching model, not sensor physics.
"""
    rng = random.Random(sensor["seed"])
    while True:
        adjustment = mean_adjustment() if mean_adjustment is not None else 0.0
        value = rng.gauss(sensor["mean"] + adjustment, sensor["noise_std"])
        if not isfinite(value):
            raise ValueError("The simulated value overflowed; reduce mean/noise_std.")
        if sensor["metric"] == "humidity":
            value = min(100.0, max(0.0, value))
        elif sensor["metric"] == "pressure":
            value = max(0.0, value)
        yield value


def _temperature_adjustment(sensor: dict, temperature_sensor: dict,
                            latest_temperatures: dict) -> Callable[[], float]:
    """Return the dependent channel's mean adjustment for its room."""
    room = sensor["room"]
    baseline = temperature_sensor["mean"]
    if sensor["metric"] == "humidity":
        sensitivity = -2.0
    else:
        baseline_kelvin = baseline + 273.15
        if baseline_kelvin <= 0:
            raise ValueError(
                f"Pressure in room {room!r} requires a temperature above absolute zero.")
        sensitivity = sensor["mean"] / baseline_kelvin
    return lambda: sensitivity * (latest_temperatures[room] - baseline)


def wait_until(deadline: float, clock: Callable = time.monotonic,
               sleep: Callable = time.sleep) -> None:
    """SOLUTION G2: wait until an absolute monotonic deadline, without busy-waiting.

Recheck after sleeping. An OS can wake us late; a test sleeper can wake us early.
Neither case should cause us to deliberately emit before the deadline.
"""
    remaining = deadline - clock()
    while remaining > 0:
        sleep(remaining)
        remaining = deadline - clock()


def utc_now() -> datetime:
    """Use wall-clock UTC for stored timestamps, not for scheduling delays."""
    return datetime.now(timezone.utc)


def simulate_sensors(sensors: list[dict], *, clock: Callable = time.monotonic,
                     sleep: Callable = time.sleep,
                     now: Callable = utc_now) -> Iterator[dict]:
    """WORKED SCHEDULER: yield one due reading at a time, indefinitely.

Each configured item is one (room, sensor_id, metric) channel. Configuration is
validated before this function is used. Ties follow configuration order. The
first reading is due AFTER its first interval, not immediately at startup.
Humidity and pressure use the latest emitted temperature in their room; before
that room's first temperature reading, its configured temperature mean is used.
Temperature readings are Gaussian around a shared room baseline that follows a
seeded daily cycle and slowly changing weather offset.
"""
    if not sensors:
        raise ValueError("Configure at least one sensor channel.")

    temperature_channels = {}
    dependent_rooms = {
        sensor["room"] for sensor in sensors
        if sensor["metric"] in {"humidity", "pressure"}
    }
    for sensor in sensors:
        if sensor["metric"] == "temperature":
            temperature_channels.setdefault(sensor["room"], []).append(sensor)
    for room in dependent_rooms:
        matches = temperature_channels.get(room, [])
        if not matches:
            raise ValueError(f"Humidity or pressure in room {room!r} needs a temperature channel.")
        if len(matches) != 1:
            raise ValueError(
                f"Humidity or pressure in room {room!r} needs exactly one temperature channel.")

    latest_temperatures = {
        room: channels[0]["mean"] for room, channels in temperature_channels.items()
    }
    temperature_models = {}
    for sensor in sensors:
        if sensor["metric"] == "temperature" and sensor["room"] not in temperature_models:
            temperature_models[sensor["room"]] = _RoomTemperatureModel(sensor["seed"])
    # A single consumer advances this generator. There are no background threads.
    streams = []
    for sensor in sensors:
        if sensor["metric"] == "temperature":
            model = temperature_models[sensor["room"]]
            streams.append(sensor_values(sensor, lambda model=model: model(now())))
        elif sensor["metric"] in {"humidity", "pressure"}:
            adjustment = _temperature_adjustment(
                sensor, temperature_channels[sensor["room"]][0], latest_temperatures)
            streams.append(sensor_values(sensor, adjustment))
        else:
            streams.append(sensor_values(sensor))
    start = clock()  # Generator execution begins on its first next(), not creation.
    deadlines = [start + sensor["interval_seconds"] for sensor in sensors]
    try:
        while True:
            # Choose the next due channel; do not sleep once for every sensor.
            index = min(range(len(sensors)), key=lambda i: deadlines[i])
            sensor = sensors[index]
            due = deadlines[index]
            wait_until(due, clock, sleep)
            emitted = clock()
            value = next(streams[index])
            if sensor["metric"] == "temperature":
                latest_temperatures[sensor["room"]] = value
            reading = parse_record({
                "time": now().isoformat(), "room": sensor["room"],
                "sensor_id": sensor["sensor_id"], "metric": sensor["metric"],
                "value": value, "unit": UNITS[sensor["metric"]],
            })
            # Normally preserve the phase (5, 10, 15...). If processing falls far
            # behind, emit ONE reading and rebase, rather than invent a backlog.
            following = due + sensor["interval_seconds"]
            if following <= emitted:
                following = emitted + sensor["interval_seconds"]
            deadlines[index] = following
            yield reading
    finally:
        # Explicitly close child generators when a limit or Ctrl+C stops the run.
        for stream in streams:
            stream.close()
