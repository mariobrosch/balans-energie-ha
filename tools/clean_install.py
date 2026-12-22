"""Install only the local integration ZIP in an empty, network-isolated HA container."""
import asyncio
import aiohttp
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import tempfile
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from homeassistant import bootstrap, config_entries
from homeassistant.runner import RuntimeConfig
from homeassistant.helpers import entity_registry as er


async def test(root):
    domain = "balans_energie"
    with ZipFile(next(Path("/package").glob("*.zip"))) as archive:
        assert all(p == "custom_components/" or p.startswith("custom_components/balans_energie/") and ".." not in p
                   for p in archive.namelist())
        archive.extractall(root)
    (root/"configuration.yaml").write_text("frontend:\nhttp:\n")
    hass = await bootstrap.async_setup_hass(RuntimeConfig(str(root), skip_pip=True))
    assert hass and not hass.config.recovery_mode
    try:
        await hass.async_start()
        from custom_components.balans_energie.dashboard import DashboardQuarter
        from custom_components.balans_energie.live import DashboardClient
        from custom_components.balans_energie.coordinator import BalansEnergieCoordinator

        start = datetime.now(timezone.utc).replace(second=0,microsecond=0)
        start = start.replace(minute=start.minute//15*15)
        quote = DashboardQuarter(start, start+timedelta(minutes=15),Decimal("0.12"),True,False)
        entries = hass.config_entries
        assert not entries.async_entries(domain)
        with patch.object(DashboardClient,"async_get_prices",AsyncMock(return_value=(quote,))), \
             patch.object(DashboardClient,"async_get_summary",AsyncMock(return_value={})), \
             patch.object(DashboardClient,"async_results",AsyncMock(return_value=None)), \
             patch.object(BalansEnergieCoordinator,"_refresh_market",AsyncMock()), \
             patch.object(BalansEnergieCoordinator,"_refresh_spot",AsyncMock()):
            form = await entries.flow.async_init(domain,context={"source":"user"})
            assert form["step_id"]=="user"
            result = await entries.flow.async_configure(form["flow_id"],{
                "email":"demo@example.org","password":"fixture","installation":"fixture"})
            await hass.async_block_till_done()
            entry = result["result"]
            assert entry.state == config_entries.ConfigEntryState.LOADED, entry.state
            assert entry.options.get("mb_mode","off") == "off"
            registry = er.async_get(hass)
            ids = {e.entity_id for e in er.async_entries_for_config_entry(registry,entry.entry_id)}
            assert len(ids)==29, len(ids)
            assert hass.services.has_service(domain,"mijnbatterij_day")
            assert await entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert ids == {e.entity_id for e in er.async_entries_for_config_entry(registry,entry.entry_id)}
            assert await entries.async_unload(entry.entry_id)
            print("PASS clean install, UI setup, 29 entities, sharing off, reload and unload")
    finally:
        await hass.async_stop(force=True)


class OfflineResolver(aiohttp.ThreadedResolver):
    """No multicast network is present in the isolated container."""
    async def real_close(self):
        await self.close()


with tempfile.TemporaryDirectory() as directory:
    with patch("homeassistant.helpers.aiohttp_client._async_make_resolver",
               side_effect=lambda hass: OfflineResolver()):
        asyncio.run(test(Path(directory)))
