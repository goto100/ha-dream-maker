"""Dream Maker cloud integration settings."""

from datetime import timedelta

DOMAIN = "dream_maker_cloud"
APPLICATION_FILE = "dream_maker_cloud.local.yaml"
POLL_INTERVAL = timedelta(minutes=5)
MAX_SAMPLE_AGE = 3 * POLL_INTERVAL

MEASUREMENTS = ("temp", "rh", "pm25", "co2")
