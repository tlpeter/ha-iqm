"""Beheer van configuration items en groepen in IQ Messenger vanuit Home Assistant.

Acties:
- iqm.create_configuration_item   item aanmaken (eventueel afgeleid van een HA-entity) en in een groep zetten
- iqm.update_configuration_item   naam, locatie, dialback of code wijzigen
- iqm.delete_configuration_item   item verwijderen
- iqm.add_to_group / iqm.remove_from_group
- iqm.list_configuration_items    lijst opvragen (antwoord)
"""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import IqmClient, IqmError
from .const import ATTR_CONFIG_ENTRY_ID, DOMAIN
from .sending import resolve_entry

DEFAULT_ITEM_TYPE = "REST_API_DEVICE_CODE"

ATTR_ENTITY_ID = "entity_id"
ATTR_CODE = "code"
ATTR_CODES = "codes"
ATTR_ID = "id"
ATTR_NAME = "name"
ATTR_ITEM_TYPE = "type"
ATTR_SERVICE_ID = "integration_service_id"
ATTR_LOCATION_ID = "location_id"
ATTR_DIALBACK = "dialback"
ATTR_GROUP = "group"
ATTR_NEW_CODE = "new_code"

_BASE = {vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}

CREATE_SCHEMA = vol.Schema(
    {
        **_BASE,
        vol.Optional(ATTR_ENTITY_ID): cv.entity_id,
        vol.Optional(ATTR_CODE): cv.string,
        vol.Optional(ATTR_NAME): cv.string,
        vol.Optional(ATTR_ITEM_TYPE, default=DEFAULT_ITEM_TYPE): cv.string,
        vol.Optional(ATTR_SERVICE_ID): vol.Coerce(int),
        vol.Optional(ATTR_LOCATION_ID): vol.Coerce(int),
        vol.Optional(ATTR_DIALBACK): cv.string,
        vol.Optional(ATTR_GROUP): cv.string,
    }
)
ITEM_REF = {
    vol.Optional(ATTR_CODE): cv.string,
    vol.Optional(ATTR_ID): vol.Coerce(int),
    vol.Optional(ATTR_ITEM_TYPE): cv.string,
}
UPDATE_SCHEMA = vol.Schema(
    {
        **_BASE,
        **ITEM_REF,
        vol.Optional(ATTR_NEW_CODE): cv.string,
        vol.Optional(ATTR_NAME): cv.string,
        vol.Optional(ATTR_LOCATION_ID): vol.Coerce(int),
        vol.Optional(ATTR_DIALBACK): cv.string,
    }
)
DELETE_SCHEMA = vol.Schema({**_BASE, **ITEM_REF})
GROUP_SCHEMA = vol.Schema(
    {
        **_BASE,
        vol.Required(ATTR_GROUP): cv.string,
        vol.Required(ATTR_CODES): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_ITEM_TYPE): cv.string,
    }
)
LIST_SCHEMA = vol.Schema({**_BASE, vol.Optional(ATTR_ITEM_TYPE): cv.string})


def code_from_entity(entity_id: str) -> str:
    """binary_sensor.brievenbus_voordeur → HA-BRIEVENBUS-VOORDEUR"""
    object_id = entity_id.split(".", 1)[1]
    return "HA-" + re.sub(r"[^A-Z0-9]+", "-", object_id.upper()).strip("-")


async def _find_item(
    client: IqmClient, *, code: str | None, item_id: int | None, item_type: str | None
) -> dict[str, Any]:
    if code is None and item_id is None:
        raise ServiceValidationError("Geef een code of id op")
    items = await client.list_configuration_items(item_type)
    if item_id is not None:
        found = [i for i in items if i.get("id") == item_id]
    else:
        found = [i for i in items if str(i.get("code", "")).lower() == code.lower()]
    if not found:
        raise ServiceValidationError(f"Configuration item {code or item_id} niet gevonden")
    if len(found) > 1:
        types = ", ".join(sorted({str(i.get("type")) for i in found}))
        raise ServiceValidationError(
            f"Code {code} bestaat bij meerdere types ({types}); geef type op"
        )
    return found[0]


async def _resolve_service_id(client: IqmClient, item_type: str, given: int | None) -> int:
    """Welke integratieservice hoort bij een nieuw item?

    1. opgegeven id; 2. de service van bestaande items van hetzelfde type (zoals de IQM API Tool);
    3. de enige REST API-service.
    """
    if given is not None:
        return given
    items = await client.list_configuration_items(item_type)
    ids = {i["integrationServiceId"] for i in items if i.get("integrationServiceId") is not None}
    if len(ids) == 1:
        return int(next(iter(ids)))
    services = await client.get_integration_services()
    rest = [s for s in services if "REST" in str(s.get("type", "")).upper()]
    if len(rest) == 1 and rest[0].get("id") is not None:
        return int(rest[0]["id"])
    options = ", ".join(f"{s.get('id')} ({s.get('name')})" for s in (rest or services))
    raise ServiceValidationError(
        f"Kan de integratieservice niet bepalen; geef integration_service_id op. Mogelijk: {options}"
    )


async def _check_type(hass: HomeAssistant, call: ServiceCall, client: IqmClient, item_type: str) -> None:
    """Controleer het type tegen de gelicentieerde types van dit IQM-systeem."""
    entry = resolve_entry(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    try:
        types = await client.list_item_types()
    except IqmError:
        return  # niet op te vragen: laat IQM zelf beslissen
    entry.runtime_data.item_types = types
    if types and item_type not in types:
        raise ServiceValidationError(
            f"Type {item_type} heeft geen licentie op dit IQ Messenger systeem. Mogelijk: {', '.join(sorted(types))}"
        )


async def _find_group(client: IqmClient, group: str) -> dict[str, Any] | None:
    groups = await client.list_configuration_groups()
    for g in groups:
        if str(g.get("id")) == group or str(g.get("name", "")).lower() == group.lower():
            return g
    return None


def _group_item_ids(group: dict[str, Any]) -> set[int]:
    ids = group.get("configurationItemIds")
    if isinstance(ids, list):
        return {int(i) for i in ids}
    return {int(i["id"]) for i in group.get("configurationItems") or [] if i.get("id") is not None}


async def _set_group_items(client: IqmClient, group: dict[str, Any], ids: set[int]) -> dict[str, Any]:
    # PUT vervangt de hele lijst: stuur altijd de volledige set mee, plus naam en omschrijving.
    return await client.update_configuration_group(
        int(group["id"]),
        {
            "name": group.get("name"),
            "description": group.get("description") or "",
            "configurationItemIds": sorted(ids),
        },
    )


def async_register_management_services(hass: HomeAssistant) -> None:
    def client_for(call: ServiceCall) -> IqmClient:
        return resolve_entry(hass, call.data.get(ATTR_CONFIG_ENTRY_ID)).runtime_data.client

    async def guard(coro):
        try:
            return await coro
        except IqmError as err:
            raise HomeAssistantError(str(err)) from err

    async def create_item(call: ServiceCall) -> ServiceResponse:
        client = client_for(call)
        entity_id = call.data.get(ATTR_ENTITY_ID)
        code = call.data.get(ATTR_CODE) or (code_from_entity(entity_id) if entity_id else None)
        name = call.data.get(ATTR_NAME)
        if not name and entity_id:
            state = hass.states.get(entity_id)
            name = (state and state.attributes.get("friendly_name")) or entity_id
        if not code or not name:
            raise ServiceValidationError("Geef code en naam op, of een entity_id om ze af te leiden")
        item_type = call.data[ATTR_ITEM_TYPE]

        async def run() -> dict[str, Any]:
            await _check_type(hass, call, client, item_type)
            existing = [
                i
                for i in await client.list_configuration_items(item_type)
                if str(i.get("code", "")).lower() == code.lower()
            ]
            if existing:
                raise ServiceValidationError(
                    f"Configuration item {code} ({item_type}) bestaat al (id {existing[0].get('id')})"
                )
            item = {
                "code": code,
                "name": name,
                "type": item_type,
                "integrationServiceId": await _resolve_service_id(
                    client, item_type, call.data.get(ATTR_SERVICE_ID)
                ),
            }
            if ATTR_LOCATION_ID in call.data:
                item["locationId"] = call.data[ATTR_LOCATION_ID]
            if ATTR_DIALBACK in call.data:
                item["dialback"] = call.data[ATTR_DIALBACK]
            created = await client.create_configuration_item(item)
            result: dict[str, Any] = {"item": created}

            group_name = call.data.get(ATTR_GROUP)
            if group_name and created.get("id") is not None:
                group = await _find_group(client, group_name)
                if group is None:
                    result["group"] = await client.create_configuration_group(
                        {
                            "name": group_name,
                            "description": "Aangemaakt door Home Assistant",
                            "type": "COMMON",
                            "configurationItemType": item_type,
                            "configurationItemIds": [created["id"]],
                        }
                    )
                else:
                    result["group"] = await _set_group_items(
                        client, group, _group_item_ids(group) | {int(created["id"])}
                    )
            return result

        result = await guard(run())
        return result if call.return_response else None

    async def update_item(call: ServiceCall) -> ServiceResponse:
        client = client_for(call)

        async def run() -> dict[str, Any]:
            item = await _find_item(
                client,
                code=call.data.get(ATTR_CODE),
                item_id=call.data.get(ATTR_ID),
                item_type=call.data.get(ATTR_ITEM_TYPE),
            )
            # Bestaande waarden meesturen, zodat niets onbedoeld leeg wordt.
            fields = {
                "code": call.data.get(ATTR_NEW_CODE, item.get("code")),
                "name": call.data.get(ATTR_NAME, item.get("name")),
                "locationId": call.data.get(ATTR_LOCATION_ID, item.get("locationId")),
                "dialback": call.data.get(ATTR_DIALBACK, item.get("dialback")),
                "dtmfCode": item.get("dtmfCode"),
            }
            return await client.update_configuration_item(int(item["id"]), fields)

        result = await guard(run())
        return {"item": result} if call.return_response else None

    async def delete_item(call: ServiceCall) -> None:
        client = client_for(call)

        async def run() -> None:
            item = await _find_item(
                client,
                code=call.data.get(ATTR_CODE),
                item_id=call.data.get(ATTR_ID),
                item_type=call.data.get(ATTR_ITEM_TYPE),
            )
            await client.delete_configuration_item(int(item["id"]))

        await guard(run())

    async def change_group(call: ServiceCall, add: bool) -> ServiceResponse:
        client = client_for(call)

        async def run() -> dict[str, Any]:
            group = await _find_group(client, call.data[ATTR_GROUP])
            if group is None:
                raise ServiceValidationError(f"Groep {call.data[ATTR_GROUP]} niet gevonden")
            ids = _group_item_ids(group)
            for code in call.data[ATTR_CODES]:
                item = await _find_item(
                    client, code=code, item_id=None, item_type=call.data.get(ATTR_ITEM_TYPE)
                )
                if add:
                    ids.add(int(item["id"]))
                else:
                    ids.discard(int(item["id"]))
            return await _set_group_items(client, group, ids)

        result = await guard(run())
        return {"group": result} if call.return_response else None

    async def add_to_group(call: ServiceCall) -> ServiceResponse:
        return await change_group(call, True)

    async def remove_from_group(call: ServiceCall) -> ServiceResponse:
        return await change_group(call, False)

    async def list_items(call: ServiceCall) -> ServiceResponse:
        client = client_for(call)
        items = await guard(client.list_configuration_items(call.data.get(ATTR_ITEM_TYPE)))
        return {"items": items}

    hass.services.async_register(
        DOMAIN, "create_configuration_item", create_item, CREATE_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, "update_configuration_item", update_item, UPDATE_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "delete_configuration_item", delete_item, DELETE_SCHEMA)
    hass.services.async_register(DOMAIN, "add_to_group", add_to_group, GROUP_SCHEMA, SupportsResponse.OPTIONAL)
    hass.services.async_register(
        DOMAIN, "remove_from_group", remove_from_group, GROUP_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, "list_configuration_items", list_items, LIST_SCHEMA, SupportsResponse.ONLY
    )
