"""Set up a Dream Maker account directly with the manufacturer's cloud."""

from dataclasses import dataclass
from pathlib import Path

import yaml

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AccountDenied, ApplicationConfigError, ApplicationDenied, CloudError, DreamMakerClient, Monitor, SessionDenied
from .const import APPLICATION_FILE, DOMAIN

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR]


@dataclass
class Account:
    client: DreamMakerClient
    monitors: list[Monitor]


def _read_application(path: Path) -> dict[str, str]:
    try:
        app = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as err:
        raise ApplicationConfigError(f"Could not read {APPLICATION_FILE} ({type(err).__name__})") from None
    if not isinstance(app, dict) or any(
        not isinstance(app.get(k), str) or not app[k].strip() for k in ("app_name", "auth_key")
    ):
        raise ApplicationConfigError(f"{APPLICATION_FILE} needs an application name and AuthKey")
    return {k: app[k].strip() for k in ("app_name", "auth_key")}


async def async_account_client(hass: HomeAssistant, data: dict) -> DreamMakerClient:
    app = await hass.async_add_executor_job(_read_application, Path(hass.config.path(APPLICATION_FILE)))
    return DreamMakerClient(
        async_get_clientsession(hass), app, data[CONF_USERNAME], data["password_digest"],
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        client = await async_account_client(hass, entry.data)
        monitors = await client.monitors()
    except (ApplicationConfigError, ApplicationDenied) as err:
        raise ConfigEntryError(str(err)) from err
    except (AccountDenied, SessionDenied) as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CloudError as err:
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = Account(client, monitors)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
