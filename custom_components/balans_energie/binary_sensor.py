"""Dashboard connectivity."""
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass, BinarySensorEntity, BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory

from .entity import BalansEntity

SENSORS = (
    BinarySensorEntityDescription(
        key="connection", translation_key="connection",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(BalansBinarySensor(entry.runtime_data, entry.entry_id, desc) for desc in SENSORS)


class BalansBinarySensor(BalansEntity, BinarySensorEntity):
    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success
