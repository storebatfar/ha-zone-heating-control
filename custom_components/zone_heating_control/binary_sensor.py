"""Per-zone problem and loop-open sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import ZoneHeatingConfigEntry
from .const import SENSOR_LOSS_AFTER
from .entity import ZoneEntity
from .system import SystemController
from .texts import async_texts
from .zone import ZoneController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZoneHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    system = entry.runtime_data
    for subentry_id, zone in system.zones.items():
        async_add_entities(
            [ZoneProblem(system, zone), ZoneLoopOpen(system, zone)],
            config_subentry_id=subentry_id,
        )


class ZoneProblem(ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "problem"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "problem")
        self._texts: dict[str, str] = {}

    async def async_added_to_hass(self) -> None:
        self._texts = await async_texts(self.hass, "exceptions")
        await super().async_added_to_hass()

    @property
    def is_on(self) -> bool:
        return bool(self.zone.problems)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        problems = self.zone.problems
        return {
            "reasons": sorted(problems),
            "relays": sorted({r for relays in problems.values() for r in relays}),
            "message": self._message(problems),
        }

    def _message(self, problems: dict[str, list[str]]) -> str | None:
        if not self._texts:
            return None
        if not problems:
            return self._texts["problem_none.message"]
        minutes = int(SENSOR_LOSS_AFTER.total_seconds() // 60)
        return " ".join(
            self._texts[self._text_key(reason, problems[reason])].format(
                relays=self._names(problems[reason]), minutes=minutes
            )
            for reason in sorted(problems)
        )

    @staticmethod
    def _text_key(reason: str, relays: list[str]) -> str:
        many = reason == "actuator" and len(relays) > 1
        return f"problem_{reason}{'_many' if many else ''}.message"

    def _names(self, entity_ids: list[str]) -> str:
        names = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            names.append(
                (state.attributes.get("friendly_name") if state else None) or entity_id
            )
        if len(names) < 2:
            return "".join(names)
        joiner = self._texts["problem_and.message"]
        return f"{', '.join(names[:-1])} {joiner} {names[-1]}"


class ZoneLoopOpen(ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OPENING
    _attr_translation_key = "loop_open"

    def __init__(self, system: SystemController, zone: ZoneController) -> None:
        super().__init__(system, zone, "loop_open")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, list(self.zone.relay_states()), self._relay_changed
            )
        )
        self.async_on_remove(self.system.add_listener(self.async_write_ha_state))

    @callback
    def _relay_changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        if self.system.watch_only:
            return False
        states = [s for s in self.zone.relay_states().values() if s != "unavailable"]
        if not states:
            return None
        return "open" in states

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        test_mode = self.system.watch_only
        return {
            "open_until": None if test_mode else self.zone.open_until,
            "next_opening": self.zone.next_opening,
            "relays": self.zone.relay_states(),
            "test_mode": test_mode,
        }
