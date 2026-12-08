"""Kleine REST-client voor de IQ Messenger event-API.

Gedrag is gelijk aan de IQM API Tool (tlpeter/iqm-api-tool):
- v1: Basic-authenticatie met gebruikersnaam/wachtwoord
- v2/v3: Bearer-token via POST /api/v2/token (password grant)
- v3: deviceCode wordt als configurationItemCode verstuurd
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=15)


class IqmError(Exception):
    """Algemene fout richting IQ Messenger."""


class IqmAuthError(IqmError):
    """Gebruikersnaam, wachtwoord of token niet geaccepteerd."""


class IqmConnectionError(IqmError):
    """IQ Messenger niet bereikbaar."""


@dataclass
class IqmResult:
    ok: bool
    status: int
    body: str
    duration_ms: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": self.status,
            "response": self.body[:2000],
            "duration_ms": self.duration_ms,
        }


def compact(obj: dict[str, Any]) -> dict[str, Any]:
    """Verwijder lege strings en lege subobjecten, net als compactObject in de API Tool."""
    out: dict[str, Any] = {}
    for key, value in obj.items():
        if isinstance(value, dict):
            nested = compact(value)
            if nested:
                out[key] = nested
        elif value is None or value == "":
            continue
        else:
            out[key] = value
    return out


def build_event_payload(
    api_version: str,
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
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bouw de event-body zoals de IQM API Tool die verstuurt."""
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    payload: dict[str, Any] = {
        "id": event_id,
        "timestamp": now,
        "eventCode": event_code,
        "source": source,
        "category": category,
        "type": type_,
        "phase": phase,
        "priority": priority,
        "message": message,
        "eventLocation": {
            "name": location_name,
            "geoName": location_name,
            "timestamp": now if location_name else "",
        },
    }
    if api_version == "v3":
        payload["configurationItemCode"] = device_code
    else:
        payload["deviceCode"] = device_code
    if extra:
        payload.update(extra)
    return compact(payload)


class IqmClient:
    """Verstuurt events naar één IQ Messenger systeem."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        protocol: str,
        host: str,
        port: int | None,
        api_version: str,
        username: str,
        password: str,
        client_id: str,
        event_path: str,
        allow_private_certificate: bool,
    ) -> None:
        self._session = session
        port_part = f":{port}" if port else ""
        self.base_url = f"{protocol}://{host}{port_part}"
        self.api_version = api_version
        self._username = username
        self._password = password
        self._client_id = client_id
        self.event_path = event_path
        self._ssl: bool | None = False if (protocol == "https" and allow_private_certificate) else None
        self._token: str | None = None
        self._token_expires = 0.0

    @property
    def uses_token(self) -> bool:
        return self.api_version in ("v2", "v3")

    async def _fetch_token(self) -> str:
        data = {
            "grant_type": "password",
            "client_id": self._client_id,
            "username": self._username,
            "password": self._password,
            "scope": "openid",
        }
        try:
            async with self._session.post(
                f"{self.base_url}/api/v2/token",
                data=data,
                headers={"Accept": "application/json"},
                ssl=self._ssl,
                timeout=TIMEOUT,
            ) as resp:
                text = await resp.text()
                if resp.status in (400, 401, 403):
                    raise IqmAuthError(f"Token geweigerd ({resp.status}): {text[:200]}")
                if resp.status >= 300:
                    raise IqmError(f"Tokenaanvraag mislukt ({resp.status}): {text[:200]}")
                try:
                    body = await resp.json(content_type=None)
                except ValueError as err:
                    raise IqmError("Tokenantwoord is geen JSON") from err
        except aiohttp.ClientError as err:
            raise IqmConnectionError(str(err)) from err
        except TimeoutError as err:
            raise IqmConnectionError("Time-out na 15 seconden") from err

        token = body.get("access_token")
        if not token:
            raise IqmError("Geen access_token in het antwoord")
        expires_in = float(body.get("expires_in") or 300)
        self._token = token
        self._token_expires = time.monotonic() + max(expires_in - 30, 10)
        return token

    async def _auth_header(self, force_refresh: bool = False) -> str:
        if not self.uses_token:
            raw = f"{self._username}:{self._password}".encode()
            return "Basic " + base64.b64encode(raw).decode()
        if force_refresh or not self._token or time.monotonic() >= self._token_expires:
            await self._fetch_token()
        return f"Bearer {self._token}"

    async def test_connection(self) -> None:
        """Controleer de verbinding. Bij v2/v3 wordt een token opgehaald.

        Bij v1 is er geen los testendpoint; dan controleren we alleen of de server antwoordt.
        """
        if self.uses_token:
            await self._fetch_token()
            return
        try:
            async with self._session.get(
                self.base_url, ssl=self._ssl, timeout=TIMEOUT, allow_redirects=False
            ):
                return
        except aiohttp.ClientError as err:
            raise IqmConnectionError(str(err)) from err
        except TimeoutError as err:
            raise IqmConnectionError("Time-out na 15 seconden") from err

    async def send_event(self, payload: dict[str, Any]) -> IqmResult:
        url = f"{self.base_url}{self.event_path}"
        for attempt in (1, 2):
            headers = {
                "Authorization": await self._auth_header(force_refresh=attempt == 2),
                "Accept": "application/json, text/plain, */*",
            }
            started = time.monotonic()
            try:
                async with self._session.post(
                    url, json=payload, headers=headers, ssl=self._ssl, timeout=TIMEOUT
                ) as resp:
                    text = await resp.text()
                    result = IqmResult(
                        ok=200 <= resp.status < 300,
                        status=resp.status,
                        body=text,
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
            except aiohttp.ClientError as err:
                raise IqmConnectionError(str(err)) from err
            except TimeoutError as err:
                raise IqmConnectionError("Time-out na 15 seconden") from err

            # Verlopen token: één keer opnieuw proberen met een vers token.
            if result.status == 401 and self.uses_token and attempt == 1:
                continue
            return result
        return result
