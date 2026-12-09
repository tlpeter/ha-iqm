"""Event-entities voor berichten die IQ Messenger naar Home Assistant stuurt."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SIGNAL_REQUEST, SIGNAL_RESPONSE
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    data = entry.runtime_data
    if data.poller is None and data.subscription is None:
        return
    entities: list[EventEntity] = []
    if data.receive_requests:
        entities.append(IqmEvent(entry, "request", SIGNAL_REQUEST, "mdi:message-arrow-left-outline"))
    if data.receive_responses:
        entities.append(IqmEvent(entry, "response", SIGNAL_RESPONSE, "mdi:message-reply-text-outline"))
    async_add_entities(entities)


class IqmEvent(EventEntity):
    """Laatste opdracht (request) of reactie (response) uit IQ Messenger."""

    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, kind: str, signal: str, icon: str) -> None:
        self._entry = entry
        self._signal = signal.format(entry.entry_id)
        self._attr_translation_key = kind
        self._attr_event_types = [kind]
        self._kind = kind
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_{kind}"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self._signal, self._handle))

    @callback
    def _handle(self, data: dict[str, Any]) -> None:
        attrs = {k: v for k, v in data.items() if k not in ("raw", "config_entry_id") and v is not None}
        self._trigger_event(self._kind, attrs)
        self.async_write_ha_state()
