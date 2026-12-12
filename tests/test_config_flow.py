"""Exercise real HA config flows and registries without a production installation."""

from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.dream_maker_cloud.const import APPLICATION_FILE, DOMAIN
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
        self.settings = directory / APPLICATION_FILE
        self.settings.write_text(json.dumps(APP))
        resources.enter_context(patch("custom_components.dream_maker_cloud.async_get_clientsession", return_value=self.vendor))
        for method in ("async_bind", "start"):
            resources.enter_context(patch(f"homeassistant.components.http.server.HomeAssistantHTTP.{method}", autospec=True))
        resources.enter_context(patch("homeassistant.components.http.async_get_source_ip", return_value="127.0.0.1"))
        self.hass = HomeAssistant(str(directory))
        loader.async_setup(self.hass)
        self.hass.config.skip_pip = True
        result = await bootstrap.async_from_config_dict({
            "homeassistant": {"name": "Test", "time_zone": "UTC", "latitude": 0, "longitude": 0,
                              "elevation": 0, "unit_system": "metric", "country": "CN"},
        }, self.hass)
        self.assertIs(result, self.hass)
        await self.hass.async_start()
        self.addAsyncCleanup(self.hass.async_stop)
        self.flow = self.hass.config_entries.flow
        self.entities = er.async_get(self.hass)
        self.devices = dr.async_get(self.hass)

    async def test_account_form_and_unavailable_device(self):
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

    async def test_reauthentication_preserves_devices_and_entities(self):
        form = await self.flow.async_init(DOMAIN, context={"source": "user"})
        created = await self.flow.async_configure(form["flow_id"], CREDENTIALS)
        entry = created["result"]
        await self.hass.async_block_till_done()
        before = {
            r.entity_id: (r.id, r.device_id, r.unique_id)
            for r in er.async_entries_for_config_entry(self.entities, entry.entry_id)
        }
        self.assertEqual(len(before), 8)
        reauth = await self.flow.async_init(
            DOMAIN, context={"source": "reauth", "entry_id": entry.entry_id, "unique_id": PHONE},
            data=dict(entry.data),
        )
        wrong = await self.flow.async_configure(
            reauth["flow_id"], {"username": "different-account", "password": "test-password"},
        )
        self.assertEqual(wrong["errors"], {"base": "wrong_account"})
        done = await self.flow.async_configure(reauth["flow_id"], CREDENTIALS)
        self.assertEqual(done["reason"], "reauth_successful")
        await self.hass.async_block_till_done()
        after = {
            r.entity_id: (r.id, r.device_id, r.unique_id)
            for r in er.async_entries_for_config_entry(self.entities, entry.entry_id)
        }
        self.assertEqual(before, after)
        self.assertEqual(len(dr.async_entries_for_config_entry(self.devices, entry.entry_id)), 2)

    async def test_missing_private_configuration(self):
        self.settings.unlink()
        form = await self.flow.async_init(DOMAIN, context={"source": "user"})
        denied = await self.flow.async_configure(form["flow_id"], CREDENTIALS)
        self.assertEqual(denied["errors"], {"base": "application_config"})
        self.assertEqual(self.vendor.login_count, 0)
        self.assertEqual(self.hass.config_entries.async_entries(DOMAIN), [])
