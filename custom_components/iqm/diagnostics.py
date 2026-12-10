"""Diagnostiek downloaden (Instellingen → Apparaten & diensten → IQ Messenger → ⋮ → Diagnostiek downloaden).

Wachtwoorden, geheimen, tokens en de webhook-/callback-URL worden weggelaten.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import CONF_CALLBACK_URL, CONF_HMAC_SECRET, CONF_WEBHOOK_ID

TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_HMAC_SECRET,
    CONF_WEBHOOK_ID,
    CONF_CALLBACK_URL,
    "hmacSecret",
    "callbackUrl",
    "access_token",
    "refresh_token",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data
    client = data.client
    diag: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "iqm_version": data.version,
        "client": {
            "base_url": client.base_url,
            "event_path": client.event_path,
            "has_token": client._token is not None,  # noqa: SLF001
            "has_refresh_token": client._refresh_token is not None,  # noqa: SLF001
            "events_sent_tracked": len(client.sent),
        },
        "receive": {
            "requests": data.receive_requests,
            "responses": data.receive_responses,
        },
    }
    if data.poller is not None:
        p = data.poller
        diag["poller"] = {
            "interval_s": p.update_interval.total_seconds() if p.update_interval else None,
            "last_update_success": p.last_update_success,
            "last_error": str(p.last_exception) if p.last_exception else None,
            "data": p.data,
        }
    if data.subscription is not None:
        s = data.subscription
        diag["subscription"] = {
            "services": s.services,
            "status": async_redact_data(s.status, TO_REDACT),
            "error": s.error,
            "callbacks_received": s.callbacks_received,
            "last_callback": s.last_callback,
        }
    if data.tracker is not None:
        diag["open_alarms"] = data.tracker.as_list()
    if data.services is not None:
        diag["integration_services"] = list((data.services.data or {}).values())
    return diag
