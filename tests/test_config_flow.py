"""Exercise real HA config flows and registries without a production installation."""

from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.dream_maker_aqara.const import DOMAIN, SENSOR_ID_SUFFIX
from tests.test_v2 import APP, DIGEST, PHONE, Vendor

CREDENTIALS = {"username": PHONE, "password": "test-password"}


class ConfigFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        resources = self.enterContext(ExitStack())
        directory = Path(resources.enter_context(TemporaryDirectory(dir=Path.cwd())))
        (directory / "custom_components").symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components", target_is_directory=True,
        )
        self.vendor = Vendor()
        resources.enter_context(patch("custom_components.dream_maker_aqara.async_get_clientsession", return_value=self.vendor))
        for method in ("async_bind", "start"):
            resources.enter_context(patch(f"homeassistant.components.http.server.HomeAssistantHTTP.{method}", autospec=True))
        resources.enter_context(patch("homeassistant.components.http.async_get_source_ip", return_value="127.0.0.1"))
        self.hass = HomeAssistant(str(directory))
        loader.async_setup(self.hass)
        self.hass.config.skip_pip = True
        result = await bootstrap.async_from_config_dict({
            "homeassistant": {"name": "Test", "time_zone": "UTC", "latitude": 0, "longitude": 0,
                              "elevation": 0, "unit_system": "metric", "country": "CN"},
            DOMAIN: dict(APP),
        }, self.hass)
        self.assertIs(result, self.hass)
        await self.hass.async_start()
        self.addAsyncCleanup(self.hass.async_stop)
        self.flow = self.hass.config_entries.flow
        self.entities = er.async_get(self.hass)
        self.devices = dr.async_get(self.hass)

    async def test_account_form_and_unavailable_device(self):
        self.hass.data.pop(DOMAIN)
        result = await self.flow.async_init(DOMAIN, context={"source": "user"})
        self.assertEqual(result["reason"], "missing_application")
        self.assertEqual(self.vendor.login_count, 0)
        self.hass.data[DOMAIN] = dict(APP)
        form = await self.flow.async_init(DOMAIN, context={"source": "user"})
        self.assertEqual({str(key) for key in form["data_schema"].schema}, {"username", "password"})
        self.vendor.login_reply = {"code": 101, "msg": "auth_key check failed"}
        denied = await self.flow.async_configure(form["flow_id"], CREDENTIALS)
        self.assertEqual(denied["errors"], {"base": "application_denied"})
        self.assertFalse(self.hass.config_entries.async_entries(DOMAIN))
        self.vendor.login_reply = None
        result = await self.flow.async_configure(form["flow_id"], CREDENTIALS)
        self.assertEqual(result["type"], "create_entry")
        entry = result["result"]
        await self.hass.async_block_till_done()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(dict(entry.data), {"username": PHONE, "password_digest": DIGEST})
        rows = er.async_entries_for_config_entry(self.entities, entry.entry_id)
        self.assertEqual(len(rows), 8)
        for row in rows:
            self.assertNotIn(self.hass.states.get(row.entity_id).state, ("unavailable", "unknown"))
        self.vendor.rooms["room-b"]["checker_status"]["update_time"] = 1
        await self.hass.config_entries.async_reload(entry.entry_id)
        for row in rows:
            state = self.hass.states.get(row.entity_id).state
            self.assertEqual(state == "unavailable", row.unique_id.startswith("vendor-id-b_"))
        again = await self.flow.async_init(DOMAIN, context={"source": "user"})
        duplicate = await self.flow.async_configure(again["flow_id"], CREDENTIALS)
        self.assertEqual(duplicate["reason"], "already_configured")

    async def test_upgrade_preserves_eight_entity_records(self):
        entry = config_entries.ConfigEntry(
            version=1, minor_version=1, domain=DOMAIN, title="Previous account",
            data={"source_entry_id": "former-aqara-account"}, unique_id="former-aqara-account",
            options={}, source="user", discovery_keys=MappingProxyType({}), subentries_data=(),
        )
        await self.hass.config_entries.async_add(entry)
        self.assertEqual(entry.version, 2)
        old_ids = ("O.dream.001122334455", "O.dream.abcdef000001")
        names = ("First monitor", "Second monitor")
        previous = {}
        for idx, old_id in enumerate(old_ids):
            device = self.devices.async_get_or_create(
                config_entry_id=entry.entry_id, identifiers={(DOMAIN, old_id)}, name=names[idx],
            )
            for key, suffix in SENSOR_ID_SUFFIX.items():
                row = self.entities.async_get_or_create(
                    "sensor", DOMAIN, f"{old_id}_{suffix}", config_entry=entry, device_id=device.id,
                    suggested_object_id=f"previous_{idx}_{key}",
                )
                previous[row.entity_id] = (row.id, row.device_id, row.unique_id)
        await self.hass.async_block_till_done()
        prompt = await self.flow.async_init(DOMAIN, context={"source": "user"})
        self.assertEqual(prompt["reason"], "upgrade_existing")
        reauth = next(f for f in self.flow.async_progress_by_handler(DOMAIN) if f["context"]["source"] == "reauth")
        match = await self.flow.async_configure(reauth["flow_id"], CREDENTIALS)
        self.assertEqual(match["step_id"], "match")
        options = match["data_schema"].schema
        self.assertEqual(len(options), 1)
        result = await self.flow.async_configure(match["flow_id"], {str(next(iter(options))): old_ids[1]})
        self.assertEqual(result["reason"], "reauth_successful")
        await self.hass.async_block_till_done()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(entry.unique_id, PHONE)
        self.assertNotIn("source_entry_id", entry.data)
        self.assertEqual(entry.data["registry_ids"]["vendor-id-b"], old_ids[1])
        for _ in range(2):
            registered = er.async_entries_for_config_entry(self.entities, entry.entry_id)
            self.assertEqual({r.entity_id:(r.id, r.device_id, r.unique_id) for r in registered}, previous)
            self.assertEqual(len(dr.async_entries_for_config_entry(self.devices, entry.entry_id)), 2)
            for entity_id in previous:
                self.assertNotIn(self.hass.states.get(entity_id).state, ("unknown", "unavailable"))
            self.assertTrue(await self.hass.config_entries.async_reload(entry.entry_id))
