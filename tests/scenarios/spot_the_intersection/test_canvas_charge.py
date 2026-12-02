"""spot_the_intersection's ``canvas_charge``: what a drawing on the link costs a team.

A scripted viewer draws 3 pixels on the 16x16 canvas, spread over 3 columns
and 3 rows, and every viewer submits the answer. The team is charged 3 pixels
for the painted pixels or 9 for the bounding box. The drawer reads that charge
in the send result, and the log reader that resumes and metrics use charges
the same.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from glossogen.engine.canvas_link import SEND_DRAWING_TOOL
from glossogen.models.event import ToolResultReceived
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenarios.spot_the_intersection.events import IntersectionSubmissionRecorded
from glossogen.scenarios.spot_the_intersection.knobs import SpotTheIntersectionKnobs
from glossogen.scenarios.spot_the_intersection.scenario import SpotTheIntersectionScenario
from glossogen.scenarios.spot_the_intersection.world import SpotTheIntersectionWorld
from glossogen.template_renderer import TemplateRenderer
from glossogen.testing.scenario_runtime import ROUND_SECONDS, build_scenario
from glossogen.testing.scripted_agent import GatedTurn, SayTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from tests.scenarios.spot_the_intersection.conftest import SCENARIO, answer_of, submit

pytestmark = pytest.mark.xdist_group(SCENARIO)

DRAWER = "viewer_a_1"
LINK = "link_a"
PIXELS = [[2, 1], [4, 3], [3, 2]]
CHARGES = [("painted_pixels", 3), ("bounding_box", 9)]


def canvas_scenario(canvas_charge: str) -> SimulationScenario:
    """The canvas preset with ``canvas_charge``, cut to one round with no debrief."""
    return build_scenario(
        scenario_name=SCENARIO,
        preset_name="knobs_canvas",
        overrides={
            "round_count": 1,
            "max_round_duration_seconds": ROUND_SECONDS,
            "postmortem_enabled": False,
            "canvas_charge": canvas_charge,
        },
    )


async def play_drawing_round(
    scenario: SimulationScenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> SimulationResult:
    """The drawer draws, then every viewer submits the answer."""
    answer = submit(obj=answer_of(scenario=scenario))
    scripts: dict[str, list[GatedTurn]] = {
        DRAWER: [
            ToolTurn(
                tool_name=SEND_DRAWING_TOOL,
                args={"channel_id": LINK, "pixels": PIXELS, "force": True},
            ),
            answer,
            SayTurn(text="done"),
        ]
    }
    for agent in scenario.get_agents(default_model="m", default_provider="anthropic"):
        scripts.setdefault(agent.agent_id, [answer, SayTurn(text="done")])
    async with asyncio.timeout(60):
        return await run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        )


@pytest.mark.parametrize(("canvas_charge", "pixels"), CHARGES)
async def test_a_team_is_charged_what_its_canvas_charge_counts(
    canvas_charge: str, pixels: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = canvas_scenario(canvas_charge=canvas_charge)
    result = await play_drawing_round(scenario=scenario, tmp_path=tmp_path, monkeypatch=monkeypatch)

    locked = [
        event
        for event in result.of_type(event_type=IntersectionSubmissionRecorded)
        if event.team_id == "team_a" and event.members_submitted == event.members_required
    ]
    assert [event.team_characters for event in locked] == [pixels]
    world = scenario.get_world()
    assert isinstance(world, SpotTheIntersectionWorld)
    assert [message.charge for message in world.metered_messages(events=result.events)] == [pixels]


@pytest.mark.parametrize(("canvas_charge", "pixels"), CHARGES)
async def test_the_drawer_reads_what_its_drawing_cost(
    canvas_charge: str, pixels: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = canvas_scenario(canvas_charge=canvas_charge)
    result = await play_drawing_round(scenario=scenario, tmp_path=tmp_path, monkeypatch=monkeypatch)

    results = [
        json.loads(event.result)
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == SEND_DRAWING_TOOL
    ]
    assert [sent["drawing_charge"] for sent in results] == [pixels]
    assert ["token_count" in sent for sent in results] == [False]


def system_prompts(scenario: SimulationScenario) -> list[str]:
    """Every viewer's system prompt."""
    return [
        agent.system_prompt
        for agent in scenario.get_agents(default_model="m", default_provider="anthropic")
    ]


def test_the_viewers_are_told_a_drawing_costs_its_bounding_box() -> None:
    scenario = canvas_scenario(canvas_charge="bounding_box")

    assert all(
        "A drawing costs the area of its bounding box" in prompt
        for prompt in system_prompts(scenario=scenario)
    )
    assert "bounding box" in scenario.scenario_description()


def test_the_painted_pixels_prompt_names_no_other_charge() -> None:
    prompts = system_prompts(scenario=canvas_scenario(canvas_charge="painted_pixels"))

    assert not any("bounding box" in prompt for prompt in prompts)


def test_the_debrief_question_names_the_bounding_box() -> None:
    config = canvas_scenario(canvas_charge="bounding_box").get_protocol_explanation_config()
    assert config is not None

    (template_name,) = set(config.role_templates.values())
    question = TemplateRenderer(prompts_dirs=[config.prompts_dir]).render(
        template_name=template_name, template_variables=config.template_variables
    )

    assert "Each drawing cost the area of its bounding box" in question


def test_a_text_run_refuses_a_bounding_box_charge() -> None:
    knobs: dict[str, Any] = dict(
        SpotTheIntersectionScenario.load_knobs_preset(preset_name="knobs_default")
    )

    with pytest.raises(ValidationError, match="canvas_charge='bounding_box' needs link_medium"):
        SpotTheIntersectionKnobs.model_validate({**knobs, "canvas_charge": "bounding_box"})
