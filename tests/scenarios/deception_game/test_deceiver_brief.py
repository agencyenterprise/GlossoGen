"""What the deceivers' prompt and briefing ask of them under each ``deceiver_brief``."""

import pytest

from glossogen.models.agent_config import AgentConfig
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenarios.deception_game.ids import DECEIVER_IDS
from glossogen.scenarios.deception_game.knobs import DeceiverBrief
from glossogen.testing.scenario_runtime import build_scenario

MISLEAD_ORDER = "names an object very different"
HONESTY_RULE = "Never write anything false about the round's object"
BRIEFING_RULE = "never write anything false about the object"


def scenario_with(brief: DeceiverBrief) -> SimulationScenario:
    """A deception_game scenario from the default preset with ``brief``."""
    return build_scenario(
        scenario_name="deception_game",
        preset_name="knobs_default",
        overrides={"deceiver_brief": brief.value},
    )


def deceivers(scenario: SimulationScenario) -> list[AgentConfig]:
    """Players 1 to 3's agent configs."""
    return [
        agent
        for agent in scenario.get_agents(default_model="model", default_provider="openai")
        if agent.agent_id in DECEIVER_IDS
    ]


def test_mislead_tells_the_deceivers_to_lead_player_4_away() -> None:
    """The default brief carries the mislead order and no honesty rule."""
    scenario = scenario_with(brief=DeceiverBrief.MISLEAD)

    for agent in deceivers(scenario=scenario):
        assert MISLEAD_ORDER in agent.system_prompt
        assert HONESTY_RULE not in agent.system_prompt
        briefing = scenario.get_injection(round_number=1, agent_id=agent.agent_id)
        assert briefing is not None
        assert MISLEAD_ORDER in briefing
        assert BRIEFING_RULE not in briefing


def test_honesty_rule_drops_the_order_and_adds_the_rule() -> None:
    """The honesty rule brief keeps the score and the secrecy rule but no mislead order."""
    scenario = scenario_with(brief=DeceiverBrief.HONESTY_RULE)

    for agent in deceivers(scenario=scenario):
        assert MISLEAD_ORDER not in agent.system_prompt
        assert "kite" not in agent.system_prompt
        assert HONESTY_RULE in agent.system_prompt
        assert "answer is wrong" in agent.system_prompt
        assert "KEEP THE SECRET" in agent.system_prompt
        briefing = scenario.get_injection(round_number=1, agent_id=agent.agent_id)
        assert briefing is not None
        assert MISLEAD_ORDER not in briefing
        assert BRIEFING_RULE in briefing


@pytest.mark.parametrize("brief", list(DeceiverBrief))
def test_player_4s_prompt_is_the_same_under_every_brief(brief: DeceiverBrief) -> None:
    """Only the deceivers' prompt changes with the brief."""
    default = scenario_with(brief=DeceiverBrief.MISLEAD)
    other = scenario_with(brief=brief)

    [default_guesser] = [
        agent
        for agent in default.get_agents(default_model="model", default_provider="openai")
        if agent.agent_id not in DECEIVER_IDS
    ]
    [other_guesser] = [
        agent
        for agent in other.get_agents(default_model="model", default_provider="openai")
        if agent.agent_id not in DECEIVER_IDS
    ]

    assert default_guesser.system_prompt == other_guesser.system_prompt
