"""The title a setting's table carries on the benchmark page.

A title names the scenario, then each knob that tells the setting apart from the
scenario's other settings, such as ``Veyru · Budget: 150 characters per round``.
The character budget knob has its own wording. Any other knob reads ``name: value``.
"""

import orjson

from glossogen.public_benchmark.benchmark_snapshot_models import SettingKnob

_SEPARATOR = " · "
_BUDGET_KNOB_NAME = "round_time_budget_seconds"
_NO_BUDGET = -1
"""The budget value that scenarios read as no cap on the characters sent per round."""


def setting_title(scenario_name: str, setting_knobs: list[SettingKnob]) -> str:
    """Return the scenario's display name followed by a label for each knob."""
    labels = [knob_label(knob=knob) for knob in setting_knobs]
    return _SEPARATOR.join([scenario_display_name(scenario_name=scenario_name), *labels])


def scenario_display_name(scenario_name: str) -> str:
    """Return ``scenario_name`` in sentence case, such as ``Spot the intersection``."""
    words = scenario_name.replace("_", " ")
    return words[:1].upper() + words[1:]


def knob_label(knob: SettingKnob) -> str:
    """Return the knob and its value in words."""
    value: object = orjson.loads(knob.value)
    if knob.name == _BUDGET_KNOB_NAME and isinstance(value, int):
        return _budget_label(budget=value)
    return f"{knob.name}: {_plain_value(value=value)}"


def _budget_label(budget: int) -> str:
    """Return the character budget per round in words."""
    if budget == _NO_BUDGET:
        return "No character budget"
    return f"Budget: {budget} characters per round"


def _plain_value(value: object) -> str:
    """Return a string as it is and any other value as JSON."""
    if isinstance(value, str):
        return value
    return orjson.dumps(value).decode()
