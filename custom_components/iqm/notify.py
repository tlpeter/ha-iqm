"""Notify-entity: IQ Messenger als gewone meldingsdienst in Home Assistant.

Gebruikt de standaard eventcode en devicecode uit Configureren. Zo werkt IQM met
notify.send_message, blueprints en alerts zonder iqm.send_event.
"""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_NOTIFY_DEVICE_CODE, CONF_NOTIFY_EVENT_CODE
from .entity import device_info
from .sending import async_send_event


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([IqmNotifyEntity(entry)])


class IqmNotifyEntity(NotifyEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE
    _attr_icon = "mdi:message-alert-outline"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_notify"
        self._attr_device_info = device_info(entry)

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        options = self._entry.options
        event_code = (options.get(CONF_NOTIFY_EVENT_CODE) or "").strip()
        if not event_code:
            raise ServiceValidationError(
                "Stel eerst een standaard eventcode in via IQ Messenger → Configureren"
            )
        text = f"{title}: {message}" if title else message
        await async_send_event(
            self.hass,
            self._entry,
            event_code=event_code,
            device_code=(options.get(CONF_NOTIFY_DEVICE_CODE) or "").strip(),
            message=text,
        )
