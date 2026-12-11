"""Set up a Dream Maker account using the manufacturer's V2 service."""

from dataclasses import dataclass

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AccountDenied, ApplicationDenied, CloudError, DreamMakerClient, Monitor, SessionDenied
from .const import DOMAIN

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required("app_name"): vol.All(cv.string, vol.Length(min=1)),
        vol.Required("auth_key"): vol.All(cv.string, vol.Length(min=1)),
    }),
}, extra=vol.ALLOW_EXTRA)


@dataclass
class Account:
    client: DreamMakerClient
    monitors: list[Monitor]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    if DOMAIN in config:
        hass.data[DOMAIN] = config[DOMAIN]
    return True


def account_client(hass: HomeAssistant, data: dict) -> DreamMakerClient:
    if DOMAIN not in hass.data:
        raise ApplicationDenied("Configure the V2 application name and AuthKey for this installation")
    return DreamMakerClient(
        async_get_clientsession(hass), hass.data[DOMAIN], data[CONF_USERNAME], data["password_digest"],
    )


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.version == 1:
        # A 1.x entry holds an Aqara source ID, never Dream Maker credentials.
        # Keep its registry and data until the user signs in to the new service.
        hass.config_entries.async_update_entry(entry, version=2)
    return entry.version == 2


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if CONF_USERNAME not in entry.data:
        raise ConfigEntryAuthFailed("Sign in to Dream Maker to upgrade this account to V2")
    try:
        client = account_client(hass, entry.data)
        monitors = await client.monitors()
    except ApplicationDenied as err:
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
