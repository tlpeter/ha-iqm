"""Gedeelde runtime-gegevens per IQ Messenger koppeling."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .api import IqmClient

if TYPE_CHECKING:
    from .coordinator import IqmPoller, IqmServicesCoordinator
    from .tracker import OpenAlarms
    from .subscription import IqmSubscription


@dataclass
class IqmData:
    client: IqmClient
    poller: IqmPoller | None = None
    subscription: IqmSubscription | None = None
    tracker: OpenAlarms | None = None
    services: IqmServicesCoordinator | None = None
    receive_requests: bool = False
    receive_responses: bool = False
    version: dict[str, Any] = field(default_factory=dict)
    item_types: list[str] = field(default_factory=list)
