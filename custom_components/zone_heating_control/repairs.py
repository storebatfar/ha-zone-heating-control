"""Repairs: fix a Shelly's power-on state and auto timers after the user confirms."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant import data_entry_flow
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .device_check import find_bad_outputs, fix_outputs
from .shelly_rpc import ShellyRpcError

_LOGGER = logging.getLogger(__name__)


class ShellyOutputConfigFlow(ConfirmRepairFlow):
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> data_entry_flow.FlowResult:
        if user_input is None:
            return await super().async_step_confirm(user_input)

        entry = self.hass.config_entries.async_get_entry(self._data["entry_id"])
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_gone")
        mac: str = self._data["mac"]
        channels: list[int] = list(self._data["channels"])
        try:
            rpc = entry.runtime_data.rpc_for(mac)
            await fix_outputs(rpc, channels)
            still_bad = await find_bad_outputs(rpc, channels)
        except (KeyError, ShellyRpcError) as err:
            _LOGGER.warning("Could not fix outputs on Shelly %s: %s", mac, err)
            return self.async_abort(reason="fix_failed")
        if still_bad:
            return self.async_abort(reason="fix_failed")
        ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    return ShellyOutputConfigFlow(data or {})
