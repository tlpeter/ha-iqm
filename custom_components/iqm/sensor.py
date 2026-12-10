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

from .const import SIGNAL_EVENT_RESULT, SIGNAL_OPEN_ALARMS, SIGNAL_SUBSCRIPTION
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[SensorEntity] = [IqmLastEventSensor(entry)]
    if entry.runtime_data.version:
        entities.append(IqmVersionSensor(entry))
    if entry.runtime_data.subscription is not None:
        entities.append(IqmSubscriptionSensor(entry))
    if entry.runtime_data.tracker is not None:
        entities.append(IqmOpenAlarmsSensor(entry))
    if entry.runtime_data.item_types:
        entities.append(IqmItemTypesSensor(entry))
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
            "camera_url": info.get("camera_url"),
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


class IqmSubscriptionSensor(SensorEntity):
    """Status van de subscription in IQ Messenger, plus het laatst ontvangen callback-bericht."""

    _attr_has_entity_name = True
    _attr_translation_key = "subscription"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["active", "suspended", "error", "unknown"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:webhook"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_subscription"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_SUBSCRIPTION.format(self._entry.entry_id), self.async_write_ha_state
            )
        )

    @property
    def native_value(self) -> str | None:
        sub = self._entry.runtime_data.subscription
        if sub.error and not sub.status:
            return "error"
        value = (sub.status.get("status") or "unknown").lower()
        return value if value in self._attr_options else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sub = self._entry.runtime_data.subscription
        last = sub.last_callback
        return {
            "callback_url": sub.callback_url,
            "services": sub.status.get("subscribedServices") or sub.services,
            "last_delivery_result": sub.status.get("lastDeliveryResult"),
            "last_status_changed": sub.status.get("lastStatusChanged"),
            "error": sub.error,
            "callbacks_received": sub.callbacks_received,
            "last_callback_at": last.get("received_at"),
            "last_callback_hmac_valid": last.get("hmac_valid"),
            "last_callback_signature_headers": last.get("signature_headers"),
            "last_callback_header_names": last.get("header_names"),
            "last_callback_body": last.get("body"),
        }


class IqmOpenAlarmsSensor(SensorEntity):
    """Aantal verstuurde events waarop IQ Messenger nog niet gereageerd heeft."""

    _attr_has_entity_name = True
    _attr_translation_key = "open_alarms"
    _attr_icon = "mdi:bell-ring-outline"
    _attr_native_unit_of_measurement = "alarmen"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_open_alarms"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_OPEN_ALARMS.format(self._entry.entry_id), self.async_write_ha_state
            )
        )

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.tracker.items)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        tracker = self._entry.runtime_data.tracker
        alarms = tracker.as_list()
        return {
            "alarms": alarms,
            "escalated": sum(1 for a in alarms if a["escalated"]),
            "timeout_minutes": tracker.timeout.total_seconds() / 60 if tracker.timeout else None,
        }


class IqmItemTypesSensor(SensorEntity):
    """Configuration item-types waarvoor dit IQ Messenger systeem een licentie heeft."""

    _attr_has_entity_name = True
    _attr_translation_key = "item_types"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:format-list-bulleted-type"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_item_types"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.item_types)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"types": sorted(self._entry.runtime_data.item_types)}
