"""Ontvangen via een IQM-subscription: IQ Messenger roept een webhook van Home Assistant aan.

- Met Nabu Casa wordt een cloudhook gebruikt (publieke URL zonder port forwarding).
- De subscription wordt aangemaakt of bijgewerkt via /v3/subscription, met een HMAC-geheim.
- Elk ontvangen bericht wordt ruw gelogd en als iqm_subscription_callback afgevuurd, zodat het
  echte formaat zichtbaar is. Herkende opdrachten/reacties gaan door als iqm_event_request /
  iqm_event_response, net als bij ophalen.
"""

from __future__ import annotations

import base64
from datetime import timedelta
import hashlib
import hmac
import json
import logging
from typing import Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.util import dt as dt_util

from .api import IqmClient, IqmError
from .const import (
    CONF_CALLBACK_URL,
    CONF_HMAC_SECRET,
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_CALLBACK,
    SIGNAL_SUBSCRIPTION,
)
from .coordinator import dispatch_request, dispatch_response

_LOGGER = logging.getLogger(__name__)

STATUS_INTERVAL = timedelta(minutes=15)
MAX_LOGGED_BODY = 4000


async def async_callback_url(hass: HomeAssistant, webhook_id: str) -> str:
    """Publieke URL voor de webhook: cloudhook via Nabu Casa, anders de externe URL van HA."""
    if "cloud" in hass.config.components:
        from homeassistant.components import cloud  # pylint: disable=import-outside-toplevel

        if cloud.async_active_subscription(hass):
            return await cloud.async_get_or_create_cloudhook(hass, webhook_id)
    try:
        return webhook.async_generate_url(hass, webhook_id, allow_internal=False)
    except NoURLAvailableError as err:
        raise IqmError(
            "Geen publieke URL voor Home Assistant: log in bij Nabu Casa of stel een externe URL in"
        ) from err


async def async_delete_callback(hass: HomeAssistant, webhook_id: str) -> None:
    if "cloud" in hass.config.components:
        from homeassistant.components import cloud  # pylint: disable=import-outside-toplevel

        try:
            await cloud.async_delete_cloudhook(hass, webhook_id)
        except Exception:  # noqa: BLE001 - opruimen mag nooit de rest blokkeren
            _LOGGER.debug("Cloudhook %s niet verwijderd", webhook_id)


def verify_hmac(secret: str, body: bytes, headers: dict[str, str]) -> tuple[bool | None, list[str]]:
    """Controleer de HMAC-handtekening.

    IQM stuurt de header X-HMAC-Signature mee (vastgesteld met /v3/subscription/test).
    We zoeken headers met 'signature' of 'hmac' in de naam en accepteren HMAC-SHA256 als hex of
    base64, met of zonder 'sha256='-voorvoegsel. Geeft (None, []) als er geen handtekening-header is.
    """
    sig_headers = {k: v for k, v in headers.items() if "signature" in k.lower() or "hmac" in k.lower()}
    if not sig_headers:
        return None, []
    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    expected_hex = digest.hex()
    expected_b64 = base64.b64encode(digest).decode()
    for value in sig_headers.values():
        candidate = value.strip()
        if "=" in candidate[:8] and candidate.lower().startswith("sha256="):
            candidate = candidate.split("=", 1)[1]
        if hmac.compare_digest(candidate.lower(), expected_hex) or hmac.compare_digest(candidate, expected_b64):
            return True, list(sig_headers)
    return False, list(sig_headers)


class IqmSubscription:
    """Beheert de subscription en de webhook voor één koppeling."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: IqmClient,
        *,
        receive_requests: bool,
        receive_responses: bool,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        self.webhook_id: str = entry.data[CONF_WEBHOOK_ID]
        self.secret: str = entry.data[CONF_HMAC_SECRET]
        self.services = [
            s
            for s, on in (("EVENT_REQUEST", receive_requests), ("EVENT_RESPONSE", receive_responses))
            if on
        ]
        self.callback_url: str | None = None
        self.status: dict[str, Any] = {}
        self.error: str | None = None
        self.last_callback: dict[str, Any] = {}
        self.callbacks_received = 0
        self._unsub_timer = None

    # ---------- levenscyclus ----------

    async def async_start(self) -> None:
        webhook.async_register(
            self.hass,
            DOMAIN,
            f"IQ Messenger {self.entry.title}",
            self.webhook_id,
            self._handle_webhook,
            local_only=False,
            allowed_methods=["POST"],
        )
        try:
            self.callback_url = await async_callback_url(self.hass, self.webhook_id)
            if self.entry.data.get(CONF_CALLBACK_URL) != self.callback_url:
                self.hass.config_entries.async_update_entry(
                    self.entry, data={**self.entry.data, CONF_CALLBACK_URL: self.callback_url}
                )
            await self.async_sync()
        except IqmError as err:
            self.error = str(err)
            _LOGGER.error("IQ Messenger subscription niet ingesteld: %s", err)
        self._unsub_timer = async_track_time_interval(
            self.hass, self._async_timer_refresh, STATUS_INTERVAL
        )
        self._notify()

    def async_stop(self) -> None:
        webhook.async_unregister(self.hass, self.webhook_id)
        if self._unsub_timer:
            self._unsub_timer()

    async def async_sync(self) -> None:
        """Zorg dat de subscription in IQM naar onze webhook wijst met de juiste diensten."""
        existing = await self.client.get_subscription()
        if existing is None:
            _LOGGER.info("IQ Messenger subscription aanmaken voor %s", self.services)
            await self.client.create_subscription(self.services, self.callback_url, self.secret)
        else:
            changes: dict[str, Any] = {}
            if existing.get("callbackUrl") != self.callback_url:
                if existing.get("callbackUrl"):
                    _LOGGER.warning(
                        "Bestaande subscription van deze API-gebruiker wees naar %s; wordt omgezet naar Home Assistant",
                        existing.get("callbackUrl"),
                    )
                changes["callbackUrl"] = self.callback_url
                changes["hmacSecret"] = self.secret
            if sorted(existing.get("subscribedServices") or []) != sorted(self.services):
                changes["subscribedServices"] = self.services
            if existing.get("status") != "ACTIVE":
                changes["status"] = "ACTIVE"
            if existing.get("hmacSecret") != self.secret:
                changes["hmacSecret"] = self.secret
            if changes:
                await self.client.patch_subscription(changes)
        await self.async_refresh_status()

    async def async_refresh_status(self) -> None:
        try:
            self.status = await self.client.get_subscription() or {}
            self.error = None if self.status else "Geen subscription gevonden in IQ Messenger"
        except IqmError as err:
            self.error = str(err)
        self._notify()

    async def _async_timer_refresh(self, _now) -> None:
        await self.async_refresh_status()

    async def async_test(self) -> dict[str, Any]:
        result = await self.client.test_subscription()
        await self.async_refresh_status()
        return result

    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_SUBSCRIPTION.format(self.entry.entry_id))

    # ---------- webhook ----------

    async def _handle_webhook(
        self, hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        # Via Nabu Casa komt een MockRequest binnen zonder .read(); .content.read() werkt voor beide.
        body = await request.content.read()
        headers = dict(request.headers)
        hmac_valid, sig_headers = verify_hmac(self.secret, body, headers)
        text = body.decode("utf-8", errors="replace")

        _LOGGER.info(
            "IQ Messenger callback ontvangen (hmac=%s, headers=%s): %s",
            hmac_valid,
            sorted(headers),
            text[:MAX_LOGGED_BODY],
        )
        self.callbacks_received += 1
        self.last_callback = {
            "received_at": dt_util.now().isoformat(),
            "hmac_valid": hmac_valid,
            "signature_headers": sig_headers,
            "header_names": sorted(headers),
            "body": text[:MAX_LOGGED_BODY],
        }
        self._notify()

        if hmac_valid is not True:
            # Alleen berichten met een geldige X-HMAC-Signature: zonder die controle kan iedereen
            # die de webhook-URL kent opdrachten naar Home Assistant sturen.
            _LOGGER.warning(
                "IQ Messenger callback geweigerd: %s",
                "geen HMAC-handtekening" if hmac_valid is None else f"HMAC klopt niet ({sig_headers})",
            )
            return web.Response(status=401)

        hass.bus.async_fire(
            EVENT_CALLBACK,
            {"config_entry_id": self.entry.entry_id, "hmac_valid": hmac_valid, "body": text[:MAX_LOGGED_BODY]},
        )

        try:
            parsed: Any = json.loads(text) if text.strip() else None
        except ValueError:
            parsed = None
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if isinstance(item, dict):
                self._dispatch(item, hmac_valid)
        return web.Response(status=200)

    def _dispatch(self, item: dict[str, Any], hmac_valid: bool | None) -> None:
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else item
        payload = dict(payload)
        recipient = item.get("recipient")
        extra = {
            "via": "subscription",
            "hmac_valid": hmac_valid,
            "recipient": recipient,
            "subscriber": item.get("username"),
        }
        entry_id = self.entry.entry_id
        if "responseCode" in payload:
            if not payload.get("configurationItem") and isinstance(payload.get("configurationItemResponse"), dict):
                payload["configurationItem"] = payload["configurationItemResponse"]
            if not payload.get("configurationItem") and recipient:
                payload["configurationItem"] = {"code": recipient}
            dispatch_response(self.hass, entry_id, payload, self.client.sent, extra)
        elif "eventCode" in payload:
            if not payload.get("configurationItemCode") and recipient:
                payload["configurationItemCode"] = recipient
            dispatch_request(self.hass, entry_id, payload, extra)
        else:
            _LOGGER.info("IQ Messenger callback zonder herkenbaar event (bijv. test-probe): %s", item)
