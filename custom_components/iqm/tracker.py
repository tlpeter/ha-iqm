"""Houdt verstuurde events bij tot IQ Messenger erop reageert.

- Sensor 'Wacht op reactie' toont het aantal events zonder reactie.
- Na de ingestelde time-out wordt één keer iqm_event_unanswered afgevuurd (voor escalatie).
- Werkt alleen als reacties ontvangen worden (ophalen of subscription met reacties aan).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import EVENT_UNANSWERED, SIGNAL_OPEN_ALARMS

CHECK_INTERVAL = timedelta(seconds=15)
FORGET_AFTER = timedelta(hours=24)


class OpenAlarms:
    def __init__(self, hass: HomeAssistant, entry_id: str, timeout_minutes: int) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.timeout = timedelta(minutes=timeout_minutes) if timeout_minutes > 0 else None
        self.items: dict[str, dict[str, Any]] = {}
        self._unsub: CALLBACK_TYPE | None = None

    def start(self) -> CALLBACK_TYPE:
        self._unsub = async_track_time_interval(self.hass, self._check, CHECK_INTERVAL)
        return self.stop

    @callback
    def stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def add(self, payload: dict[str, Any]) -> None:
        event_id = payload.get("id")
        if not event_id:
            return
        self.items[str(event_id)] = {
            "id": event_id,
            "event_code": payload.get("eventCode"),
            "device_code": payload.get("configurationItemCode"),
            "message": payload.get("message"),
            "sent_at": dt_util.utcnow(),
            "escalated": False,
        }
        self._notify()

    @callback
    def resolve(self, event_id: Any) -> dict[str, Any] | None:
        item = self.items.pop(str(event_id), None)
        if item is not None:
            self._notify()
        return item

    @callback
    def check_now(self) -> None:
        self._check(dt_util.utcnow())

    @callback
    def _check(self, now: datetime) -> None:
        now = dt_util.utcnow()
        changed = False
        for key, item in list(self.items.items()):
            age = now - item["sent_at"]
            if age > FORGET_AFTER:
                del self.items[key]
                changed = True
                continue
            if self.timeout and not item["escalated"] and age >= self.timeout:
                item["escalated"] = True
                changed = True
                self.hass.bus.async_fire(
                    EVENT_UNANSWERED,
                    {
                        "config_entry_id": self.entry_id,
                        "id": item["id"],
                        "event_code": item["event_code"],
                        "device_code": item["device_code"],
                        "message": item["message"],
                        "sent_at": item["sent_at"].isoformat(),
                        "waiting_minutes": round(age.total_seconds() / 60, 1),
                    },
                )
        if changed:
            self._notify()

    def as_list(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        return [
            {
                "id": i["id"],
                "event_code": i["event_code"],
                "device_code": i["device_code"],
                "message": i["message"],
                "sent_at": i["sent_at"].isoformat(),
                "waiting_minutes": round((now - i["sent_at"]).total_seconds() / 60, 1),
                "escalated": i["escalated"],
            }
            for i in self.items.values()
        ]

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_OPEN_ALARMS.format(self.entry_id))
