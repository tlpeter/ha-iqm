"""Sensor met het resultaat van het laatst verstuurde IQ Messenger event."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_EVENT_RESULT


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([IqmLastEventSensor(entry)])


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
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="IQ Messenger",
            model=f"REST API {entry.runtime_data.api_version}",
            configuration_url=entry.runtime_data.base_url,
            entry_type=DeviceEntryType.SERVICE,
        )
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
            "event_code": info.get("event_code"),
            "device_code": info.get("device_code"),
            "message": info.get("message"),
            "http_status": info.get("status"),
            "error": info.get("error"),
        }
        self.async_write_ha_state()
