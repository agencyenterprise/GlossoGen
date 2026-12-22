"""Rebuild a run's scenario from the config the run recorded.

The config of a run older than the scenario's current knobs is missing whatever
knobs were added since, and validation rejects it. The recorded config is tried
first, then that config backfilled from each preset the scenario ships, until one
rebuilds. ``knobs_default`` is tried before the other presets, since a knob added
later keeps there the value runs had before it existed. Only keys the run is
missing are filled, so its own values always win. Each filled knob is logged with
the preset its value came from.

Every preset is tried rather than the first because a backfill can produce a
combination a cross-field validator rejects (a run's own `yard_slot_count` merged
with a preset's `batch_size_values` in `container_yard_stacking`, for instance).
Another preset may still fit.
"""

import logging
from collections.abc import Iterator
from typing import Any, Generic, NamedTuple, TypeVar

from glossogen.scenario_contract.loader import find_scenario_class
from glossogen.scenario_contract.protocol import SimulationScenario

logger = logging.getLogger(__name__)

ScenarioT = TypeVar("ScenarioT", bound=SimulationScenario)

DEFAULT_PRESET = "knobs_default"
"""The preset a scenario's baseline runs use, tried first when filling a missing knob."""


class CandidateConfig(NamedTuple):
    """One config to try rebuilding from, and the preset that filled it, or None for none."""

    preset_name: str | None
    config: dict[str, Any]


class FilledScenario(NamedTuple, Generic[ScenarioT]):
    """A scenario, and the config it was built from once a preset filled any missing knob."""

    scenario: ScenarioT
    config: dict[str, Any]


def named_candidate_configs(
    scenario_cls: type[SimulationScenario],
    scenario_config: dict[str, Any],
) -> Iterator[CandidateConfig]:
    """Yield the configs to try rebuilding from, most faithful to the run first.

    The recorded config, then it backfilled from each preset the scenario ships,
    ``knobs_default`` first. A preset that fills nothing is skipped, since it
    would repeat the attempt just made.
    """
    yield CandidateConfig(preset_name=None, config=scenario_config)
    for preset_name in _default_preset_first(preset_names=scenario_cls.knobs_preset_names()):
        try:
            preset = scenario_cls.load_knobs_preset(preset_name=preset_name)
        except Exception:
            logger.exception("Could not read the %s preset of %s", preset_name, scenario_cls)
            continue
        merged = {**preset, **scenario_config}
        if merged == scenario_config:
            continue
        yield CandidateConfig(preset_name=preset_name, config=merged)


def _default_preset_first(preset_names: list[str]) -> list[str]:
    """``preset_names`` with ``knobs_default`` moved to the front when the scenario ships it."""
    if DEFAULT_PRESET not in preset_names:
        return preset_names
    return [DEFAULT_PRESET, *(name for name in preset_names if name != DEFAULT_PRESET)]


def fill_missing_knobs(
    scenario_cls: type[ScenarioT], scenario_config: dict[str, Any]
) -> FilledScenario[ScenarioT]:
    """The scenario and the config it builds from: ``scenario_config``, or it filled from a preset.

    Drops no key, so a knob the scenario does not declare still fails. Logs each
    knob a preset filled. Raises the error of the last candidate tried when none
    of them builds.
    """
    # These defaults describe the originating runtime, even when today's
    # preset has a different intervention policy.
    if "wait_protocol" not in scenario_config:
        scenario_config = {"wait_protocol": "legacy", "deadlock_recovery": True, **scenario_config}
    last_error: Exception | None = None
    for candidate in named_candidate_configs(
        scenario_cls=scenario_cls, scenario_config=scenario_config
    ):
        try:
            scenario = scenario_cls.create_from_config(config=candidate.config)
        except Exception as exc:
            # Held rather than logged here: a run predating a knob fails this on
            # its recorded config and succeeds on the next candidate, so logging
            # each attempt would put a stack trace in the log for every old run
            # that then resolved fine. The one that ends the loop is raised.
            last_error = exc
            continue
        _log_filled_knobs(scenario_cls=scenario_cls, recorded=scenario_config, candidate=candidate)
        return FilledScenario(scenario=scenario, config=candidate.config)
    if last_error is None:
        raise ValueError(f"{scenario_cls.name()} offered no config to rebuild from")
    raise last_error


def build_recorded_scenario(
    scenario_cls: type[ScenarioT], scenario_config: dict[str, Any]
) -> ScenarioT:
    """The scenario built from the run's recorded config, backfilled from a preset when it must be.

    Knobs the scenario no longer declares are dropped first. Raises the error of
    the last candidate tried when none of them builds.
    """
    return fill_missing_knobs(
        scenario_cls=scenario_cls,
        scenario_config=scenario_cls.strip_unknown_knobs(config=scenario_config),
    ).scenario


def _log_filled_knobs(
    scenario_cls: type[SimulationScenario],
    recorded: dict[str, Any],
    candidate: CandidateConfig,
) -> None:
    """Log the knobs ``candidate``'s preset filled into the recorded config, with their values."""
    if candidate.preset_name is None:
        return
    filled = {key: value for key, value in candidate.config.items() if key not in recorded}
    logger.warning(
        "The recorded %s config lacks %s; filled from the %s preset: %s",
        scenario_cls.name(),
        sorted(filled),
        candidate.preset_name,
        filled,
    )


def rebuild_recorded_scenario(
    scenario_name: str,
    scenario_config: dict[str, Any],
) -> SimulationScenario | None:
    """The scenario built from the run's recorded config, or ``None`` when nothing rebuilds it.

    ``None`` also covers a scenario this process has not loaded. The failure is logged
    with the last error that caused it, since a caller rendering "not known"
    otherwise gives no hint why.
    """
    scenario_cls = find_scenario_class(name=scenario_name)
    if scenario_cls is None:
        logger.info("No scenario named %s is loaded, so it cannot be rebuilt", scenario_name)
        return None
    try:
        return build_recorded_scenario(scenario_cls=scenario_cls, scenario_config=scenario_config)
    except Exception:
        logger.exception(
            "Could not rebuild %s from its recorded config or from any preset backfilled onto it",
            scenario_name,
        )
        return None
