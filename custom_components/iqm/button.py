"""Knop om de subscription-callback te testen (POST /v3/subscription/test)."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import IqmError
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    if entry.runtime_data.subscription is not None:
        async_add_entities([IqmSubscriptionTestButton(entry)])


class IqmSubscriptionTestButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "test_subscription"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:webhook"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_test_subscription"
        self._attr_device_info = device_info(entry)

    async def async_press(self) -> None:
        sub = self._entry.runtime_data.subscription
        try:
            result = await sub.async_test()
        except IqmError as err:
            raise HomeAssistantError(f"Test mislukt: {err}") from err
        code = result.get("statusCode")
        persistent_notification.async_create(
            self.hass,
            f"IQ Messenger stuurde een testbericht naar Home Assistant.\n\n"
            f"Status van de callback: **{code}**\n\n{result.get('message') or ''}\n\n"
            f"Callbacks ontvangen sinds start: {sub.callbacks_received}. "
            f"Het ruwe bericht staat bij de sensor *Subscription* (attribuut `last_callback_body`) en in het logboek.",
            title="IQ Messenger subscription-test",
            notification_id=f"iqm_subscription_test_{self._entry.entry_id}",
        )
