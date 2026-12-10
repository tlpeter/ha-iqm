"""Haalt opdrachten en reacties op uit IQ Messenger (IQM → HA).

API v3 zet deze in een wachtrij:
- GET /v3/event            → opdrachten die een IQM-flow naar een REST-configuration item stuurt
- GET /v3/event/responses  → reacties op events die HA eerder verstuurde

Elke opdracht/reactie wordt als HA-event afgevuurd (iqm_event_request / iqm_event_response)
en doorgegeven aan de event-entities.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import IqmAuthError, IqmClient, IqmError
from .const import DOMAIN, EVENT_REQUEST, EVENT_RESPONSE, SIGNAL_REQUEST, SIGNAL_RESPONSE

_LOGGER = logging.getLogger(__name__)

# Opdrachten die langer dan dit in de wachtrij stonden (bijv. terwijl HA uit stond) worden
# niet meer uitgevoerd, zodat een herstart geen oude acties in huis start.
MAX_REQUEST_AGE = timedelta(minutes=5)


def normalize_request(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": raw.get("id"),
        "timestamp": raw.get("timestamp"),
        "event_code": raw.get("eventCode"),
        "device_code": raw.get("configurationItemCode"),
        "message": raw.get("message"),
        "source": raw.get("source"),
        "category": raw.get("category"),
        "type": raw.get("type"),
        "phase": raw.get("phase"),
        "priority": raw.get("priority"),
        "dialback": raw.get("dialback"),
        "web_url": raw.get("webUrl"),
        "camera_url": raw.get("cameraUrl"),
        "raw": raw,
    }


def normalize_response(raw: dict[str, Any], sent: dict[str, dict[str, Any]]) -> dict[str, Any]:
    item = raw.get("configurationItem") or {}
    original = sent.get(str(raw.get("id")), {})
    return {
        "id": raw.get("id"),
        "timestamp": raw.get("timestamp"),
        "response_code": raw.get("responseCode"),
        "message": raw.get("message"),
        "device_code": item.get("code"),
        "device_name": item.get("name"),
        "sent_event_code": original.get("event_code"),
        "sent_message": original.get("message"),
        "raw": raw,
    }


def parse_iqm_time(value: Any) -> datetime | None:
    """Lees een IQM-timestamp: ISO 8601, of 'dd-MM-yyyy HH:mm:ss' (zoals in de IQM-logs).

    Zonder tijdzone nemen we de tijdzone van Home Assistant aan.
    """
    text = str(value or "").strip()
    if not text:
        return None
    parsed = dt_util.parse_datetime(text)
    if parsed is None:
        for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S.%f", "%d-%m-%Y %H:%M"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return parsed


def is_too_old(raw: dict[str, Any]) -> bool:
    sent_at = parse_iqm_time(raw.get("timestamp"))
    return bool(sent_at and dt_util.utcnow() - sent_at > MAX_REQUEST_AGE)


def dispatch_request(hass: HomeAssistant, entry_id: str, raw: dict[str, Any], extra: dict[str, Any] | None = None) -> bool:
    """Vuur een opdracht af als HA-event en naar de entity. False als hij te oud is."""
    if is_too_old(raw):
        _LOGGER.warning(
            "Oude opdracht uit IQ Messenger overgeslagen (%s, %s)", raw.get("eventCode"), raw.get("timestamp")
        )
        return False
    data = {"config_entry_id": entry_id, **normalize_request(raw), **(extra or {})}
    hass.bus.async_fire(EVENT_REQUEST, data)
    async_dispatcher_send(hass, SIGNAL_REQUEST.format(entry_id), data)
    return True


def dispatch_response(
    hass: HomeAssistant, entry_id: str, raw: dict[str, Any], sent: dict[str, dict[str, Any]], extra: dict[str, Any] | None = None
) -> None:
    data = {"config_entry_id": entry_id, **normalize_response(raw, sent), **(extra or {})}
    entry = hass.config_entries.async_get_entry(entry_id)
    tracker = getattr(getattr(entry, "runtime_data", None), "tracker", None) if entry else None
    if tracker is not None and data.get("id") is not None:
        item = tracker.resolve(data["id"])
        if item is not None:
            data["response_seconds"] = round((dt_util.utcnow() - item["sent_at"]).total_seconds())
            if data.get("sent_event_code") is None:
                data["sent_event_code"] = item["event_code"]
    hass.bus.async_fire(EVENT_RESPONSE, data)
    async_dispatcher_send(hass, SIGNAL_RESPONSE.format(entry_id), data)


class IqmPoller(DataUpdateCoordinator[dict[str, Any]]):
    """Vraagt periodiek de wachtrijen van IQ Messenger uit."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: IqmClient,
        *,
        poll_requests: bool,
        poll_responses: bool,
        interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self.poll_requests = poll_requests
        self.poll_responses = poll_responses
        # Bescherming tegen dubbel afvuren, voor het geval een GET de wachtrij niet leegt.
        self._seen: deque[str] = deque(maxlen=1000)
        self._seen_set: set[str] = set()
        self.counts = {"requests": 0, "responses": 0}

    def _is_new(self, kind: str, raw: dict[str, Any]) -> bool:
        key = f"{kind}|{raw.get('id')}|{raw.get('timestamp')}|{raw.get('responseCode') or raw.get('eventCode')}"
        if key in self._seen_set:
            return False
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(key)
        self._seen_set.add(key)
        return True

    async def _async_update_data(self) -> dict[str, Any]:
        entry_id = self.config_entry.entry_id
        try:
            requests = await self.client.take_event_requests() if self.poll_requests else []
            responses = await self.client.take_event_responses() if self.poll_responses else []
        except IqmAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except IqmError as err:
            raise UpdateFailed(str(err)) from err

        for raw in requests:
            if self._is_new("req", raw) and dispatch_request(self.hass, entry_id, raw, {"via": "poll"}):
                self.counts["requests"] += 1

        for raw in responses:
            if self._is_new("resp", raw):
                dispatch_response(self.hass, entry_id, raw, self.client.sent, {"via": "poll"})
                self.counts["responses"] += 1

        return {"last_poll": dt_util.utcnow().isoformat(), **self.counts}


class IqmServicesCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Haalt elke minuut de integratieservices op (GET /v3/integration-services)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: IqmClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} services {entry.title}",
            update_interval=timedelta(minutes=1),
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            services = await self.client.get_integration_services()
        except IqmError as err:
            raise UpdateFailed(str(err)) from err
        return {str(s.get("id")): s for s in services if s.get("id") is not None}
