"""UI text: English source, identical en.json, Danish with the same keys."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "custom_components" / "zone_heating_control"
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _leaves(node: dict, prefix: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    found: dict[tuple[str, ...], str] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            found.update(_leaves(value, (*prefix, key)))
        else:
            found[(*prefix, key)] = value
    return found


def test_en_matches_strings_and_da_has_same_keys():
    strings = _load(PACKAGE / "strings.json")
    assert _load(PACKAGE / "translations" / "en.json") == strings

    en = _leaves(strings)
    da = _leaves(_load(PACKAGE / "translations" / "da.json"))
    assert set(da) == set(en)
    for path, text in da.items():
        assert isinstance(text, str) and text.strip(), path
        declared = set(PLACEHOLDER.findall(en[path]))
        assert set(PLACEHOLDER.findall(text)) == declared, path
        for source in (text, en[path]):
            assert "{" not in PLACEHOLDER.sub("", source), path
            assert "}" not in PLACEHOLDER.sub("", source), path


def test_danish_entity_names():
    entity = _load(PACKAGE / "translations" / "da.json")["entity"]
    assert entity["switch"]["heating_season"]["name"] == "Opvarmning"
    assert entity["switch"]["watch_only"]["name"] == "Testtilstand (styrer ikke relæer)"
    assert entity["switch"]["vacation"]["name"] == "Ferie"
    assert entity["number"]["vacation_target"]["name"] == "Ferietemperatur"
    assert entity["datetime"]["vacation_return"]["name"] == "Ferie slutter"
    assert entity["sensor"]["share"]["name"] == "Andel"
    assert entity["binary_sensor"]["problem"]["name"] == "Problem"
    assert entity["binary_sensor"]["loop_open"]["name"] == "Kreds åben"


def test_loop_open_sensor_name_is_plain_english():
    for name in ("strings.json", "translations/en.json"):
        sensors = _load(PACKAGE / name)["entity"]["binary_sensor"]
        assert sensors["loop_open"]["name"] == "Loop open"


def test_diagnostic_sensor_names_match_the_zone_form_labels():
    pairs = {
        "advanced": {
            "cycle_length": ("cycle_minutes",),
            "min_pulse": ("min_pulse_minutes",),
            "preheat_lead": ("preheat_minutes",),
        },
        "simple": {
            "hysteresis": ("hysteresis",),
            "preheat_lead": ("fine_tuning", "preheat_minutes"),
        },
    }
    for path in (PACKAGE / "strings.json", PACKAGE / "translations" / "da.json"):
        texts = _load(path)
        sensors = texts["entity"]["sensor"]
        steps = texts["config_subentries"]["zone"]["step"]
        for step, fields in pairs.items():
            for sensor, where in fields.items():
                labels = steps[step]
                if len(where) == 2:
                    labels = labels["sections"][where[0]]
                label = labels["data"][where[-1]].split(" (")[0]
                assert sensors[sensor]["name"] == label, (path.name, step, sensor)
        tuning = steps["simple"]["sections"]["fine_tuning"]["data"]
        stem, off_word = tuning["shortest_on_off"].split(" (")[0].split("/")
        on_name = stem
        off_name = f"{stem.rsplit(' ', 1)[0]} {off_word}"
        assert sensors["min_on_time"]["name"] == on_name, path.name
        assert sensors["min_off_time"]["name"] == off_name, path.name


def test_active_interval_hold_state_is_a_plain_word():
    en = _load(PACKAGE / "strings.json")["entity"]["sensor"]["active_interval"]
    da = _load(PACKAGE / "translations" / "da.json")["entity"]["sensor"]
    assert en["state"]["hold"] == "Temporary"
    assert da["active_interval"]["state"]["hold"] == "Midlertidig"


def test_control_mode_sensor_states_match_the_setup_choices():
    for path in (PACKAGE / "strings.json", PACKAGE / "translations" / "da.json"):
        texts = _load(path)
        states = texts["entity"]["sensor"]["control_mode"]["state"]
        assert states == texts["selector"]["default_control_mode"]["options"], path


FLOW_KEYS = {"flow_title", "step", "error", "abort", "progress", "create_entry"}
SUBENTRY_KEYS = FLOW_KEYS | {"entry_type", "initiate_flow"}
STEP_KEYS = {
    "title",
    "description",
    "data",
    "data_description",
    "menu_options",
    "menu_option_descriptions",
    "submit",
    "sections",
}
SECTION_KEYS = {"name", "description", "data", "data_description"}
TOP_LEVEL_KEYS = {
    "title",
    "config",
    "config_subentries",
    "options",
    "selector",
    "entity",
    "entity_component",
    "device",
    "device_automation",
    "exceptions",
    "issues",
    "services",
    "state_attributes",
    "system_health",
}


def _check_flow(flow: dict, allowed: set[str], where: str) -> None:
    assert set(flow) <= allowed, (where, set(flow) - allowed)
    for step_id, step in flow.get("step", {}).items():
        assert set(step) <= STEP_KEYS, (where, step_id, set(step) - STEP_KEYS)
        for name, sec in step.get("sections", {}).items():
            assert set(sec) <= SECTION_KEYS, (where, step_id, name)


def test_translation_files_only_use_keys_hassfest_allows():
    for path in (
        PACKAGE / "strings.json",
        PACKAGE / "translations" / "en.json",
        PACKAGE / "translations" / "da.json",
    ):
        texts = _load(path)
        assert set(texts) <= TOP_LEVEL_KEYS, (path.name, set(texts) - TOP_LEVEL_KEYS)
        _check_flow(texts["config"], FLOW_KEYS, f"{path.name}:config")
        _check_flow(texts["options"], FLOW_KEYS, f"{path.name}:options")
        for kind, flow in texts["config_subentries"].items():
            _check_flow(flow, SUBENTRY_KEYS, f"{path.name}:config_subentries.{kind}")
        for key, exception in texts.get("exceptions", {}).items():
            assert set(exception) == {"message"}, (path.name, key)
        for key, issue in texts["issues"].items():
            _check_issue(issue, f"{path.name}:issues.{key}")


def _check_issue(issue: dict, where: str) -> None:
    assert set(issue) <= {"title", "description", "fix_flow"}, where
    assert "title" in issue, where
    assert not ("description" in issue and "fix_flow" in issue), where


def test_issue_guard_rejects_what_hassfest_rejects():
    _check_issue({"title": "t", "description": "d"}, "plain")
    _check_issue({"title": "t", "fix_flow": {}}, "fixable")
    for bad in (
        {"description": "d"},
        {"title": "t", "description": "d", "fix_flow": {}},
        {"title": "t", "extra": "x"},
    ):
        with pytest.raises(AssertionError):
            _check_issue(bad, "bad")


def test_no_user_facing_text_says_watch_only():
    for name in ("strings.json", "translations/en.json", "translations/da.json"):
        text = (PACKAGE / name).read_text().lower()
        for phrase in ("watch-only", "watch only", "kun overvågning"):
            assert phrase not in text, (name, phrase)


def test_setup_safety_step_explains_test_mode():
    for name, phrase in (
        ("strings.json", "starts in test mode"),
        ("translations/en.json", "starts in test mode"),
        ("translations/da.json", "starter i testtilstand"),
    ):
        step = _load(PACKAGE / name)["config"]["step"]["safety"]
        assert phrase in step["description"], name


def test_next_change_names():
    expected = {
        "strings.json": ("Next change", "Next change (time)", "Status"),
        "translations/en.json": ("Next change", "Next change (time)", "Status"),
        "translations/da.json": ("Næste skift", "Næste skift (tidspunkt)", "Status"),
    }
    for name, (text, timestamp, status) in expected.items():
        sensors = _load(PACKAGE / name)["entity"]["sensor"]
        assert sensors["schedule_text"]["name"] == text, name
        assert sensors["next_change"]["name"] == timestamp, name
        assert sensors["status_text"]["name"] == status, name
