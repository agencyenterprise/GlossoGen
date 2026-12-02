"""Veyru's canvas postmortem: the agents draw on the discussion channel.

Played rounds check the tools in the discussion phase: under a canvas postmortem
a drawing on the discussion channel is stored and costs no time, and text there
is refused. Each played round ends when the observer's round drawing collapses
the Veyru over a 2-second budget. The knob rules, the wording the agents read
and the rebuild of a run recorded before the knob are checked on the scenario
directly.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from glossogen.engine.canvas_link import (
    SEND_DRAWING_TOOL,
    TEXT_REFUSED_IN_CANVAS_DISCUSSION,
    LinkMedium,
)
from glossogen.models.event import ToolResultReceived
from glossogen.models.mcp_responses import SendStatus
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.recorded_scenario_rebuild import build_recorded_scenario
from glossogen.scenarios.veyru.ids import LINK_CHANNEL_ID, POSTMORTEM_CHANNEL_ID, TEAM_SOLO_ID
from glossogen.scenarios.veyru.knobs import VeyruKnobs
from glossogen.scenarios.veyru.scenario import VeyruScenario
from glossogen.scenarios.veyru.world import VeyruWorld
from glossogen.testing.scenario_runtime import ROUND_SECONDS, build_scenario
from glossogen.testing.scripted_agent import EventGate, GatedTurn, SayTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation

pytestmark = pytest.mark.xdist_group("veyru")

OBSERVER = "field_observer"
ENGINEER = "stabilization_engineer"
THREE_PIXELS = [[0, 0], [1, 1], [2, 2]]
DISCUSSION_OPENS = EventGate(
    matches=lambda event: event["event_type"] == "postmortem_started",
    description="the discussion phase opens",
)


def canvas_postmortem_scenario() -> SimulationScenario:
    """The canvas-postmortem preset, cut to one round with a 2-second budget, and its discussion."""
    return build_scenario(
        scenario_name="veyru",
        preset_name="knobs_canvas_postmortem",
        overrides={
            "round_count": 1,
            "max_round_duration_seconds": ROUND_SECONDS,
            "round_time_budget_seconds": 2,
        },
    )


def draw(channel_id: str) -> ToolTurn:
    """A turn painting three pixels on ``channel_id``."""
    return ToolTurn(
        tool_name=SEND_DRAWING_TOOL,
        args={"channel_id": channel_id, "pixels": THREE_PIXELS, "force": True},
    )


async def play_discussion(
    scenario: SimulationScenario,
    turns: list[GatedTurn],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """The observer's 3 pixels collapse the round's Veyru, then it plays ``turns`` in discussion."""
    async with asyncio.timeout(60):
        return await run_simulation(
            scenario=scenario,
            scripts={
                OBSERVER: [
                    draw(channel_id=LINK_CHANNEL_ID),
                    DISCUSSION_OPENS,
                    *turns,
                    SayTurn(text="done"),
                ],
                ENGINEER: [SayTurn(text="waiting")],
            },
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        )


def send_results(result: SimulationResult, tool_name: str) -> list[dict[str, Any]]:
    """Every ``tool_name`` result the observer read, in order."""
    return [
        json.loads(event.result)
        for event in result.of_type(event_type=ToolResultReceived)
        if event.agent_id == OBSERVER and event.tool_name == tool_name
    ]


async def test_an_agent_draws_on_the_discussion_channel_and_spends_no_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = canvas_postmortem_scenario()
    result = await play_discussion(
        scenario=scenario,
        turns=[draw(channel_id=POSTMORTEM_CHANNEL_ID)],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    (message,) = result.messages_on(channel_id=POSTMORTEM_CHANNEL_ID)
    assert message.drawing is not None
    assert message.drawing.pixel_count == 3
    world = scenario.get_world()
    assert isinstance(world, VeyruWorld)
    assert world.characters_used(team_id=TEAM_SOLO_ID) == 3


async def test_text_in_a_canvas_postmortem_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await play_discussion(
        scenario=canvas_postmortem_scenario(),
        turns=[
            ToolTurn(
                tool_name="send_message",
                args={"channel_id": POSTMORTEM_CHANNEL_ID, "text": "use rows", "force": True},
            )
        ],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    (refused,) = send_results(result=result, tool_name="send_message")
    assert refused["status"] == SendStatus.REJECTED.value
    assert refused["detail"] == TEXT_REFUSED_IN_CANVAS_DISCUSSION
    assert result.messages_on(channel_id=POSTMORTEM_CHANNEL_ID) == []


def test_the_agents_are_told_to_draw_in_a_canvas_postmortem() -> None:
    scenario = canvas_postmortem_scenario()
    prompts = [
        agent.system_prompt
        for agent in scenario.get_agents(default_model="m", default_provider="anthropic")
    ]
    injection = scenario.get_postmortem_injection(round_number=1, agent_id=OBSERVER)

    assert all("The discussion channel carries drawings only" in prompt for prompt in prompts)
    assert injection is not None
    assert "Use the send_drawing tool" in injection


def canvas_postmortem_knobs() -> dict[str, Any]:
    """The canvas-postmortem preset's knobs, as a dict to vary."""
    return canvas_postmortem_scenario().get_knobs().model_dump()


def test_a_canvas_postmortem_needs_a_canvas_link() -> None:
    with pytest.raises(ValidationError, match="needs link_medium='canvas'"):
        VeyruKnobs.model_validate({**canvas_postmortem_knobs(), "link_medium": "text"})


def test_a_canvas_postmortem_needs_a_discussion_phase() -> None:
    with pytest.raises(ValidationError, match="needs a discussion phase"):
        VeyruKnobs.model_validate({**canvas_postmortem_knobs(), "postmortem_enabled": False})


def test_a_run_recorded_before_the_knob_rebuilds_with_a_text_postmortem() -> None:
    recorded = (
        build_scenario(scenario_name="veyru", preset_name="knobs_canvas", overrides={})
        .get_knobs()
        .model_dump(mode="json")
    )
    del recorded["postmortem_medium"]

    rebuilt = build_recorded_scenario(scenario_cls=VeyruScenario, scenario_config=recorded)

    assert rebuilt.get_knobs().postmortem_medium == LinkMedium.TEXT
