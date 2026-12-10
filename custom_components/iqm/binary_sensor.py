"""Verbindingsstatus van het ophalen uit IQ Messenger."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import IqmPoller, IqmServicesCoordinator
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    data = entry.runtime_data
    entities: list[BinarySensorEntity] = []
    if data.poller is not None:
        entities.append(IqmConnected(entry, data.poller))
    if data.services is not None:
        entities.extend(
            IqmIntegrationService(entry, data.services, service_id)
            for service_id in (data.services.data or {})
        )
    async_add_entities(entities)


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


class IqmIntegrationService(CoordinatorEntity[IqmServicesCoordinator], BinarySensorEntity):
    """Een integratieservice in IQ Messenger: aan = ingeschakeld (enabled)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:transit-connection-variant"

    def __init__(self, entry: ConfigEntry, coordinator: IqmServicesCoordinator, service_id: str) -> None:
        super().__init__(coordinator)
        self._service_id = service_id
        service = coordinator.data[service_id]
        self._attr_name = f"Service {service.get('name') or service.get('serviceId') or service_id}"
        self._attr_unique_id = f"{entry.entry_id}_service_{service_id}"
        self._attr_device_info = device_info(entry)

    @property
    def _service(self):
        return (self.coordinator.data or {}).get(self._service_id)

    @property
    def available(self) -> bool:
        return super().available and self._service is not None

    @property
    def is_on(self) -> bool | None:
        service = self._service
        return bool(service.get("enabled")) if service else None

    @property
    def extra_state_attributes(self):
        s = self._service or {}
        return {
            "service_id": s.get("serviceId"),
            "type": s.get("type"),
            "host": s.get("host"),
            "port": s.get("port"),
            "heartbeat": s.get("heartbeat"),
        }
