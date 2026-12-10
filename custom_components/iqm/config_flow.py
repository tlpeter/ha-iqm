"""Config flow voor IQ Messenger."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import IqmAuthError, IqmClient, IqmConnectionError, IqmError
from .const import (
    CONF_ALLOW_PRIVATE_CERT,
    CONF_CLIENT_ID,
    CONF_EVENT_PATH,
    CONF_MONITOR_SERVICES,
    CONF_NOTIFY_DEVICE_CODE,
    CONF_NOTIFY_EVENT_CODE,
    CONF_POLL_REQUESTS,
    CONF_POLL_RESPONSES,
    CONF_PROTOCOL,
    CONF_RECEIVE_MODE,
    CONF_RESPONSE_TIMEOUT,
    CONF_SCAN_INTERVAL,
    DEFAULT_RESPONSE_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_CLIENT_ID,
    DEFAULT_EVENT_PATH,
    DEFAULT_PROTOCOL,
    DOMAIN,
    MODE_POLL,
    MODE_SUBSCRIPTION,
)


def _schema(defaults: Mapping[str, Any], *, password_optional: bool = False) -> vol.Schema:
    password_key = vol.Optional(CONF_PASSWORD) if password_optional else vol.Required(CONF_PASSWORD)
    return vol.Schema(
        {
            vol.Required(CONF_PROTOCOL, default=defaults.get(CONF_PROTOCOL, DEFAULT_PROTOCOL)): SelectSelector(
                SelectSelectorConfig(options=["https", "http"], mode=SelectSelectorMode.DROPDOWN)
            ),
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Optional(CONF_PORT, description={"suggested_value": defaults.get(CONF_PORT)}): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            password_key: TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Optional(CONF_CLIENT_ID, default=defaults.get(CONF_CLIENT_ID, DEFAULT_CLIENT_ID)): str,
            vol.Optional(CONF_EVENT_PATH, description={"suggested_value": defaults.get(CONF_EVENT_PATH)}): str,
            vol.Optional(CONF_ALLOW_PRIVATE_CERT, default=defaults.get(CONF_ALLOW_PRIVATE_CERT, False)): bool,
        }
    )


class IqmConfigFlow(ConfigFlow, domain=DOMAIN):
    """Stel een IQ Messenger systeem in."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return IqmOptionsFlow()

    async def _validate(self, data: dict[str, Any]) -> dict[str, str]:
        errors: dict[str, str] = {}
        host = str(data.get(CONF_HOST, "")).strip()
        if not host or "://" in host or "/" in host:
            return {CONF_HOST: "invalid_host"}
        event_path = data.get(CONF_EVENT_PATH)
        if event_path and not str(event_path).startswith("/"):
            return {CONF_EVENT_PATH: "invalid_path"}
        client = IqmClient(
            async_get_clientsession(self.hass),
            protocol=data[CONF_PROTOCOL],
            host=host,
            port=data.get(CONF_PORT),
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            client_id=data.get(CONF_CLIENT_ID) or DEFAULT_CLIENT_ID,
            event_path=event_path or DEFAULT_EVENT_PATH,
            allow_private_certificate=data.get(CONF_ALLOW_PRIVATE_CERT, False),
        )
        try:
            await client.test_connection()
        except IqmAuthError:
            errors["base"] = "invalid_auth"
        except IqmConnectionError:
            errors["base"] = "cannot_connect"
        except IqmError:
            errors["base"] = "unknown"
        return errors

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(
                f"{user_input[CONF_HOST]}:{user_input.get(CONF_PORT) or ''}:{user_input[CONF_USERNAME]}"
            )
            self._abort_if_unique_id_configured()
            errors = await self._validate(user_input)
            if not errors:
                return self.async_create_entry(
                    title=f"IQ Messenger {user_input[CONF_HOST]}",
                    data=user_input,
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            # Leeg wachtwoord = huidige wachtwoord houden
            if not user_input.get(CONF_PASSWORD):
                user_input[CONF_PASSWORD] = entry.data[CONF_PASSWORD]
            # Leeggemaakte optionele velden echt leegmaken
            for key in (CONF_PORT, CONF_EVENT_PATH):
                user_input.setdefault(key, None)
            errors = await self._validate(user_input)
            if not errors:
                # Webhook-id en HMAC-geheim van een subscription bewaren
                return self.async_update_reload_and_abort(entry, data={**entry.data, **user_input})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(user_input or entry.data, password_optional=True),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            errors = await self._validate(data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME]): str,
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )


class IqmOptionsFlow(OptionsFlow):
    """Instellingen voor ophalen uit IQ Messenger (IQM → HA)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            user_input[CONF_RESPONSE_TIMEOUT] = int(user_input[CONF_RESPONSE_TIMEOUT])
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_RECEIVE_MODE, default=opts.get(CONF_RECEIVE_MODE, MODE_POLL)): SelectSelector(
                        SelectSelectorConfig(
                            options=[MODE_POLL, MODE_SUBSCRIPTION],
                            translation_key="receive_mode",
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(CONF_POLL_REQUESTS, default=opts.get(CONF_POLL_REQUESTS, False)): bool,
                    vol.Required(CONF_POLL_RESPONSES, default=opts.get(CONF_POLL_RESPONSES, False)): bool,
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                    ): NumberSelector(
                        NumberSelectorConfig(min=2, max=300, step=1, unit_of_measurement="s", mode=NumberSelectorMode.BOX)
                    ),
                    vol.Required(
                        CONF_RESPONSE_TIMEOUT,
                        default=opts.get(CONF_RESPONSE_TIMEOUT, DEFAULT_RESPONSE_TIMEOUT),
                    ): NumberSelector(
                        NumberSelectorConfig(min=0, max=240, step=1, unit_of_measurement="min", mode=NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_NOTIFY_EVENT_CODE,
                        description={"suggested_value": opts.get(CONF_NOTIFY_EVENT_CODE)},
                    ): str,
                    vol.Optional(
                        CONF_NOTIFY_DEVICE_CODE,
                        description={"suggested_value": opts.get(CONF_NOTIFY_DEVICE_CODE)},
                    ): str,
                    vol.Required(
                        CONF_MONITOR_SERVICES, default=opts.get(CONF_MONITOR_SERVICES, True)
                    ): bool,
                }
            ),
        )
