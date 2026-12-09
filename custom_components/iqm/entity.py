"""Gemeenschappelijke apparaatinfo."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN


def device_info(entry: ConfigEntry) -> DeviceInfo:
    data = entry.runtime_data
    version = data.version.get("application")
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="IQ Messenger",
        model="REST API v3",
        sw_version=version,
        configuration_url=data.client.base_url,
        entry_type=DeviceEntryType.SERVICE,
    )
