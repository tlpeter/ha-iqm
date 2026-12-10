"""Camerabeelden voor IQ Messenger.

Bij een event met een camera maakt Home Assistant een momentopname en zet die achter een
onraadbare, tijdelijke URL. Die URL gaat als cameraUrl mee naar IQ Messenger, zodat de
ontvanger het beeld kan openen. Het beeld staat alleen in het geheugen en verloopt na 24 uur.
"""

from __future__ import annotations

from dataclasses import dataclass
import secrets
import time

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN

SNAPSHOT_TTL = 24 * 3600
MAX_SNAPSHOTS = 50
DATA_SNAPSHOTS = f"{DOMAIN}_snapshots"


@dataclass
class Snapshot:
    created: float
    content_type: str
    content: bytes


def _store(hass: HomeAssistant) -> dict[str, Snapshot]:
    return hass.data.setdefault(DATA_SNAPSHOTS, {})


def _prune(store: dict[str, Snapshot]) -> None:
    now = time.time()
    for token in [t for t, s in store.items() if now - s.created > SNAPSHOT_TTL]:
        del store[token]
    while len(store) > MAX_SNAPSHOTS:
        del store[next(iter(store))]


class IqmSnapshotView(HomeAssistantView):
    """Publieke, tijdelijke URL voor een momentopname (zonder inlog, met onraadbare token)."""

    url = "/api/iqm/snapshot/{token}"
    name = "api:iqm:snapshot"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, token: str) -> web.Response:
        store = _store(self.hass)
        _prune(store)
        snap = store.get(token)
        if snap is None:
            return web.Response(status=404, text="Beeld niet (meer) beschikbaar")
        return web.Response(
            body=snap.content,
            content_type=snap.content_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )


def public_base_url(hass: HomeAssistant) -> str:
    try:
        return get_url(hass, allow_internal=False, prefer_external=True)
    except NoURLAvailableError as err:
        raise HomeAssistantError(
            "Geen publieke URL voor Home Assistant: zet Nabu Casa remote access aan of stel een externe URL in"
        ) from err


async def _async_get_image(hass: HomeAssistant, camera_entity: str) -> tuple[str, bytes]:
    from homeassistant.components import camera  # pylint: disable=import-outside-toplevel

    image = await camera.async_get_image(hass, camera_entity)
    return image.content_type or "image/jpeg", image.content


async def async_snapshot_url(hass: HomeAssistant, camera_entity: str) -> str:
    """Maak een momentopname en geef de publieke URL ervan terug."""
    base = public_base_url(hass)
    try:
        content_type, content = await _async_get_image(hass, camera_entity)
    except HomeAssistantError as err:
        raise HomeAssistantError(f"Geen beeld van {camera_entity}: {err}") from err
    token = secrets.token_urlsafe(24)
    store = _store(hass)
    store[token] = Snapshot(time.time(), content_type, content)
    _prune(store)
    return f"{base}/api/iqm/snapshot/{token}"
