"""Kleine REST-client voor de IQ Messenger event-API v3.

- Bearer-token via POST /api/v2/token (zelfde endpoint als de IQM API Tool)
- Token wordt vernieuwd vóór het verloopt: eerst met refresh_token, anders opnieuw inloggen
- deviceCode wordt als configurationItemCode verstuurd
"""

from __future__ import annotations

import json
import time
import uuid
from urllib.parse import quote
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
    camera_url: str = "",
    web_url: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bouw de event-body zoals de IQM API Tool die verstuurt."""
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    payload: dict[str, Any] = {
        # Altijd een id meesturen, zodat reacties van IQM aan dit event te koppelen zijn.
        "id": event_id or f"ha-{uuid.uuid4().hex[:12]}",
        "timestamp": now,
        "eventCode": event_code,
        "source": source,
        "category": category,
        "type": type_,
        "phase": phase,
        "priority": priority,
        "message": message,
        "cameraUrl": camera_url,
        "webUrl": web_url,
        "eventLocation": {
            "name": location_name,
            "geoName": location_name,
            "timestamp": now if location_name else "",
        },
    }
    payload["configurationItemCode"] = device_code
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
        username: str,
        password: str,
        client_id: str,
        event_path: str,
        allow_private_certificate: bool,
    ) -> None:
        self._session = session
        port_part = f":{port}" if port else ""
        self.base_url = f"{protocol}://{host}{port_part}"
        self.api_version = "v3"
        self._username = username
        self._password = password
        self._client_id = client_id
        self.event_path = event_path
        self._ssl: bool | None = False if (protocol == "https" and allow_private_certificate) else None
        self._token: str | None = None
        self._token_expires = 0.0
        self._refresh_token: str | None = None
        self._refresh_expires = 0.0
        # Laatst verstuurde events per id, om reacties van IQM eraan te koppelen.
        self.sent: dict[str, dict[str, Any]] = {}

    async def _fetch_token(self, use_refresh: bool = False) -> str:
        if use_refresh and self._refresh_token:
            data = {
                "grant_type": "refresh_token",
                "client_id": self._client_id,
                "refresh_token": self._refresh_token,
            }
        else:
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
        now = time.monotonic()
        expires_in = float(body.get("expires_in") or 300)
        self._token = token
        self._token_expires = now + max(expires_in - 30, 10)
        self._refresh_token = body.get("refresh_token")
        refresh_in = float(body.get("refresh_expires_in") or 0)
        self._refresh_expires = now + max(refresh_in - 30, 0) if self._refresh_token else 0.0
        return token

    async def _auth_header(self, force_new: bool = False) -> str:
        now = time.monotonic()
        if force_new or not self._token:
            await self._fetch_token()
        elif now >= self._token_expires:
            # refresh_expires_in 0 betekent bij Keycloak: geldig zolang de sessie loopt
            can_refresh = self._refresh_token and (
                self._refresh_expires == 0.0 or now < self._refresh_expires
            )
            if can_refresh:
                try:
                    await self._fetch_token(use_refresh=True)
                except IqmError:
                    await self._fetch_token()
            else:
                await self._fetch_token()
        return f"Bearer {self._token}"

    async def test_connection(self) -> None:
        """Controleer de verbinding door een token op te halen."""
        await self._fetch_token()

    async def _request(self, method: str, path: str, payload: Any = None) -> IqmResult:
        """Verstuur een geautoriseerd verzoek; bij 401 één keer opnieuw met een vers token."""
        url = f"{self.base_url}{path}"
        result: IqmResult | None = None
        for attempt in (1, 2):
            headers = {
                "Authorization": await self._auth_header(force_new=attempt == 2),
                "Accept": "application/json, text/plain, */*",
            }
            started = time.monotonic()
            try:
                async with self._session.request(
                    method,
                    url,
                    json=payload,
                    headers=headers,
                    ssl=self._ssl,
                    timeout=TIMEOUT,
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

            if result.status == 401 and attempt == 1:
                continue
            return result
        assert result is not None
        return result

    async def send_event(self, payload: dict[str, Any]) -> IqmResult:
        result = await self._request("POST", self.event_path, payload)
        if result.ok and payload.get("id"):
            self.sent[str(payload["id"])] = {
                "event_code": payload.get("eventCode"),
                "message": payload.get("message"),
            }
            while len(self.sent) > 500:
                self.sent.pop(next(iter(self.sent)))
        return result

    async def get_json(self, path: str) -> Any:
        """GET op de API; geeft de JSON terug of gooit IqmError."""
        result = await self._request("GET", path)
        if result.status in (401, 403):
            raise IqmAuthError(f"Geen toegang tot {path} ({result.status}): {result.body[:200]}")
        if not result.ok:
            raise IqmError(f"{path} gaf status {result.status}: {result.body[:200]}")
        if not result.body.strip():
            return None
        try:
            return json.loads(result.body)
        except ValueError as err:
            raise IqmError(f"{path} gaf geen JSON terug") from err

    async def take_event_requests(self) -> list[dict[str, Any]]:
        """Opdrachten die een IQM-flow naar HA stuurt (GET /v3/event, leest de wachtrij leeg)."""
        data = await self.get_json("/api/v3/event")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def take_event_responses(self) -> list[dict[str, Any]]:
        """Reacties op eerder verstuurde events (GET /v3/event/responses)."""
        data = await self.get_json("/api/v3/event/responses")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def get_integration_services(self) -> list[dict[str, Any]]:
        data = await self.get_json("/api/v3/integration-services")
        if isinstance(data, dict):
            data = data.get("content") or data.get("items") or [data]
        return [d for d in (data or []) if isinstance(d, dict)]

    async def get_version(self) -> dict[str, Any]:
        data = await self.get_json("/api/v3/version")
        return data if isinstance(data, dict) else {}

    # ---------- subscriptions (push van IQM naar een callback-URL) ----------

    async def get_subscription(self) -> dict[str, Any] | None:
        result = await self._request("GET", "/api/v3/subscription")
        if result.status == 404:
            return None
        if not result.ok:
            raise IqmError(f"Subscription ophalen gaf status {result.status}: {result.body[:200]}")
        return json.loads(result.body) if result.body.strip() else {}

    async def create_subscription(self, services: list[str], callback_url: str, hmac_secret: str) -> dict[str, Any]:
        result = await self._request(
            "POST",
            "/api/v3/subscription",
            {"subscribedServices": services, "callbackUrl": callback_url, "hmacSecret": hmac_secret},
        )
        if not result.ok:
            raise IqmError(f"Subscription aanmaken gaf status {result.status}: {result.body[:200]}")
        return json.loads(result.body) if result.body.strip() else {}

    async def patch_subscription(self, fields: dict[str, Any]) -> dict[str, Any]:
        result = await self._request("PATCH", "/api/v3/subscription", fields)
        if not result.ok:
            raise IqmError(f"Subscription bijwerken gaf status {result.status}: {result.body[:200]}")
        return json.loads(result.body) if result.body.strip() else {}

    async def delete_subscription(self) -> None:
        result = await self._request("DELETE", "/api/v3/subscription")
        if not result.ok and result.status != 404:
            raise IqmError(f"Subscription verwijderen gaf status {result.status}: {result.body[:200]}")

    async def test_subscription(self) -> dict[str, Any]:
        result = await self._request("POST", "/api/v3/subscription/test")
        if result.status == 504:
            return {"statusCode": None, "message": "IQM kreeg geen antwoord van de callback-URL (time-out)."}
        if not result.ok:
            raise IqmError(f"Subscription-test gaf status {result.status}: {result.body[:200]}")
        return json.loads(result.body) if result.body.strip() else {}

    # ---------- configuration items en groepen ----------

    async def _json_call(self, method: str, path: str, payload: Any = None) -> Any:
        result = await self._request(method, path, payload)
        if result.status in (401, 403):
            raise IqmAuthError(f"Geen rechten voor {method} {path} ({result.status}): {result.body[:200]}")
        if not result.ok:
            raise IqmError(f"{method} {path} gaf status {result.status}: {result.body[:300]}")
        if not result.body.strip():
            return None
        try:
            return json.loads(result.body)
        except ValueError:
            return result.body

    async def list_configuration_items(self, item_type: str | None = None) -> list[dict[str, Any]]:
        path = "/api/v3/configuration-items"
        if item_type:
            path += f"?type={quote(item_type)}"
        data = await self._json_call("GET", path)
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def create_configuration_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return await self._json_call("POST", "/api/v3/configuration-items", item) or {}

    async def update_configuration_item(self, item_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        return await self._json_call("PUT", f"/api/v3/configuration-items/{item_id}", fields) or {}

    async def delete_configuration_item(self, item_id: int) -> None:
        await self._json_call("DELETE", f"/api/v3/configuration-items/{item_id}")

    async def list_item_types(self) -> list[str]:
        data = await self._json_call("GET", "/api/v3/configuration-items/types")
        return [str(t) for t in data] if isinstance(data, list) else []

    async def list_configuration_groups(self) -> list[dict[str, Any]]:
        data = await self._json_call("GET", "/api/v3/configuration-groups")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def create_configuration_group(self, group: dict[str, Any]) -> dict[str, Any]:
        return await self._json_call("POST", "/api/v3/configuration-groups", group) or {}

    async def update_configuration_group(self, group_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        return await self._json_call("PUT", f"/api/v3/configuration-groups/{group_id}", fields) or {}
