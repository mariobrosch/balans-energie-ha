"""Balans Energie dashboard integration."""
from pathlib import Path
from typing import TYPE_CHECKING

# The standalone meter collector also imports this package without HA installed.
try:
    from homeassistant.helpers import config_validation as cv
except ModuleNotFoundError as exc:
    if exc.name != "homeassistant":
        raise
    cv = None

CONFIG_SCHEMA = cv.config_entry_only_config_schema("balans_energie") if cv else None

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup(hass: "HomeAssistant", config: dict) -> bool:
    """Register one frontend module per HA instance, independent of entry count."""
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.loader import async_get_integration
    from .const import DOMAIN

    version = (await async_get_integration(hass, DOMAIN)).version
    url = "/balans_energie/balans-energie-card.js"
    path = Path(__file__).parent / "frontend" / "balans-energie-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(path), False)])
    add_extra_js_url(hass, f"{url}?v={version}")
    import probatio
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.service import async_register_admin_service

    from .finance import preview
    from .offline import register_replay

    register_replay(hass)

    async def preview_day(call):
        try:
            return preview(call.data["scenario"])
        except (ValueError, KeyError, TypeError, ArithmeticError, OverflowError):
            raise HomeAssistantError("Invalid local scenario") from None

    async_register_admin_service(hass, DOMAIN, "preview_day", preview_day,
                                 schema=probatio.Schema({probatio.Required("scenario"): dict}),
                                 supports_response=SupportsResponse.ONLY)

    async def compare_prices(call):
        live = [e for e in hass.config_entries.async_entries(DOMAIN)
                if e.state == ConfigEntryState.LOADED and e.data.get("mode") == "live"]
        if len(live) != 1:
            raise HomeAssistantError("Exactly one active dashboard is required")
        return await live[0].runtime_data.async_compare_prices(call.data.get("installation"))

    async_register_admin_service(hass, DOMAIN, "compare_prices", compare_prices,
                                 schema=probatio.Schema({probatio.Optional("installation"): str}),
                                 supports_response=SupportsResponse.ONLY)
    return True


async def async_migrate_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    """Remove retired publishing settings, including the saved API key."""
    if entry.version != 1:
        return False
    if entry.minor_version == 1:
        retired = {"api_key", "mb_mode", "automatic", "corrections", "mb_since", "mb_installation"}
        options = {key: value for key, value in entry.options.items() if key not in retired}
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    from homeassistant.const import Platform
    from homeassistant.helpers.aiohttp_client import async_create_clientsession
    from homeassistant.exceptions import ConfigEntryError
    from .coordinator import BalansEnergieCoordinator
    from .live import DashboardClient

    if entry.data.get("mode") != "live":
        raise ConfigEntryError("Remove this obsolete entry and add a dashboard account")
    client = DashboardClient(
        async_create_clientsession(hass), entry.data["email"], entry.data["password"],
        installation=entry.data.get("installation"),
    )
    coordinator = BalansEnergieCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    if not entry.data.get("installation") and client.installation:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "installation": client.installation}
        )
    _remove_retired_entities(hass, entry)
    entry.runtime_data = coordinator
    coordinator.start_clock()
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR, Platform.BINARY_SENSOR])
    return True


def _remove_retired_entities(hass, entry):
    """Remove retired dashboard entities."""
    from homeassistant.helpers import entity_registry as er
    from .const import DOMAIN

    registry = er.async_get(hass)
    retired = {
        f"{entry.entry_id}_{key}" for key in (
            "battery_soc", "battery_power", "house_power",
            "websocket_connection", "last_live_sample",
            "epex_price", "epex_tomorrow", "epex_next_24h", "raw_export",
        )
    }
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.platform == DOMAIN and entity.unique_id in retired:
            registry.async_remove(entity.entity_id)


async def async_unload_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    from homeassistant.const import Platform

    return await hass.config_entries.async_unload_platforms(entry, [Platform.SENSOR, Platform.BINARY_SENSOR])
