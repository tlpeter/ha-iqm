"""IQ Messenger integratie: events naar IQ Messenger sturen en opdrachten/reacties ophalen."""

from __future__ import annotations

import logging
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import IqmAuthError, IqmClient, IqmConnectionError, IqmError, build_event_payload
from .coordinator import IqmPoller
from .models import IqmData
from .subscription import IqmSubscription, async_delete_callback
from .const import (
    ATTR_CATEGORY,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DEVICE_CODE,
    ATTR_EVENT_CODE,
    ATTR_EVENT_ID,
    ATTR_EXTRA,
    ATTR_LOCATION_NAME,
    ATTR_MESSAGE,
    ATTR_PHASE,
    ATTR_PRIORITY,
    ATTR_SOURCE,
    ATTR_TYPE,
    CONF_ALLOW_PRIVATE_CERT,
    CONF_CLIENT_ID,
    CONF_EVENT_PATH,
    CONF_CALLBACK_URL,
    CONF_HMAC_SECRET,
    CONF_POLL_REQUESTS,
    CONF_POLL_RESPONSES,
    CONF_PROTOCOL,
    CONF_RECEIVE_MODE,
    CONF_SCAN_INTERVAL,
    CONF_WEBHOOK_ID,
    MODE_POLL,
    MODE_SUBSCRIPTION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_CLIENT_ID,
    DEFAULT_EVENT_PATH,
    DOMAIN,
    EVENT_SENT,
    SERVICE_SEND_EVENT,
    SIGNAL_EVENT_RESULT,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.EVENT, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type IqmConfigEntry = ConfigEntry[IqmData]

SEND_EVENT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_EVENT_CODE): cv.string,
        vol.Optional(ATTR_DEVICE_CODE, default=""): cv.string,
        vol.Optional(ATTR_SOURCE, default=""): cv.string,
        vol.Optional(ATTR_CATEGORY, default=""): cv.string,
        vol.Optional(ATTR_TYPE, default=""): cv.string,
        vol.Optional(ATTR_PHASE, default=""): cv.string,
        vol.Optional(ATTR_PRIORITY, default=""): cv.string,
        vol.Optional(ATTR_MESSAGE, default=""): cv.string,
        vol.Optional(ATTR_EVENT_ID, default=""): cv.string,
        vol.Optional(ATTR_LOCATION_NAME, default=""): cv.string,
        vol.Optional(ATTR_EXTRA): dict,
    }
)


def _client_from_entry(hass: HomeAssistant, entry: ConfigEntry) -> IqmClient:
    data = entry.data
    return IqmClient(
        async_get_clientsession(hass),
        protocol=data[CONF_PROTOCOL],
        host=data[CONF_HOST],
        port=data.get(CONF_PORT),
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        client_id=data.get(CONF_CLIENT_ID) or DEFAULT_CLIENT_ID,
        event_path=data.get(CONF_EVENT_PATH) or DEFAULT_EVENT_PATH,
        allow_private_certificate=data.get(CONF_ALLOW_PRIVATE_CERT, False),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registreer de actie iqm.send_event (één keer, voor alle systemen)."""

    async def handle_send_event(call: ServiceCall) -> ServiceResponse:
        entries = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED
        ]
        wanted = call.data.get(ATTR_CONFIG_ENTRY_ID)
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

        entry: IqmConfigEntry = entries[0]
        client = entry.runtime_data.client
        payload = build_event_payload(
            event_code=call.data[ATTR_EVENT_CODE],
            device_code=call.data[ATTR_DEVICE_CODE],
            source=call.data[ATTR_SOURCE],
            category=call.data[ATTR_CATEGORY],
            type_=call.data[ATTR_TYPE],
            phase=call.data[ATTR_PHASE],
            priority=call.data[ATTR_PRIORITY],
            message=call.data[ATTR_MESSAGE],
            event_id=call.data[ATTR_EVENT_ID],
            location_name=call.data[ATTR_LOCATION_NAME],
            extra=call.data.get(ATTR_EXTRA),
        )

        try:
            result = await client.send_event(payload)
        except IqmAuthError as err:
            _notify(hass, entry, payload, None, str(err))
            raise HomeAssistantError(f"IQ Messenger weigert de inlog: {err}") from err
        except IqmError as err:
            _notify(hass, entry, payload, None, str(err))
            raise HomeAssistantError(f"IQ Messenger niet bereikbaar: {err}") from err

        _notify(hass, entry, payload, result.as_dict(), None)
        if not result.ok:
            raise HomeAssistantError(
                f"IQ Messenger gaf status {result.status}: {result.body[:300]}"
            )
        if call.return_response:
            return {"payload": payload, **result.as_dict()}
        return None

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_EVENT,
        handle_send_event,
        schema=SEND_EVENT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


def _notify(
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
        "ok": bool(result and result["ok"]),
        "status": result["status"] if result else None,
        "error": error,
    }
    hass.bus.async_fire(EVENT_SENT, info)
    async_dispatcher_send(hass, SIGNAL_EVENT_RESULT.format(entry.entry_id), info)


async def async_setup_entry(hass: HomeAssistant, entry: IqmConfigEntry) -> bool:
    client = _client_from_entry(hass, entry)
    try:
        await client.test_connection()
    except IqmAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except IqmConnectionError as err:
        raise ConfigEntryNotReady(str(err)) from err
    except IqmError as err:
        raise ConfigEntryNotReady(str(err)) from err

    data = IqmData(client=client)
    try:
        data.version = await client.get_version()
    except IqmError as err:
        _LOGGER.debug("Versie van IQ Messenger niet opgehaald: %s", err)

    options = entry.options
    receive_requests = options.get(CONF_POLL_REQUESTS, False)
    receive_responses = options.get(CONF_POLL_RESPONSES, False)
    mode = options.get(CONF_RECEIVE_MODE, MODE_POLL)
    data.receive_requests = receive_requests
    data.receive_responses = receive_responses
    receiving = receive_requests or receive_responses

    if receiving and mode == MODE_SUBSCRIPTION:
        if not entry.data.get(CONF_WEBHOOK_ID) or not entry.data.get(CONF_HMAC_SECRET):
            hass.config_entries.async_update_entry(
                entry,
                data={
                    **entry.data,
                    CONF_WEBHOOK_ID: webhook.async_generate_id(),
                    CONF_HMAC_SECRET: secrets.token_urlsafe(32),
                },
            )
        data.subscription = IqmSubscription(
            hass,
            entry,
            client,
            receive_requests=receive_requests,
            receive_responses=receive_responses,
        )
        await data.subscription.async_start()
        entry.async_on_unload(data.subscription.async_stop)
    else:
        # Niet (meer) via subscription: ruim een subscription op die naar ons wees,
        # anders leest IQM de wachtrij leeg en komt er via ophalen niets binnen.
        await _async_cleanup_subscription(hass, entry, client)
        if receiving:
            data.poller = IqmPoller(
                hass,
                entry,
                client,
                poll_requests=receive_requests,
                poll_responses=receive_responses,
                interval=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            )

    entry.runtime_data = data
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if data.poller is not None:
        # Pas ophalen als de entities bestaan, zodat de eerste opdracht niet verloren gaat.
        await data.poller.async_refresh()
    return True


async def _async_cleanup_subscription(
    hass: HomeAssistant, entry: ConfigEntry, client: IqmClient, *, update_entry: bool = True
) -> None:
    our_url = entry.data.get(CONF_CALLBACK_URL)
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        return
    try:
        existing = await client.get_subscription()
        if existing and our_url and existing.get("callbackUrl") == our_url:
            await client.delete_subscription()
            _LOGGER.info("IQ Messenger subscription verwijderd (ontvangen staat niet meer op subscription)")
    except IqmError as err:
        _LOGGER.warning("IQ Messenger subscription niet opgeruimd: %s", err)
        return
    await async_delete_callback(hass, webhook_id)
    if not update_entry:
        return
    hass.config_entries.async_update_entry(
        entry,
        data={k: v for k, v in entry.data.items() if k not in (CONF_WEBHOOK_ID, CONF_HMAC_SECRET, CONF_CALLBACK_URL)},
    )


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Koppeling verwijderd: ruim de subscription in IQM op als die naar ons wees."""
    if not entry.data.get(CONF_WEBHOOK_ID):
        return
    client = _client_from_entry(hass, entry)
    await _async_cleanup_subscription(hass, entry, client, update_entry=False)


async def _async_options_updated(hass: HomeAssistant, entry: IqmConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IqmConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
