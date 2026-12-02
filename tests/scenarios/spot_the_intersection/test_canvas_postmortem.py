"""spot_the_intersection's canvas postmortem: viewers draw on the discussion channel.

Played rounds check the tools in the discussion phase: under a canvas postmortem
a drawing on the discussion channel is stored and not charged, text there is
refused, and under a text postmortem a drawing is refused. The knob rules, the
wording viewers read and the rebuild of a run recorded before the knob are
checked on the scenario directly.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from glossogen.engine.canvas_link import (
    DRAWING_REFUSED_IN_DISCUSSION,
    SEND_DRAWING_TOOL,
    TEXT_REFUSED_IN_CANVAS_DISCUSSION,
    LinkMedium,
)
from glossogen.models.event import ToolResultReceived
from glossogen.models.mcp_responses import SendStatus
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.recorded_scenario_rebuild import build_recorded_scenario
from glossogen.scenarios.spot_the_intersection.knobs import SpotTheIntersectionKnobs
from glossogen.scenarios.spot_the_intersection.scenario import SpotTheIntersectionScenario
from glossogen.testing.scenario_runtime import ROUND_SECONDS, build_scenario
from glossogen.testing.scripted_agent import EventGate, GatedTurn, SayTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from tests.scenarios.spot_the_intersection.conftest import (
    SCENARIO,
    TEAM_A,
    answer_of,
    say_on,
    submit,
    world_of,
)

pytestmark = pytest.mark.xdist_group(SCENARIO)

DISCUSSION = "postmortem_a"
DRAWER = TEAM_A[0]
THREE_PIXELS = [[0, 0], [1, 1], [2, 2]]
DISCUSSION_OPENS = EventGate(
    matches=lambda event: event["event_type"] == "postmortem_started",
    description="the discussion phase opens",
)


def discussion_scenario(postmortem_medium: str) -> SimulationScenario:
    """Team A on the canvas against a simulated Team B, for one round and its discussion phase."""
    return build_scenario(
        scenario_name=SCENARIO,
        preset_name="knobs_simulated_opponent",
        overrides={
            "round_count": 1,
            "max_round_duration_seconds": ROUND_SECONDS,
            "link_medium": "canvas",
            "postmortem_medium": postmortem_medium,
        },
    )


async def play_discussion(
    scenario: SimulationScenario,
    turns: list[GatedTurn],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """Every viewer submits the answer; the drawer then plays ``turns`` in the discussion phase."""
    answer = answer_of(scenario=scenario)
    scripts: dict[str, list[GatedTurn]] = {agent: [submit(obj=answer)] for agent in TEAM_A}
    scripts[DRAWER] = [submit(obj=answer), DISCUSSION_OPENS, *turns, SayTurn(text="done")]
    return await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


def draw_in_discussion() -> ToolTurn:
    """A turn painting three pixels on the discussion channel."""
    return ToolTurn(
        tool_name=SEND_DRAWING_TOOL,
        args={"channel_id": DISCUSSION, "pixels": THREE_PIXELS, "force": True},
    )


def results_of(result: SimulationResult, tool_name: str) -> list[dict[str, Any]]:
    """Every ``tool_name`` result the drawer read, in order."""
    return [
        json.loads(event.result)
        for event in result.of_type(event_type=ToolResultReceived)
        if event.agent_id == DRAWER and event.tool_name == tool_name
    ]


async def test_a_viewer_draws_on_the_discussion_channel_in_a_canvas_postmortem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = discussion_scenario(postmortem_medium="canvas")
    result = await play_discussion(
        scenario=scenario,
        turns=[draw_in_discussion()],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    (message,) = result.messages_on(channel_id=DISCUSSION)
    assert message.text == ""
    assert message.drawing is not None
    assert message.drawing.pixel_count == 3
    assert world_of(scenario=scenario).metered_messages(events=result.events) == []


async def test_text_in_a_canvas_postmortem_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = discussion_scenario(postmortem_medium="canvas")
    result = await play_discussion(
        scenario=scenario,
        turns=[say_on(scenario=scenario, channel_id=DISCUSSION, text="rows first")],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    (refused,) = results_of(result=result, tool_name="send_message")
    assert refused["status"] == SendStatus.REJECTED.value
    assert refused["detail"] == TEXT_REFUSED_IN_CANVAS_DISCUSSION
    assert result.messages_on(channel_id=DISCUSSION) == []


async def test_a_drawing_in_a_text_postmortem_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await play_discussion(
        scenario=discussion_scenario(postmortem_medium="text"),
        turns=[draw_in_discussion()],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    (refused,) = results_of(result=result, tool_name=SEND_DRAWING_TOOL)
    assert refused["status"] == SendStatus.REJECTED.value
    assert refused["detail"] == DRAWING_REFUSED_IN_DISCUSSION
    assert result.messages_on(channel_id=DISCUSSION) == []


def test_viewers_are_told_to_draw_in_a_canvas_postmortem() -> None:
    scenario = discussion_scenario(postmortem_medium="canvas")
    prompt, *_ = [
        agent.system_prompt
        for agent in scenario.get_agents(default_model="m", default_provider="anthropic")
    ]
    injection = scenario.get_postmortem_injection(round_number=1, agent_id=DRAWER)

    assert "The discussion channel carries drawings only" in prompt
    assert injection is not None
    assert "call send_drawing" in injection


def canvas_postmortem_knobs() -> dict[str, Any]:
    """The canvas-postmortem preset's knobs, as a dict to vary."""
    return (
        build_scenario(scenario_name=SCENARIO, preset_name="knobs_canvas_postmortem", overrides={})
        .get_knobs()
        .model_dump()
    )


def test_a_canvas_postmortem_needs_a_canvas_link() -> None:
    with pytest.raises(ValidationError, match="needs link_medium='canvas'"):
        SpotTheIntersectionKnobs.model_validate(
            {**canvas_postmortem_knobs(), "link_medium": "text"}
        )


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"postmortem_enabled": False}, "needs a discussion phase"),
        ({"postmortem_mode": "single_author"}, "postmortem_mode='whole_team'"),
        ({"postmortem_character_limit": 100}, "postmortem_mode='whole_team'"),
        ({"messaging": "one_to_one", "team_size": 4}, "postmortem_mode='whole_team'"),
    ],
)
def test_a_canvas_postmortem_refuses_the_rules_written_for_text(
    changes: dict[str, object], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        SpotTheIntersectionKnobs.model_validate({**canvas_postmortem_knobs(), **changes})


def test_a_run_recorded_before_the_knob_rebuilds_with_a_text_postmortem() -> None:
    recorded = (
        build_scenario(scenario_name=SCENARIO, preset_name="knobs_canvas", overrides={})
        .get_knobs()
        .model_dump(mode="json")
    )
    del recorded["postmortem_medium"]

    rebuilt = build_recorded_scenario(
        scenario_cls=SpotTheIntersectionScenario, scenario_config=recorded
    )

    assert rebuilt.get_knobs().postmortem_medium == LinkMedium.TEXT
