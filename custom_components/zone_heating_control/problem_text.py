"""The plain-language problem message, shared by the Problem and Status sensors."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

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
    many = reason == "actuator" and len(relays) > 1
    return f"problem_{reason}{'_many' if many else ''}.message"


def _names(hass: HomeAssistant, texts: dict[str, str], entity_ids: list[str]) -> str:
    names = []
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        names.append(
            (state.attributes.get("friendly_name") if state else None) or entity_id
        )
    if len(names) < 2:
        return "".join(names)
    joiner = texts["problem_and.message"]
    return f"{', '.join(names[:-1])} {joiner} {names[-1]}"
