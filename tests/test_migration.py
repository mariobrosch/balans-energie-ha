"""Protect local options when upgrading from a publishing-enabled release."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

from custom_components.balans_energie import async_migrate_entry


class MigrationTests(IsolatedAsyncioTestCase):
    async def test_removes_publication_settings_only(self):
        local = {"contract_start": "2026-12-17", "be_all_in": True, "be_net_metering": False}
        entry = SimpleNamespace(
            version=1,
            minor_version=1,
            options={
                **local,
                "api_key": "test-key",
                "mb_mode": "sync",
                "mb_since": "2026-12-17",
                "mb_installation": "test-installation",
                "automatic": True,
                "corrections": True,
            },
        )
        entries = Mock()
        hass = SimpleNamespace(config_entries=entries)

        self.assertTrue(await async_migrate_entry(hass, entry))

        entries.async_update_entry.assert_called_once_with(entry, options=local, minor_version=2)
