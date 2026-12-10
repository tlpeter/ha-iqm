"""Een event naar IQ Messenger sturen; gedeeld door de actie iqm.send_event en de notify-entity."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .api import IqmAuthError, IqmError, IqmResult, build_event_payload
from .const import DOMAIN, EVENT_SENT, SIGNAL_EVENT_RESULT
from .snapshot import async_snapshot_url


def resolve_entry(hass: HomeAssistant, wanted: str | None) -> ConfigEntry:
    """Kies het IQ Messenger systeem voor een actie."""
    entries = [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
    ]
    if wanted:
        entries = [e for e in entries if e.entry_id == wanted]
        if not entries:
            raise ServiceValidationError(f"Geen actief IQ Messenger systeem met id {wanted}")
    elif len(entries) > 1:
        raise ServiceValidationError(
            "Er zijn meerdere IQ Messenger systemen; kies er één met config_entry_id"
        )
    if not entries:
        raise ServiceValidationError("Er is geen actief IQ Messenger systeem ingesteld")
    return entries[0]


async def async_send_event(
    hass: HomeAssistant,
    entry: ConfigEntry,
    *,
    event_code: str,
    device_code: str = "",
    source: str = "",
    category: str = "",
    type_: str = "",
    phase: str = "",
    priority: str = "",
    message: str = "",
    event_id: str = "",
    location_name: str = "",
    camera_entity: str | None = None,
    camera_url: str = "",
    web_url: str = "",
    extra: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], IqmResult]:
    """Bouw en verstuur het event. Gooit HomeAssistantError als het niet lukt."""
    data = entry.runtime_data
    if camera_entity and not camera_url:
        camera_url = await async_snapshot_url(hass, camera_entity)

    payload = build_event_payload(
        event_code=event_code,
        device_code=device_code,
        source=source,
        category=category,
        type_=type_,
        phase=phase,
        priority=priority,
        message=message,
        event_id=event_id,
        location_name=location_name,
        camera_url=camera_url,
        web_url=web_url,
        extra=extra,
    )

    try:
        result = await data.client.send_event(payload)
    except IqmAuthError as err:
        _report(hass, entry, payload, None, str(err))
        raise HomeAssistantError(f"IQ Messenger weigert de inlog: {err}") from err
    except IqmError as err:
        _report(hass, entry, payload, None, str(err))
        raise HomeAssistantError(f"IQ Messenger niet bereikbaar: {err}") from err

    _report(hass, entry, payload, result.as_dict(), None)
    if not result.ok:
        raise HomeAssistantError(f"IQ Messenger gaf status {result.status}: {result.body[:300]}")
    if data.tracker is not None:
        data.tracker.add(payload)
    return payload, result


def _report(
    hass: HomeAssistant,
    entry: ConfigEntry,
    payload: dict[str, Any],
    result: dict[str, Any] | None,
    error: str | None,
) -> None:
    """Meld het resultaat aan de sensor en als HA-event (voor automations)."""
    info = {
        "config_entry_id": entry.entry_id,
        "event_id": payload.get("id"),
        "event_code": payload.get("eventCode"),
        "device_code": payload.get("configurationItemCode"),
        "message": payload.get("message"),
        "camera_url": payload.get("cameraUrl"),
        "ok": bool(result and result["ok"]),
        "status": result["status"] if result else None,
        "error": error,
    }
    hass.bus.async_fire(EVENT_SENT, info)
    async_dispatcher_send(hass, SIGNAL_EVENT_RESULT.format(entry.entry_id), info)
