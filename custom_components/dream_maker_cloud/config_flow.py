"""Sign in to the manufacturer's cloud with the owner's account."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import selector

from . import async_account_client
from .api import AccountDenied, ApplicationConfigError, ApplicationDenied, CloudError, SessionDenied, TransportError, password_digest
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
    async def async_step_user(self, user_input=None):
        return await self._account_form("user", user_input)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._account_form("reauth_confirm", user_input)

    async def _account_form(self, step_id, user_input):
        previous = self._get_reauth_entry() if self.source == config_entries.SOURCE_REAUTH else None
        errors = {}
        detail = ""
        if user_input is not None:
            phone = user_input[CONF_USERNAME].strip()
            if not phone or not user_input[CONF_PASSWORD]:
                errors["base"] = "invalid_auth"
            elif previous and previous.data[CONF_USERNAME] != phone:
                errors["base"] = "wrong_account"
            else:
                await self.async_set_unique_id(phone)
                if previous is None:
                    self._abort_if_unique_id_configured()
                data = {CONF_USERNAME: phone, "password_digest": password_digest(user_input[CONF_PASSWORD])}
                try:
                    client = await async_account_client(self.hass, data)
                    monitors = await client.monitors()
                except AccountDenied:
                    errors["base"] = "invalid_auth"
                except ApplicationConfigError:
                    errors["base"] = "application_config"
                except (ApplicationDenied, SessionDenied):
                    errors["base"] = "application_denied"
                except TransportError:
                    errors["base"] = "cannot_connect"
                except CloudError as err:
                    errors["base"] = "cloud_error"
                    detail = f"\n\n{err}"
                else:
                    if monitors:
                        if previous is not None:
                            return self.async_update_reload_and_abort(previous, data=data)
                        return self.async_create_entry(title=f"Dream Maker · {phone[-4:]}", data=data)
                    errors["base"] = "no_monitors"
        suggested = {CONF_USERNAME: previous.data[CONF_USERNAME]} if previous else {}
        return self.async_show_form(
            step_id=step_id, data_schema=self.add_suggested_values_to_schema(ACCOUNT_FORM, suggested),
            description_placeholders={"detail": detail}, errors=errors,
        )
