"""A fork of a run recorded before a knob existed builds, with the knob filled from a preset.

The source config is veyru's canvas preset without ``postmortem_medium``, as a
canvas run recorded before that knob existed holds it. The fork's own knobs and
the source's values win over the preset, a knob the scenario no longer declares
is dropped from the source, and a misspelled knob the fork passes still fails.
"""

import logging
from typing import Any

import pytest

from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import AgentRegistered
from glossogen.run_derivation.replace_agent import ForkRunConfig, build_fork_run_config
from glossogen.scenarios.veyru.scenario import VeyruScenario

MODEL = "claude-haiku-5-5"
PROVIDER = "anthropic"


def recorded_before_the_knob() -> dict[str, Any]:
    """The canvas preset as a run recorded before ``postmortem_medium`` existed holds it."""
    config = dict(VeyruScenario.load_knobs_preset(preset_name="knobs_canvas"))
    del config["postmortem_medium"]
    return config


def registered(agent_id: str) -> AgentRegistered:
    """The source run's registration of ``agent_id`` on the test model."""
    return AgentRegistered(
        round_number=0,
        agent_id=agent_id,
        role_name=agent_id,
        model=MODEL,
        provider=PROVIDER,
        system_prompt="",
        channel_ids=["link"],
        tool_names=["read_channel"],
        model_settings=AgentModelSettings(max_tokens=16384, thinking=None),
    )


def fork(source: dict[str, Any], knobs: dict[str, Any] | None) -> ForkRunConfig:
    """The config of a fork after round 2 of ``source``, with ``knobs`` merged over it."""
    return build_fork_run_config(
        scenario_cls=VeyruScenario,
        source_scenario_config=source,
        knobs=knobs,
        after_round=2,
        rounds_after=2,
        source_agents={
            agent_id: registered(agent_id=agent_id)
            for agent_id in ("field_observer", "stabilization_engineer")
        },
        replaced_agent_id=None,
        replacement_model=None,
        replacement_provider=None,
        default_model=MODEL,
        default_provider=PROVIDER,
    )


@pytest.fixture(autouse=True)
def provider_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key for the test model's provider, so the fork's model check passes."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")


def test_a_fork_fills_the_missing_knob_from_a_preset_and_logs_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        config = fork(source=recorded_before_the_knob(), knobs=None)

    assert config.scenario_config["postmortem_medium"] == "text"
    assert any("postmortem_medium" in record.getMessage() for record in caplog.records)


def test_the_forks_own_knob_wins_over_the_preset() -> None:
    config = fork(source=recorded_before_the_knob(), knobs={"postmortem_medium": "canvas"})

    assert config.scenario_config["postmortem_medium"] == "canvas"


def test_a_knob_the_scenario_dropped_is_left_out_of_the_fork() -> None:
    source = {**recorded_before_the_knob(), "retired_knob": 1}

    config = fork(source=source, knobs=None)

    assert "retired_knob" not in config.scenario_config


def test_a_misspelled_knob_the_fork_passes_still_fails() -> None:
    with pytest.raises(ValueError, match="postmortem_mediun"):
        fork(source=recorded_before_the_knob(), knobs={"postmortem_mediun": "canvas"})
