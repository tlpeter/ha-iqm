"""Gedeelde runtime-gegevens per IQ Messenger koppeling."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .api import IqmClient

if TYPE_CHECKING:
    from .coordinator import IqmPoller


@dataclass
class IqmData:
    client: IqmClient
    poller: IqmPoller | None = None
    version: dict[str, Any] = field(default_factory=dict)
