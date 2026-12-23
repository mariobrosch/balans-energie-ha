"""HA runtime tests use the isolated environment from requirements-dev.txt."""
from decimal import Decimal
import importlib.util
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

HAS_HA = importlib.util.find_spec("homeassistant") is not None
if HAS_HA:
    import aiohttp
    from homeassistant.core import HomeAssistant
    from homeassistant.config_entries import ConfigEntry, ConfigEntries, ConfigEntryState
    from homeassistant.helpers.update_coordinator import UpdateFailed
    from custom_components.balans_energie import async_setup_entry
    from custom_components.balans_energie.config_flow import BalansEnergieConfigFlow
    from custom_components.balans_energie.prices import PriceError
    from custom_components.balans_energie.sensor import async_setup_entry as setup_sensors


@unittest.skipUnless(HAS_HA, "Use .venv/bin/python for HA runtime tests")
class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_retry(self):
        from custom_components.balans_energie.coordinator import BatteryCoordinator
        from custom_components.balans_energie.history import day_bounds
        start, end = day_bounds("2026-12-21")
        data = {"anchor": start, "rows": {str(start): {}}}
        obj = MagicMock()
        obj.market._market = ({}, {})
        obj.cache, obj._pause, obj.results.latest_prices = {}, {}, None
        obj._fetch = AsyncMock(side_effect=[ValueError(), {str(start): [0, -0.02]},
                                           {str(start+900): [0.1, 0.2]}])
        for delay in (0, 180, 900, 1800):
            await BatteryCoordinator._sync(obj, data, start + 3600 + delay)
        self.assertEqual(obj._fetch.await_count, 3)
        self.assertEqual(len(obj.cache["2026-12-21"]["TenneT"]), 2)

    async def test_balans_without_month_summary(self):
        from custom_components.balans_energie.coordinator import BatteryCoordinator
        from custom_components.balans_energie.history import day_bounds
        start, end = day_bounds("2026-12-21")
        data = {"anchor": start, "rows": {str(start): {}}}
        obj = MagicMock()
        obj.market._market = ({}, {})
        obj.cache = {day: {"TenneT_due": end+5000} for day in ("2026-12-21","2026-12-22")}
        obj._pause, obj.results.latest_prices = {}, None
        obj.results._retry_at = obj.market._retry_at = 0
        obj.hass.loop.time.return_value = 10
        obj._fetch = AsyncMock(side_effect=[PriceError("http_error"), {str(start): [0.2, None]}])
        for delay in (0, 900, 1800):
            await BatteryCoordinator._sync(obj, data, end + delay)
        self.assertEqual(obj._fetch.await_count, 2)
        self.assertIn(str(start), obj.cache["2026-12-21"]["Balans"])

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.temp.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.entry = ConfigEntry(
            version=1, minor_version=1, domain="balans_energie",
            title="Dashboard", data={"mode":"live"}, source="user",
            unique_id="test", options={},
            discovery_keys={}, subentries_data=[], state=ConfigEntryState.SETUP_IN_PROGRESS,
        )
        self.addAsyncCleanup(self.cleanup)

    async def cleanup(self):
        await self.hass.async_stop()
        self.temp.cleanup()

    def flow(self):
        flow = BalansEnergieConfigFlow()
        flow.hass = self.hass
        flow.handler = "balans_energie"
        flow.flow_id = "test"
        flow.context = {"source":"user"}
        return flow

    async def test_dashboard_flow_and_runtime(self):
        from datetime import datetime, timezone
        from custom_components.balans_energie.dashboard import DashboardQuarter
        from custom_components.balans_energie.live import DashboardClient
        from custom_components.balans_energie.binary_sensor import async_setup_entry as setup_binary
        from homeassistant.exceptions import ConfigEntryAuthFailed

        flow = self.flow()
        self.assertEqual((await flow.async_step_user())["step_id"], "user")
        credentials = {"email": "test@example.org", "password": "dummy"}
        start = datetime(2026, 12, 15, 13, 45, tzinfo=timezone.utc)
        end = start.replace(hour=14, minute=0)
        rows = (DashboardQuarter(start, end, Decimal("0.09111"), True, False),)
        connector = aiohttp.TCPConnector()
        self.addAsyncCleanup(connector.close)
        self.enterContext(patch("homeassistant.helpers.aiohttp_client._async_get_connector", return_value=connector))
        public = MagicMock()
        response = public.get.return_value.__aenter__.return_value
        response.status = 503
        response.headers = {"Retry-After": "600"}
        self.enterContext(patch("homeassistant.helpers.aiohttp_client.async_get_clientsession",
                                return_value=public))
        with patch.object(DashboardClient, "async_get_prices", new=AsyncMock(return_value=rows)) as fetch:
            result = await flow.async_step_user(credentials)
            self.assertEqual(result["data"]["mode"], "live")
            entry = ConfigEntry(
                version=1, minor_version=1, domain="balans_energie",
                title=result["title"], data=result["data"], source="user",
                unique_id=credentials["email"], options={}, discovery_keys={},
                subentries_data=[], state=ConfigEntryState.SETUP_IN_PROGRESS,
            )
            with patch.object(self.hass.config_entries, "async_forward_entry_setups", new=AsyncMock()), \
                    patch("custom_components.balans_energie.coordinator.dt_util.utcnow", return_value=start):
                with patch("homeassistant.helpers.entity_registry.async_get"):
                    await async_setup_entry(self.hass, entry)
            coordinator = entry.runtime_data
            sensors, binary = [], []
            await setup_sensors(self.hass, entry, sensors.extend)
            await setup_binary(self.hass, entry, binary.extend)
            self.assertEqual(len(sensors), 29)
            next_24h = next(sensor for sensor in sensors
                            if sensor.entity_description.key == "epex_next_24h")
            self.assertFalse(next_24h.available)
            import json
            sensors[-1].coordinator.data = {"provider_day": {"savings_vs_fixed_eur": Decimal("-0.55")}}
            self.assertEqual(sensors[-3].native_value, Decimal("-0.55"))
            json.dumps(sensors[-3].extra_state_attributes)
            self.assertEqual(public.get.call_count, 2)
            self.assertGreater(coordinator._next_market - self.hass.loop.time(), 590)
            self.assertEqual(sensors[13].native_value, Decimal("0.09111"))
            self.assertIsNone(sensors[14].native_value)
            self.assertEqual(sensors[15].native_value, "Balans")
            self.assertEqual(sensors[16].native_value, "stale")
            self.assertEqual(sensors[19].native_value, Decimal("0.09111"))
            self.assertEqual(sensors[19].extra_state_attributes["source"], "Balans")
            self.assertEqual(sensors[20].native_unit_of_measurement, "EUR/kWh")
            self.assertFalse(sensors[20].available)
            summary = sensors[5].coordinator
            self.assertEqual(summary.update_interval.total_seconds(), 300)
            self.assertIsNone(sensors[5].native_value)
            with patch.object(summary.client, "async_get_summary", new=AsyncMock(
                side_effect=[PriceError("http_error"), {"average_import_24h": Decimal("0.13")}]
            )):
                await summary.async_refresh()
                self.assertFalse(sensors[5].available)
                self.assertTrue(binary[0].is_on)
                await summary.async_refresh()
                self.assertEqual(sensors[5].native_value, Decimal("0.13"))
                self.assertTrue(sensors[5].available)
                self.assertIsNone(sensors[-1].state_class)
            self.assertEqual(len(binary), 1)
            self.assertEqual(sensors[0].native_value, Decimal("0.09111"))
            self.assertFalse(sensors[0].extra_state_attributes["fresh"])
            self.assertEqual(sensors[1].native_value, 1)
            self.assertTrue(binary[0].is_on)
            coordinator._spot[int(start.timestamp())] = Decimal("-0.05")
            fetch.side_effect = PriceError("http_error")
            with patch("custom_components.balans_energie.coordinator.dt_util.utcnow", return_value=start):
                await coordinator.async_refresh()
            self.assertTrue(next_24h.available)
            self.assertEqual(next_24h.native_value, Decimal("-0.05"))
            self.assertEqual(next_24h.extra_state_attributes["prices"],
                             [{"start": start.isoformat(), "value": "-0.05"}])
            self.assertTrue(sensors[17].available)
            self.assertEqual(sensors[17].native_value, Decimal("-0.05"))
            market_mode = next(sensor for sensor in sensors
                               if sensor.entity_description.key == "market_mode")
            self.assertFalse(market_mode.available)
            self.assertFalse(binary[0].is_on)
            self.assertFalse(sensors[0].available)
            self.assertEqual(sensors[4].native_value, start)
            self.assertTrue(sensors[2].available)
            self.assertEqual(sensors[2].native_value, Decimal("0.09111"))
            with patch("custom_components.balans_energie.sensor.dt_util.utcnow", return_value=end):
                self.assertEqual(sensors[3].native_value, 15)
            fetch.reset_mock()
            with self.assertRaises(UpdateFailed):
                await coordinator._async_update_data()
            fetch.assert_not_awaited()
            coordinator._retry_at = 0
            fetch.side_effect = None
            with patch("custom_components.balans_energie.coordinator.dt_util.utcnow", return_value=end):
                await coordinator.async_refresh()
            self.assertTrue(binary[0].is_on)
            self.assertFalse(sensors[0].available)
            fetch.side_effect = PriceError("invalid_auth")
            with self.assertRaises(ConfigEntryAuthFailed):
                await coordinator._async_update_data()

    async def test_public_cache(self):
        from datetime import datetime, timezone
        from custom_components.balans_energie.coordinator import BalansEnergieCoordinator

        coordinator = BalansEnergieCoordinator(self.hass, self.entry, MagicMock())
        public = MagicMock()
        response = public.get.return_value.__aenter__.return_value
        response.status = 200
        response.json = AsyncMock(return_value={
            "unit": "EUR / MWh", "unix_seconds": [900], "price": [45]})
        with patch("homeassistant.helpers.aiohttp_client.async_get_clientsession",
                   return_value=public):
            await coordinator._refresh_spot()
            await coordinator._refresh_spot()
            public.get.assert_called_once()
            coordinator._next_spot = 0
            response.json.side_effect = TimeoutError()
            await coordinator._refresh_spot()
        coordinator._select((), datetime.fromtimestamp(900, timezone.utc))
        self.assertEqual(coordinator.values["effective_export"], Decimal("0.045"))
        self.assertEqual(coordinator.values["effective_import_source"], "EPEX")

    async def test_installation_reconfigure(self):
        from unittest.mock import MagicMock
        entry = MagicMock(data={"mode": "live", "email": "a@example.org",
                                "password": "dummy", "installation": "old"})
        flow = self.flow()
        with patch.object(flow, "_get_reconfigure_entry", return_value=entry), \
                patch.object(flow, "async_update_reload_and_abort") as update:
            form = await flow.async_step_reconfigure()
            self.assertEqual(form["step_id"], "reconfigure")
            bad = await flow.async_step_reconfigure({"installation": "bad/path"})
            self.assertEqual(bad["errors"]["installation"], "invalid_installation")
            update.assert_not_called()
            await flow.async_step_reconfigure({"installation": " New_1 "})
            self.assertEqual(update.call_args.kwargs["data"], {**entry.data, "installation":"New_1"})
            await flow.async_step_reconfigure({})
            self.assertNotIn("installation", update.call_args.kwargs["data"])
            self.assertEqual(update.call_args.kwargs["data"]["password"], "dummy")

    async def test_boundary_switch_without_poll(self):
        from datetime import datetime, timezone, timedelta
        from unittest.mock import MagicMock
        from custom_components.balans_energie.coordinator import BalansEnergieCoordinator
        from custom_components.balans_energie.dashboard import DashboardQuarter
        start = datetime(2026, 12, 15, 14, 45, tzinfo=timezone.utc)
        coordinator = BalansEnergieCoordinator(self.hass, self.entry, MagicMock())
        coordinator.data = tuple(DashboardQuarter(start+timedelta(minutes=m), start+timedelta(minutes=m+15),
                                       Decimal(m),True,False) for m in (-15,0,15))
        before = start-timedelta(seconds=10)
        coordinator._select(coordinator.data, before)
        coordinator.values["last_update"] = before
        self.assertEqual(coordinator.values["onbalans_import"], -15)
        with patch.object(coordinator, "_schedule_boundary"), patch.object(coordinator,"async_update_listeners") as notify:
            coordinator._boundary(start)
            notify.assert_called_once()
        self.assertEqual(coordinator.values["onbalans_import"], 0)
        self.assertEqual(coordinator.values["last_update"], before)
        coordinator.client.async_get_prices.assert_not_called()

    def test_retired_entities(self):
        from types import SimpleNamespace
        from unittest.mock import call
        from custom_components.balans_energie import _remove_retired_entities
        keys = ["battery_soc", "battery_power", "house_power",
                "last_live_sample", "websocket_connection"]
        def entity(platform, key):
            return SimpleNamespace(platform=platform, entity_id=key,
                                   unique_id=f"{self.entry.entry_id}_{key}")
        with patch("homeassistant.helpers.entity_registry.async_get") as get:
            registry = get.return_value
            lookup = registry.entities.get_entries_for_config_entry_id
            lookup.return_value = [
                *(entity("balans_energie", key) for key in keys),
                entity("balans_energie", "connection"), entity("modbus", "battery_soc"),
            ]
            _remove_retired_entities(self.hass, self.entry)
            lookup.assert_called_once_with(self.entry.entry_id)
            self.assertEqual(registry.async_remove.call_args_list, [call(key) for key in keys])

    async def test_late_installation_is_saved_even_if_summary_fails(self):
        from custom_components.balans_energie.coordinator import SummaryCoordinator
        from custom_components.balans_energie.live import DashboardClient

        session = MagicMock()
        dashboard = MagicMock(status=200, content_type="text/html")
        dashboard.text = AsyncMock(return_value='<a href="/customer/fixture/">Dashboard</a>')
        session.get.return_value.__aenter__.side_effect = [dashboard, OSError()]
        client = DashboardClient(session, "dummy", "dummy")
        client._authenticated = True
        coordinator = SummaryCoordinator(self.hass, self.entry, client)
        with patch.object(self.hass.config_entries, "async_update_entry") as update, \
                patch.object(self.hass.config_entries, "async_schedule_reload") as reload:
            with self.assertRaises(UpdateFailed):
                await coordinator._async_update_data()
            update.assert_called_once_with(self.entry, data={"mode":"live", "installation":"fixture"})
            reload.assert_not_called()
            object.__setattr__(self.entry, "state", ConfigEntryState.LOADED)
            coordinator._persist_installation()
            reload.assert_called_once_with(self.entry.entry_id)
            update.reset_mock()
            object.__setattr__(self.entry, "data", {"mode":"live", "installation":"explicit"})
            coordinator._persist_installation()
            update.assert_not_called()
