"""Identifiers used by existing Home Assistant installations."""

from datetime import timedelta

DOMAIN = "dream_maker_aqara"
POLL_INTERVAL = timedelta(minutes=5)
MAX_SAMPLE_AGE = 3 * POLL_INTERVAL

# Keep the unique ID suffixes registered by 1.x for Recorder and Home bridges.
SENSOR_ID_SUFFIX = {"temp": "0.1.85", "rh": "0.2.85", "pm25": "0.20.85", "co2": "0.6.85"}
