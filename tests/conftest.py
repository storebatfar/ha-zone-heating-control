"""Shared fixtures."""

from __future__ import annotations

from functools import partial

import pytest

from custom_components import zone_heating_control
from custom_components.zone_heating_control.system import SystemController

from .common import FakeShellyRpc, make_entry

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in every test."""
    return


@pytest.fixture
def rpcs():
    """FakeShellyRpc per MAC, handed to every SystemController built in the test."""
    return {}


@pytest.fixture
def make_system(hass, hass_storage, rpcs, monkeypatch):
    monkeypatch.setattr(
        zone_heating_control,
        "SystemController",
        partial(
            SystemController,
            rpc_factory=lambda output: rpcs.setdefault(output.mac, FakeShellyRpc()),
        ),
    )

    async def _make(zones, runtime=None, fresh=False, **data):
        data.setdefault("use_watchdog", False)
        entry = make_entry(hass, zones, **data)
        if not fresh:
            hass_storage[f"zone_heating_control.{entry.entry_id}"] = {
                "version": 1,
                "minor_version": 1,
                "key": f"zone_heating_control.{entry.entry_id}",
                "data": {"watch_only": False, **(runtime or {})},
            }
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry, entry.runtime_data

    return _make
