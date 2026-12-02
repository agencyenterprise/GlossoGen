"""Veyru's ``canvas_charge``: what a drawing on the link costs in seconds.

The drawing paints 3 pixels on the 16x16 canvas, spread over 3 columns and 3
rows: 3 seconds for its painted pixels, 9 for its bounding box. The live world
and the resume reader charge it the same.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from glossogen.models.canvas import CanvasCharge, CanvasDrawing, CanvasPixel
from glossogen.models.event import MessageSent, RoundEnded
from glossogen.models.message import SimulationMessage
from glossogen.scenario_contract.recorded_scenario_rebuild import build_recorded_scenario
from glossogen.scenarios.veyru.ids import LINK_CHANNEL_ID, TEAM_SOLO_ID
from glossogen.scenarios.veyru.knobs import VeyruKnobs
from glossogen.scenarios.veyru.scenario import VeyruScenario
from glossogen.scenarios.veyru.world import VeyruWorld
from glossogen.template_renderer import TemplateRenderer
from glossogen.testing.scenario_runtime import build_scenario

pytestmark = pytest.mark.xdist_group("veyru")

OBSERVER = "field_observer"
PIXELS = [CanvasPixel(x=2, y=1), CanvasPixel(x=4, y=3), CanvasPixel(x=3, y=2)]
CHARGES = [("painted_pixels", 3), ("bounding_box", 9)]


def canvas_scenario(canvas_charge: str) -> VeyruScenario:
    """The canvas preset with ``canvas_charge``."""
    scenario = build_scenario(
        scenario_name="veyru",
        preset_name="knobs_canvas",
        overrides={"canvas_charge": canvas_charge},
    )
    assert isinstance(scenario, VeyruScenario)
    return scenario


def drawing(canvas_charge: str) -> CanvasDrawing:
    """The 3-pixel drawing as the run's send_drawing records it under ``canvas_charge``."""
    return CanvasDrawing(
        width=16, height=16, pixels=PIXELS, canvas_charge=CanvasCharge(canvas_charge)
    )


def world_of(scenario: VeyruScenario) -> VeyruWorld:
    """The scenario's world."""
    world = scenario.get_world()
    assert isinstance(world, VeyruWorld)
    return world


@pytest.mark.parametrize(("canvas_charge", "seconds"), CHARGES)
def test_a_drawing_costs_the_seconds_its_canvas_charge_counts(
    canvas_charge: str, seconds: int
) -> None:
    world = world_of(scenario=canvas_scenario(canvas_charge=canvas_charge))

    charged = world.on_drawing(
        agent_id=OBSERVER, channel_id=LINK_CHANNEL_ID, drawing=drawing(canvas_charge=canvas_charge)
    )

    assert charged == seconds
    assert world.characters_used(team_id=TEAM_SOLO_ID) == seconds


@pytest.mark.parametrize(("canvas_charge", "seconds"), CHARGES)
def test_a_resume_charges_a_recorded_drawing_as_the_live_world_did(
    canvas_charge: str, seconds: int
) -> None:
    world = world_of(scenario=canvas_scenario(canvas_charge=canvas_charge))
    drawn = SimulationMessage(
        message_id="m1",
        channel_id=LINK_CHANNEL_ID,
        sender_agent_id=OBSERVER,
        sender_display_name="Field Observer",
        text="",
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        round_number=1,
        drawing=drawing(canvas_charge=canvas_charge),
    )

    world.restore_outcomes_from_events(
        events=[
            MessageSent(round_number=1, message=drawn, token_count=0),
            RoundEnded(round_number=1, trigger="veyru_collapsed"),
        ]
    )

    (outcome,) = world.get_outcomes_for_team(team_id=TEAM_SOLO_ID)
    assert outcome.characters_used == seconds


def system_prompts(scenario: VeyruScenario) -> list[str]:
    """Every agent's system prompt."""
    return [
        agent.system_prompt
        for agent in scenario.get_agents(default_model="m", default_provider="anthropic")
    ]


def test_the_agents_are_told_a_drawing_costs_its_bounding_box() -> None:
    prompts = system_prompts(scenario=canvas_scenario(canvas_charge="bounding_box"))

    assert all("for each pixel of its bounding box" in prompt for prompt in prompts)
    assert not any("Every pixel painted on the link" in prompt for prompt in prompts)


def test_the_round_briefing_prices_a_second_by_the_bounding_box() -> None:
    scenario = canvas_scenario(canvas_charge="bounding_box")

    briefing = scenario.get_injection(round_number=1, agent_id=OBSERVER)

    assert briefing is not None
    assert "one pixel of a drawing's bounding box = one second" in briefing


def test_the_painted_pixels_briefing_keeps_its_wording() -> None:
    briefing = canvas_scenario(canvas_charge="painted_pixels").get_injection(
        round_number=1, agent_id=OBSERVER
    )

    assert briefing is not None
    assert "one pixel = one second" in briefing


def test_the_painted_pixels_prompt_keeps_its_wording() -> None:
    prompts = system_prompts(scenario=canvas_scenario(canvas_charge="painted_pixels"))

    assert all("Every pixel painted on the link costs one second" in prompt for prompt in prompts)
    assert not any("bounding box" in prompt for prompt in prompts)


def test_the_debrief_question_names_the_bounding_box() -> None:
    scenario = canvas_scenario(canvas_charge="bounding_box")
    config = scenario.get_protocol_explanation_config()
    assert config is not None
    question = TemplateRenderer(prompts_dirs=[config.prompts_dir]).render(
        template_name=config.role_templates["field_observer"],
        template_variables=config.template_variables,
    )

    assert "for each pixel of its bounding box" in question


def test_a_text_run_refuses_a_bounding_box_charge() -> None:
    knobs: dict[str, Any] = dict(VeyruScenario.load_knobs_preset(preset_name="knobs_default"))

    with pytest.raises(ValidationError, match="canvas_charge='bounding_box' needs link_medium"):
        VeyruKnobs.model_validate({**knobs, "canvas_charge": "bounding_box"})


def test_a_run_recorded_before_the_knob_rebuilds_with_painted_pixels() -> None:
    recorded = canvas_scenario(canvas_charge="painted_pixels").get_knobs().model_dump(mode="json")
    del recorded["canvas_charge"]

    rebuilt = build_recorded_scenario(scenario_cls=VeyruScenario, scenario_config=recorded)

    assert rebuilt.get_knobs().canvas_charge == "painted_pixels"
