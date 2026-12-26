"""Check that managed Shelly outputs come back off after a power cut, with no auto timers."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .shelly_rpc import RpcCaller

_LOGGER = logging.getLogger(__name__)

SAFE_CONFIG = {"initial_state": "off", "auto_on": False, "auto_off": False}


def issue_id(mac: str) -> str:
    return f"shelly_output_config_{mac}"


async def find_bad_outputs(rpc: RpcCaller, channels: Iterable[int]) -> list[int]:
    bad: list[int] = []
    for channel in channels:
        config = await rpc.call("Switch.GetConfig", {"id": channel})
        if (
            config.get("initial_state") != "off"
            or config.get("auto_on")
            or config.get("auto_off")
        ):
            bad.append(channel)
    return bad


async def fix_outputs(rpc: RpcCaller, channels: Iterable[int]) -> None:
    for channel in channels:
        await rpc.call("Switch.SetConfig", {"id": channel, "config": dict(SAFE_CONFIG)})


def sync_issue(
    hass: HomeAssistant, entry_id: str, mac: str, host: str, bad: list[int]
) -> None:
    if not bad:
        ir.async_delete_issue(hass, DOMAIN, issue_id(mac))
        return
    channels = ", ".join(str(channel) for channel in bad)
    _LOGGER.warning(
        "Shelly %s has unsafe power-on or auto timer settings on outputs %s",
        host,
        channels,
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(mac),
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="shelly_output_config",
        translation_placeholders={"device": host, "channels": channels},
        data={"entry_id": entry_id, "mac": mac, "channels": bad},
    )
