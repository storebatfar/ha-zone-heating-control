"""Manifest, HACS metadata and preset sanity."""

from __future__ import annotations

import json
import re
from pathlib import Path

from custom_components.zone_heating_control.const import DOMAIN, PRESETS


def test_manifest_matches_hacs_and_domain():
    manifest = json.loads(
        Path("custom_components/zone_heating_control/manifest.json").read_text()
    )
    assert manifest["domain"] == DOMAIN == "zone_heating_control"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []
    assert manifest["iot_class"] == "calculated"
    assert manifest["version"] == "2026.12.4"
    assert re.fullmatch(r"20\d\d\.\d{1,2}\.\d+", manifest["version"])
    assert json.loads(Path("hacs.json").read_text())["homeassistant"] == "2026.2.0"


def test_every_preset_has_a_pulse_shorter_than_half_its_cycle():
    for name, p in PRESETS.items():
        assert p.min_pulse_min * 2 < p.cycle_min, name


def test_every_preset_has_a_hysteresis():
    assert {n: p.hysteresis for n, p in PRESETS.items()} == {
        "floor_concrete": 0.5,
        "floor_light": 0.5,
        "radiator": 0.5,
        "electric": 0.5,
    }
