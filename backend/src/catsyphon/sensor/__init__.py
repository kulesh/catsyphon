"""The sensor: a single-file log shipper that runs on developer machines."""

from pathlib import Path

SENSOR_SCRIPT = Path(__file__).parent / "sensor.py"
