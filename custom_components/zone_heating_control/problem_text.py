"""The plain-language problem message, shared by the Problem and Status sensors."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import SENSOR_LOSS_AFTER


def problem_message(
    hass: HomeAssistant, texts: dict[str, str], problems: dict[str, list[str]]
) -> str | None:
    if not texts:
        return None
    if not problems:
        return texts["problem_none.message"]
    minutes = int(SENSOR_LOSS_AFTER.total_seconds() // 60)
    return " ".join(
        texts[_text_key(reason, problems[reason])].format(
            relays=_names(hass, texts, problems[reason]), minutes=minutes
        )
        for reason in sorted(problems)
    )


def _text_key(reason: str, relays: list[str]) -> str:
    many = reason in ("actuator", "relay_missing") and len(relays) > 1
    return f"problem_{reason}{'_many' if many else ''}.message"


def _names(hass: HomeAssistant, texts: dict[str, str], entity_ids: list[str]) -> str:
    names = [_name(hass, entity_id) for entity_id in entity_ids]
    if len(names) < 2:
        return "".join(names)
    joiner = texts["problem_and.message"]
    return f"{', '.join(names[:-1])} {joiner} {names[-1]}"


def _name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    if state and state.attributes.get("friendly_name"):
        return state.attributes["friendly_name"]
    entry = er.async_get(hass).async_get(entity_id)
    if entry and (entry.name or entry.original_name):
        return entry.name or entry.original_name
    return entity_id
