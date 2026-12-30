"""Relay drivers: plain HA switch services, or a Shelly with an on-device timer."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Mapping

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import ACTUATOR_NO
from .shelly_discovery import ShellyOutput
from .shelly_rpc import RpcCaller, ShellyRpcError

_LOGGER = logging.getLogger(__name__)


def open_on_for(actuator_type: str, hydronic: bool) -> bool:
    return not (hydronic and actuator_type == ACTUATOR_NO)


async def async_close_relays(hass: HomeAssistant, relays: Mapping[str, bool]) -> None:
    for entity_id, open_on in relays.items():
        try:
            await GenericRelay(hass, entity_id, open_on).close()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not close %s: %s", entity_id, err)


class Relay(ABC):
    is_shelly: bool = False

    def __init__(self, hass: HomeAssistant, entity_id: str, open_on: bool) -> None:
        self._hass = hass
        self.entity_id = entity_id
        self.open_on = open_on

    @abstractmethod
    async def open_for(self, seconds: int) -> None:
        """Open the valve; the Shelly variant also schedules the close itself."""

    @abstractmethod
    async def close(self) -> None:
        """Close the valve."""

    def state(self) -> str | None:
        current = self._hass.states.get(self.entity_id)
        if current is None or current.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return current.state

    def exists(self) -> bool:
        return (
            self._hass.states.get(self.entity_id) is not None
            or er.async_get(self._hass).async_get(self.entity_id) is not None
        )

    async def _set_switch(self, on: bool) -> None:
        await self._hass.services.async_call(
            "switch",
            "turn_on" if on else "turn_off",
            {"entity_id": self.entity_id},
            blocking=True,
        )


class GenericRelay(Relay):
    async def open_for(self, seconds: int) -> None:
        await self._set_switch(self.open_on)

    async def close(self) -> None:
        await self._set_switch(not self.open_on)


class ShellyRelay(Relay):
    is_shelly = True

    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str,
        open_on: bool,
        output: ShellyOutput,
        rpc: RpcCaller,
    ) -> None:
        super().__init__(hass, entity_id, open_on)
        self._output = output
        self._rpc = rpc
        self._warned = False

    async def open_for(self, seconds: int) -> None:
        await self._switch_set(
            {"on": self.open_on, "toggle_after": seconds}, self.open_on
        )

    async def close(self) -> None:
        await self._switch_set({"on": not self.open_on}, not self.open_on)

    async def _switch_set(self, params: dict, fallback_on: bool) -> None:
        try:
            await self._rpc.call("Switch.Set", {"id": self._output.channel, **params})
        except ShellyRpcError as err:
            if not self._warned:
                self._warned = True
                _LOGGER.warning(
                    "Shelly RPC to %s failed (%s); using the switch service instead",
                    self.entity_id,
                    err,
                )
            await self._set_switch(fallback_on)
            return
        self._warned = False
