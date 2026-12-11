"""Expose the four measurements in a single V2 monitor report."""

from functools import partial
import logging

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfDensity, UnitOfRatio, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .api import AccountDenied, CloudError, DreamMakerClient, Monitor, SessionDenied, hardware_key
from .const import DOMAIN, POLL_INTERVAL, SENSOR_ID_SUFFIX

_LOGGER = logging.getLogger(__name__)
SENSORS = (
    SensorEntityDescription(
        key="temp", device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="rh", device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="pm25", device_class=SensorDeviceClass.PM25,
        native_unit_of_measurement=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
    ),
    SensorEntityDescription(
        key="co2", device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
    ),
)


async def async_read_monitor(client: DreamMakerClient, monitor: Monitor) -> dict[str, float]:
    try:
        return await client.readings(monitor)
    except (AccountDenied, SessionDenied) as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CloudError as err:
        raise UpdateFailed(str(err)) from err


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    account = entry.runtime_data
    aliases = entry.data.get("registry_ids", {})
    for monitor in account.monitors:
        key = hardware_key(monitor.device_id)
        registry_id = aliases.get(key, key)
        coordinator = DataUpdateCoordinator(
            hass, _LOGGER, config_entry=entry, name=f"Dream Maker {monitor.name}",
            update_interval=POLL_INTERVAL, always_update=False,
            update_method=partial(async_read_monitor, account.client, monitor),
        )
        await coordinator.async_refresh()
        async_add_entities([
            AirQualitySensor(coordinator, monitor, registry_id, description) for description in SENSORS
        ])


class AirQualitySensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, monitor: Monitor, registry_id: str, description: SensorEntityDescription):
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{registry_id}_{SENSOR_ID_SUFFIX[description.key]}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, registry_id)}, name=monitor.name, manufacturer="Dream Maker",
            model="Air quality monitor",
        )

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.key)

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None
