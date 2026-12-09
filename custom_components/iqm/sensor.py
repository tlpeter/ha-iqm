"""Sensor met het resultaat van het laatst verstuurde IQ Messenger event."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import SIGNAL_EVENT_RESULT
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[SensorEntity] = [IqmLastEventSensor(entry)]
    if entry.runtime_data.version:
        entities.append(IqmVersionSensor(entry))
    async_add_entities(entities)


class IqmLastEventSensor(SensorEntity):
    """Status van het laatste event: ok of error."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_event"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "error"]
    _attr_icon = "mdi:message-alert-outline"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_last_event"
        self._attr_device_info = device_info(entry)
        self._attr_native_value = None
        self._attr_extra_state_attributes: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_EVENT_RESULT.format(self._entry.entry_id), self._handle
            )
        )

    @callback
    def _handle(self, info: dict[str, Any]) -> None:
        self._attr_native_value = "ok" if info["ok"] else "error"
        self._attr_extra_state_attributes = {
            "sent_at": dt_util.now().isoformat(),
            "event_id": info.get("event_id"),
            "event_code": info.get("event_code"),
            "device_code": info.get("device_code"),
            "message": info.get("message"),
            "http_status": info.get("status"),
            "error": info.get("error"),
        }
        self.async_write_ha_state()


class IqmVersionSensor(SensorEntity):
    """Versie van IQ Messenger (GET /v3/version)."""

    _attr_has_entity_name = True
    _attr_translation_key = "version"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:information-outline"

    def __init__(self, entry: ConfigEntry) -> None:
        version = entry.runtime_data.version
        self._attr_unique_id = f"{entry.entry_id}_version"
        self._attr_device_info = device_info(entry)
        self._attr_native_value = version.get("application")
        self._attr_extra_state_attributes = {"api": version.get("api")}
