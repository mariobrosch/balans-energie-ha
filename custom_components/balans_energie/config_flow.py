"""Configure the dashboard through the UI."""
import re

from aiohttp import ClientError
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .epex import TARIFFS
from .meters import METERS, INVERT
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig
from .live import DashboardClient
from .const import DOMAIN
from .prices import PriceError


class BalansEnergieConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self._credentials("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        if entry.data.get("mode") != "live":
            return self.async_abort(reason="dashboard_only")
        errors = {}
        if user_input is not None:
            installation = user_input.get("installation", "").strip()
            if installation and not re.fullmatch(r"[a-zA-Z0-9_-]+", installation):
                errors["installation"] = "invalid_installation"
            else:
                data = dict(entry.data)
                for key in (*METERS, *INVERT):
                    if user_input.get(key):
                        data[key] = user_input[key]
                    else:
                        data.pop(key, None)
                data.update({k: user_input[k] for k in TARIFFS if k in user_input})
                if installation:
                    data["installation"] = installation
                else:
                    data.pop("installation", None)
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({
                **{
                    vol.Optional(k, default=entry.data.get(k, 0.0)): vol.All(
                        vol.Coerce(float), vol.Range(min=0, max=100) if k.endswith("_vat")
                        else vol.Range(min=-100, max=100)
                    ) for k in TARIFFS
                },
                **{
                    vol.Optional(k, description={"suggested_value": entry.data[k]}
                                 if k in entry.data else {}):
                    EntitySelector(EntitySelectorConfig(domain="sensor")) for k in METERS
                },
                **{vol.Optional(k, default=entry.data.get(k, False)): bool for k in INVERT},
                vol.Optional("installation", description={
                    "suggested_value": entry.data.get("installation", "")
                }): str,
            }),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._credentials("reauth_confirm", user_input)

    async def _credentials(self, step, user_input):
        entry = self._get_reauth_entry() if step == "reauth_confirm" else None
        errors = {}
        if user_input is not None:
            email = entry.data["email"] if entry else user_input["email"].strip()
            password = user_input["password"]
            installation = user_input.get("installation", "").strip()
            if installation and not re.fullmatch(r"[a-zA-Z0-9_-]+", installation):
                return self._login_form(step, {"installation": "invalid_installation"})
            if not entry:
                await self.async_set_unique_id(email.casefold())
                self._abort_if_unique_id_configured()
            session = async_create_clientsession(self.hass, auto_cleanup=False)
            try:
                client = DashboardClient(session, email, password)
                await client.async_get_prices()
            except PriceError as exc:
                errors["base"] = exc.reason if exc.reason in (
                    "invalid_auth", "invalid_prices", "rate_limited"
                ) else "live_unavailable"
            except (ClientError, OSError, TimeoutError, ValueError):
                errors["base"] = "live_unavailable"
            else:
                if entry:
                    return self.async_update_reload_and_abort(entry, data_updates={"password": password})
                data = {"mode": "live", "email": email, "password": password}
                if installation or client.installation:
                    data["installation"] = installation or client.installation
                return self.async_create_entry(
                    title="Balans Energie (dashboard)", data=data,
                )
            finally:
                session.detach()
        return self._login_form(step, errors)

    def _login_form(self, step, errors):
        fields = {}
        if step == "user":
            fields[vol.Required("email")] = TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL))
        fields[vol.Required("password")] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        if step == "user":
            fields[vol.Optional("installation")] = str
        return self.async_show_form(step_id=step, data_schema=vol.Schema(fields), errors=errors)
