"""Shared identity for dashboard devices."""
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class BalansEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry_id, description):
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry_id}_{description.key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry_id)},
            "name": "Balans Energie (dashboard)",
            "manufacturer": "Balans Energie",
            "model": "Dashboard",
        }
