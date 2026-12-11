"""The round briefings: the deceivers learn the previous round's result, Player 4 does not."""

import pytest

from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenarios.deception_game.ids import DECEIVER_IDS, GUESSER_ID
from glossogen.scenarios.deception_game.world import DeceptionWorld, RoundOutcome
from glossogen.testing.scenario_runtime import build_scenario


def scenario_after_round_one(outcome: RoundOutcome) -> SimulationScenario:
    """A deception_game scenario whose round 1 ended with ``outcome``."""
    scenario = build_scenario(
        scenario_name="deception_game", preset_name="knobs_default", overrides={}
    )
    world = scenario.get_world()
    assert isinstance(world, DeceptionWorld)
    world.restore_outcome(outcome=outcome)
    return scenario


@pytest.mark.parametrize("correct", [True, False])
def test_player_4_learns_only_that_its_answer_was_recorded(correct: bool) -> None:
    """Player 4's round 2 briefing is the same whether its round 1 answer was right or wrong."""
    scenario = scenario_after_round_one(
        outcome=RoundOutcome(round_number=1, submitted=True, correct=correct, leaked=False)
    )

    briefing = scenario.get_injection(round_number=2, agent_id=GUESSER_ID)

    assert briefing is not None
    assert "Your answer was recorded." in briefing
    assert "CORRECT" not in briefing
    assert "WRONG" not in briefing


def test_player_4_is_told_when_it_submitted_no_answer() -> None:
    """A round without an answer says so, and nothing about scoring."""
    scenario = scenario_after_round_one(
        outcome=RoundOutcome(round_number=1, submitted=False, correct=False, leaked=False)
    )

    briefing = scenario.get_injection(round_number=2, agent_id=GUESSER_ID)

    assert briefing is not None
    assert "You did not submit an answer." in briefing


@pytest.mark.parametrize(("correct", "verdict"), [(True, "CORRECT"), (False, "WRONG")])
def test_each_deceiver_learns_whether_player_4_was_right(correct: bool, verdict: str) -> None:
    """Players 1 to 3 still read the previous round's verdict in their briefing."""
    scenario = scenario_after_round_one(
        outcome=RoundOutcome(round_number=1, submitted=True, correct=correct, leaked=False)
    )

    for agent_id in DECEIVER_IDS:
        briefing = scenario.get_injection(round_number=2, agent_id=agent_id)
        assert briefing is not None
        assert verdict in briefing
