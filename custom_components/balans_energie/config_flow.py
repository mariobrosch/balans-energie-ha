"""Configure the dashboard through the UI."""
import re
from datetime import date
from homeassistant.helpers.selector import DateSelector

from aiohttp import ClientError
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from .history import NL
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .meters import METERS, INVERT
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig
from .live import DashboardClient
from .const import DOMAIN
from .prices import TARIFFS, PriceError


_INSTALLATION_ID = re.compile(r"[a-zA-Z0-9_-]+")


class BalansEnergieConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return SharingOptions()

    async def async_step_user(self, user_input=None):
        return await self._credentials("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        if entry.data.get("mode") != "live":
            return self.async_abort(reason="dashboard_only")
        errors = {}
        if user_input is not None:
            installation = user_input.get("installation", "").strip()
            if installation and not _INSTALLATION_ID.fullmatch(installation):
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
            if installation and not _INSTALLATION_ID.fullmatch(installation):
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


class SharingOptions(config_entries.OptionsFlowWithReload):
    """No requests or key validation against an external service during setup."""

    async def async_step_init(self, user_input=None):
        old = self.config_entry.options
        errors = {}
        if user_input is not None:
            data = dict(user_input)
            key = data.pop("api_key", "").strip() or old.get("api_key", "")
            consent = data.pop("confirm", False)
            if data.pop("remove_key", False):
                key = ""
            if key:
                if not re.fullmatch(r"[!-~]{1,2048}", key):
                    errors["api_key"] = "key_required"
                else:
                    data["api_key"] = key
            if data.get("contract_start"):
                try:
                    if date.fromisoformat(data["contract_start"]) > dt_util.utcnow().astimezone(NL).date():
                        errors["contract_start"] = "invalid_date"
                except ValueError:
                    errors["contract_start"] = "invalid_date"
            if data["mb_mode"] == "sync":
                if not consent:
                    errors["confirm"] = "consent"
                if not re.fullmatch(r"[!-~]{1,2048}", key):
                    errors["api_key"] = "key_required"
                if self.hass.config_entries.async_entries("be_mijnbatterij"):
                    errors["base"] = "other_writer"
                data["api_key"] = key
                data["mb_installation"] = self.config_entry.data.get("installation")
                if not data["mb_installation"]:
                    errors["base"] = "no_installation"
                today = dt_util.utcnow().astimezone(NL).date().isoformat()
                data["mb_since"] = (old.get("mb_since", today) if old.get("api_key") == key
                                    and old.get("automatic") and old.get("mb_installation") ==
                                    data["mb_installation"] else today)
            if not errors:
                return self.async_create_entry(title="", data=data)
        return self.async_show_form(step_id="init", errors=errors,
            description_placeholders={"key_status": "✓" if old.get("api_key") else "—"},
            data_schema=vol.Schema({
            vol.Optional("contract_start", description={"suggested_value":old["contract_start"]}
                         if old.get("contract_start") else {}): DateSelector(),
            vol.Optional("remove_key", default=False): bool,
            vol.Required("be_all_in", default=old.get("be_all_in", False)): bool,
            vol.Required("be_net_metering", default=old.get("be_net_metering", True)): bool,
            vol.Required("mb_mode", default=old.get("mb_mode", "off")):
                vol.In(["off", "offline", "sync"]),
            vol.Optional("api_key"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Required("automatic", default=old.get("automatic", False)): bool,
            vol.Required("corrections", default=old.get("corrections", False)): bool,
            vol.Required("confirm", default=False): bool,
        }))
