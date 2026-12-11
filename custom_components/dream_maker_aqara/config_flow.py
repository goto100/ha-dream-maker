"""Configure a V2 account or reconnect an existing HA entry to Dream Maker."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import device_registry as dr, selector

from . import account_client
from .api import AccountDenied, ApplicationDenied, CloudError, SessionDenied, TransportError, hardware_key, password_digest
from .const import DOMAIN

ACCOUNT_FORM = vol.Schema({
    vol.Required(CONF_USERNAME): selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.TEL, autocomplete="username"),
    ),
    vol.Required(CONF_PASSWORD): selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD, autocomplete="current-password"),
    ),
})


class DreamMakerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    async def async_step_user(self, user_input=None):
        if any("source_entry_id" in e.data for e in self._async_current_entries()):
            return self.async_abort(reason="upgrade_existing")
        return await self._account_form("user", user_input)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._account_form("reauth_confirm", user_input)

    async def _account_form(self, step_id, user_input):
        if DOMAIN not in self.hass.data:
            return self.async_abort(reason="missing_application")
        previous = self._get_reauth_entry() if self.source == config_entries.SOURCE_REAUTH else None
        errors = {}
        detail = ""
        if user_input is not None:
            phone = user_input[CONF_USERNAME].strip()
            if previous and previous.data.get(CONF_USERNAME, phone) != phone:
                errors["base"] = "wrong_account"
            elif not phone or not user_input[CONF_PASSWORD]:
                errors["base"] = "invalid_auth"
            else:
                data = {CONF_USERNAME: phone, "password_digest": password_digest(user_input[CONF_PASSWORD])}
                try:
                    monitors = await account_client(self.hass, data).monitors()
                except AccountDenied:
                    errors["base"] = "invalid_auth"
                except (ApplicationDenied, SessionDenied):
                    errors["base"] = "application_denied"
                except TransportError:
                    errors["base"] = "cannot_connect"
                except CloudError as err:
                    errors["base"] = "cloud_error"
                    detail = f"\n\n{err}"
                else:
                    if not monitors:
                        errors["base"] = "no_monitors"
                    else:
                        existing = await self.async_set_unique_id(phone)
                        if existing is not None and existing != previous:
                            return self.async_abort(reason="already_configured")
                        self._account = data
                        if previous:
                            return await self._match_existing(previous, monitors)
                        return self._finish()
        suggested = {}
        if previous and CONF_USERNAME in previous.data:
            suggested[CONF_USERNAME] = previous.data[CONF_USERNAME]
        return self.async_show_form(
            step_id=step_id, data_schema=self.add_suggested_values_to_schema(ACCOUNT_FORM, suggested),
            description_placeholders={"detail": detail}, errors=errors,
        )

    async def _match_existing(self, entry, monitors):
        registry = dr.async_get(self.hass)
        old = {identifier: device.name_by_user or device.name or identifier
               for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
               for domain, identifier in device.identifiers if domain == DOMAIN}
        aliases = dict(entry.data.get("registry_ids", {}))
        for identifier in old:
            if identifier not in aliases.values():
                aliases[hardware_key(identifier)] = identifier
        self._account["registry_ids"] = aliases
        current = {hardware_key(m.device_id) for m in monitors}
        matched = {aliases[key] for key in current if key in aliases}
        self._old_choices = {k: f"{name} ({k})" for k, name in old.items() if k not in matched}
        self._unmatched = {f"{m.name} ({m.device_id})": hardware_key(m.device_id) for m in monitors
                           if hardware_key(m.device_id) not in aliases}
        if self._unmatched and self._old_choices:
            return await self.async_step_match()
        return self._finish()

    async def async_step_match(self, user_input=None):
        errors = {}
        if user_input is not None:
            choices = list(user_input.values())
            if len(set(choices)) != len(choices):
                errors["base"] = "duplicate_device"
            else:
                aliases = self._account["registry_ids"]
                for label, identifier in user_input.items():
                    for key in [key for key, value in aliases.items() if value == identifier]:
                        del aliases[key]
                    aliases[self._unmatched[label]] = identifier
                return self._finish()
        return self.async_show_form(
            step_id="match", errors=errors,
            data_schema=vol.Schema({vol.Optional(label): vol.In(self._old_choices) for label in self._unmatched}),
        )

    def _finish(self):
        phone = self._account[CONF_USERNAME]
        title = f"Dream Maker · {phone[-4:]}"
        if self.source == config_entries.SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), unique_id=phone, title=title,
                data=self._account, reason="reauth_successful",
            )
        return self.async_create_entry(title=title, data=self._account)
