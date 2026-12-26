"""Install and feed the watchdog script that keeps loops partly open if HA goes silent."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .shelly_rpc import ShellyRpc, ShellyRpcError

_LOGGER = logging.getLogger(__name__)

WATCHDOG_NAME = "zhc_watchdog"
KVS_KEY = "zhc_cfg"
CODE_CHUNK = 1024
_CODE_PATH = Path(__file__).parent / "watchdog.js"
_code: str | None = None


@dataclass(frozen=True)
class WatchdogOutput:
    id: int
    on: bool
    cycle: int


@dataclass(frozen=True)
class WatchdogConfig:
    outputs: tuple[WatchdogOutput, ...]
    share: int
    timeout_s: int
    stand_down: bool

    def to_json(self) -> str:
        return json.dumps(
            {
                "outputs": [
                    {"id": o.id, "on": o.on, "cycle": o.cycle} for o in self.outputs
                ],
                "share": self.share,
                "timeout_s": self.timeout_s,
                "stand_down": self.stand_down,
            },
            separators=(",", ":"),
        )


async def _async_code(hass: HomeAssistant) -> str:
    global _code
    if _code is None:
        _code = await hass.async_add_executor_job(_CODE_PATH.read_text, "utf-8")
    return _code


def issue_id(mac: str) -> str:
    return f"watchdog_failed_{mac}"


class WatchdogManager:
    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        rpc_for: Callable[[str], ShellyRpc],
    ) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._rpc_for = rpc_for
        self._script_ids: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def async_ensure(self, mac: str, config: WatchdogConfig) -> bool:
        async with self._lock(mac):
            try:
                await self._async_install(mac, config)
            except ShellyRpcError as err:
                _LOGGER.warning("Watchdog script on Shelly %s failed: %s", mac, err)
                ir.async_create_issue(
                    self._hass,
                    DOMAIN,
                    issue_id(mac),
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="watchdog_failed",
                    translation_placeholders={"error": str(err)},
                )
                return False
        ir.async_delete_issue(self._hass, DOMAIN, issue_id(mac))
        return True

    async def async_heartbeat(self) -> None:
        for mac, script_id in list(self._script_ids.items()):
            try:
                await self._rpc_for(mac).call(
                    "Script.Eval", {"id": script_id, "code": "zhcBeat()"}
                )
            except ShellyRpcError as err:
                _LOGGER.debug("Watchdog heartbeat to Shelly %s failed: %s", mac, err)

    async def async_installed(self, mac: str) -> bool | None:
        try:
            return await self._async_find(self._rpc_for(mac)) is not None
        except ShellyRpcError as err:
            _LOGGER.debug("Could not list scripts on Shelly %s: %s", mac, err)
            return None

    async def async_remove(self, mac: str) -> bool:
        """Return True once the device is known to have no watchdog script."""
        async with self._lock(mac):
            self._script_ids.pop(mac, None)
            try:
                rpc = self._rpc_for(mac)
                script = await self._async_find(rpc)
            except ShellyRpcError as err:
                _LOGGER.debug("Could not list scripts on Shelly %s: %s", mac, err)
                return False
            if script is None:
                ir.async_delete_issue(self._hass, DOMAIN, issue_id(mac))
                return True
            deleted = True
            for method, params in (
                ("Script.Stop", {"id": script["id"]}),
                ("Script.Delete", {"id": script["id"]}),
                ("KVS.Delete", {"key": KVS_KEY}),
            ):
                try:
                    await rpc.call(method, params)
                except ShellyRpcError as err:
                    _LOGGER.debug("%s on Shelly %s failed: %s", method, mac, err)
                    if method == "Script.Delete":
                        deleted = False
        ir.async_delete_issue(self._hass, DOMAIN, issue_id(mac))
        return deleted

    def _lock(self, mac: str) -> asyncio.Lock:
        return self._locks.setdefault(mac, asyncio.Lock())

    async def _async_find(self, rpc: ShellyRpc) -> dict[str, Any] | None:
        listing = await rpc.call("Script.List")
        for script in listing.get("scripts", []):
            if script.get("name") == WATCHDOG_NAME:
                return script
        return None

    async def _async_install(self, mac: str, config: WatchdogConfig) -> None:
        rpc = self._rpc_for(mac)
        code = await _async_code(self._hass)
        script = await self._async_find(rpc)
        if script is None:
            created = await rpc.call("Script.Create", {"name": WATCHDOG_NAME})
            script = {"id": created["id"], "running": False}
        script_id = script["id"]
        self._script_ids[mac] = script_id
        running = bool(script.get("running"))

        if await self._async_read_code(rpc, script_id) != code:
            with contextlib.suppress(ShellyRpcError):
                await rpc.call("Script.Stop", {"id": script_id})
            running = False
            for offset in range(0, len(code), CODE_CHUNK):
                await rpc.call(
                    "Script.PutCode",
                    {
                        "id": script_id,
                        "code": code[offset : offset + CODE_CHUNK],
                        "append": offset > 0,
                    },
                )

        await rpc.call(
            "Script.SetConfig", {"id": script_id, "config": {"enable": True}}
        )
        await rpc.call("KVS.Set", {"key": KVS_KEY, "value": config.to_json()})
        if running:
            await rpc.call("Script.Eval", {"id": script_id, "code": "zhcReload()"})
        else:
            await rpc.call("Script.Start", {"id": script_id})

    async def _async_read_code(self, rpc: ShellyRpc, script_id: int) -> str:
        parts: list[str] = []
        offset = 0
        while True:
            page = await rpc.call("Script.GetCode", {"id": script_id, "offset": offset})
            data = page.get("data", "")
            parts.append(data)
            offset += len(data)
            if not page.get("left") or not data:
                return "".join(parts)
