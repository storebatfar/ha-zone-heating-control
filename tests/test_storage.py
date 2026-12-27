from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.zone_heating_control.const import (
    DEFAULT_TARGET,
    DEFAULT_VACATION_TARGET,
    DOMAIN,
)
from custom_components.zone_heating_control.storage import (
    RuntimeStore,
    SystemRuntime,
    ZoneRuntime,
)

NOW = dt_util.utcnow().replace(microsecond=0)


async def flush_store(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_fresh_install_defaults(hass: HomeAssistant):
    rt = await RuntimeStore(hass, "e1").load()
    assert rt == SystemRuntime()
    assert rt.watch_only is True and rt.season_on is True and rt.vacation_on is False
    assert rt.vacation_target == DEFAULT_VACATION_TARGET
    assert ZoneRuntime().target == DEFAULT_TARGET


async def test_store_round_trip(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    store = RuntimeStore(hass, "e1")
    rt = await store.load()
    rt.season_on = False
    rt.watch_only = False
    rt.vacation_on = True
    rt.vacation_target = 10.5
    rt.zones["z1"] = ZoneRuntime(
        target=22.5, hvac_on=False, integral=31.0, integral_at=NOW
    )
    rt.vacation_return = NOW + timedelta(days=3)
    store.schedule_save(rt)
    await flush_store(hass, freezer)

    again = await RuntimeStore(hass, "e1").load()
    assert again == rt
    assert again.zones["z1"].integral_at.tzinfo is not None
    assert again.vacation_return == rt.vacation_return


async def test_save_is_debounced_until_the_delay(
    hass: HomeAssistant, hass_storage: dict, freezer: FrozenDateTimeFactory
):
    store = RuntimeStore(hass, "e1")
    store.schedule_save(SystemRuntime(vacation_on=True))
    assert f"{DOMAIN}.e1" not in hass_storage
    await flush_store(hass, freezer)
    assert hass_storage[f"{DOMAIN}.e1"]["data"]["vacation_on"] is True


async def test_unknown_keys_are_ignored_on_load(
    hass: HomeAssistant, hass_storage: dict
):
    hass_storage[f"{DOMAIN}.e1"] = {
        "version": 1,
        "key": f"{DOMAIN}.e1",
        "data": {
            "season_on": False,
            "from_the_future": 1,
            "zones": {
                "z1": {"target": 19.0, "hvac_on": False, "future_field": "x"},
            },
        },
    }
    rt = await RuntimeStore(hass, "e1").load()
    assert rt.season_on is False and rt.watch_only is True
    assert rt.zones["z1"] == ZoneRuntime(target=19.0, hvac_on=False)


async def test_invalid_values_fall_back_to_defaults(
    hass: HomeAssistant, hass_storage: dict
):
    hass_storage[f"{DOMAIN}.e1"] = {
        "version": 1,
        "key": f"{DOMAIN}.e1",
        "data": {
            "watch_only": "yes",
            "vacation_target": "cold",
            "vacation_return": "not a date",
            "zones": {
                "z1": {"target": None, "integral_at": "2026-01-01T10:00:00"},
                "z2": "garbage",
            },
        },
    }
    rt = await RuntimeStore(hass, "e1").load()
    assert rt.watch_only is True
    assert rt.vacation_target == DEFAULT_VACATION_TARGET
    assert rt.vacation_return is None
    assert rt.zones == {"z1": ZoneRuntime()}


async def test_remove_deletes_the_file(
    hass: HomeAssistant, hass_storage: dict, freezer: FrozenDateTimeFactory
):
    store = RuntimeStore(hass, "e1")
    store.schedule_save(SystemRuntime())
    await flush_store(hass, freezer)
    assert f"{DOMAIN}.e1" in hass_storage
    await store.remove()
    assert f"{DOMAIN}.e1" not in hass_storage


def test_watchdog_macs_load_tolerantly():
    assert SystemRuntime.from_dict({}).watchdog_macs == set()
    assert SystemRuntime.from_dict({"watchdog_installed": True}).watchdog_macs == set()
    assert SystemRuntime.from_dict({"watchdog_macs": None}).watchdog_macs == set()
    assert SystemRuntime.from_dict({"watchdog_macs": "A"}).watchdog_macs == set()
    assert SystemRuntime.from_dict({"watchdog_macs": ["A", 3]}).watchdog_macs == {"A"}
    assert SystemRuntime(watchdog_macs={"B", "A"}).to_dict()["watchdog_macs"] == [
        "A",
        "B",
    ]


def test_managed_relays_load_tolerantly():
    assert SystemRuntime.from_dict({}).managed_relays == {}
    assert SystemRuntime.from_dict({"managed_relays": None}).managed_relays == {}
    assert (
        SystemRuntime.from_dict({"managed_relays": ["switch.a"]}).managed_relays == {}
    )
    assert SystemRuntime.from_dict(
        {"managed_relays": {"switch.a": False, "switch.b": "yes", 3: True}}
    ).managed_relays == {"switch.a": False}
    assert SystemRuntime(managed_relays={"switch.a": True}).to_dict()[
        "managed_relays"
    ] == {"switch.a": True}


def test_hold_round_trip():
    zone = ZoneRuntime(target=20.0, hold_temp=22.5, hold_until=NOW + timedelta(hours=2))
    data = zone.to_dict()
    assert data["hold_temp"] == 22.5
    assert data["hold_until"] == (NOW + timedelta(hours=2)).isoformat()
    assert ZoneRuntime.from_dict(data) == zone


async def test_old_store_without_hold_loads(hass: HomeAssistant, hass_storage: dict):
    hass_storage[f"{DOMAIN}.e1"] = {
        "version": 1,
        "key": f"{DOMAIN}.e1",
        "data": {
            "zones": {
                "z1": {"target": 19.0, "hvac_on": True},
                "z2": {"hold_temp": "warm", "hold_until": "2026-01-01T10:00:00"},
                "z3": {"hold_temp": True, "hold_until": 12345},
            },
        },
    }
    rt = await RuntimeStore(hass, "e1").load()
    assert rt.zones["z1"].hold_temp is None
    assert rt.zones["z1"].hold_until is None
    assert rt.zones["z2"].hold_temp is None
    assert rt.zones["z2"].hold_until is None
    assert rt.zones["z3"].hold_temp is None
    assert rt.zones["z3"].hold_until is None
