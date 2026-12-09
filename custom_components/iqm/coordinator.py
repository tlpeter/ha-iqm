"""Haalt opdrachten en reacties op uit IQ Messenger (IQM → HA).

API v3 zet deze in een wachtrij:
- GET /v3/event            → opdrachten die een IQM-flow naar een REST-configuration item stuurt
- GET /v3/event/responses  → reacties op events die HA eerder verstuurde

Elke opdracht/reactie wordt als HA-event afgevuurd (iqm_event_request / iqm_event_response)
en doorgegeven aan de event-entities.
"""

from __future__ import annotations

from collections import deque
from datetime import timedelta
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

        now = dt_util.utcnow()
        for raw in requests:
            if not self._is_new("req", raw):
                continue
            sent_at = dt_util.parse_datetime(str(raw.get("timestamp") or ""))
            if sent_at and sent_at.tzinfo and now - sent_at > MAX_REQUEST_AGE:
                _LOGGER.warning(
                    "Oude opdracht uit IQ Messenger overgeslagen (%s, %s)",
                    raw.get("eventCode"),
                    raw.get("timestamp"),
                )
                continue
            data = {"config_entry_id": entry_id, **normalize_request(raw)}
            self.counts["requests"] += 1
            self.hass.bus.async_fire(EVENT_REQUEST, data)
            async_dispatcher_send(self.hass, SIGNAL_REQUEST.format(entry_id), data)

        for raw in responses:
            if not self._is_new("resp", raw):
                continue
            data = {"config_entry_id": entry_id, **normalize_response(raw, self.client.sent)}
            self.counts["responses"] += 1
            self.hass.bus.async_fire(EVENT_RESPONSE, data)
            async_dispatcher_send(self.hass, SIGNAL_RESPONSE.format(entry_id), data)

        return {"last_poll": dt_util.utcnow().isoformat(), **self.counts}
