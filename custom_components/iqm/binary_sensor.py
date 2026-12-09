"""Verbindingsstatus van het ophalen uit IQ Messenger."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import IqmPoller
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    poller = entry.runtime_data.poller
    if poller is not None:
        async_add_entities([IqmConnected(entry, poller)])


class IqmConnected(CoordinatorEntity[IqmPoller], BinarySensorEntity):
    """Aan zolang het ophalen uit IQ Messenger lukt."""

    _attr_has_entity_name = True
    _attr_translation_key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, poller: IqmPoller) -> None:
        super().__init__(poller)
        self._attr_unique_id = f"{entry.entry_id}_connected"
        self._attr_device_info = device_info(entry)

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data or {}
        return {
            "last_poll": data.get("last_poll"),
            "requests_received": data.get("requests"),
            "responses_received": data.get("responses"),
            "last_error": None if self.coordinator.last_update_success else str(self.coordinator.last_exception),
        }
