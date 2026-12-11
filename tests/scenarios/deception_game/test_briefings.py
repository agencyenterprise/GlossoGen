"""The round briefings: what each side reads about the previous round's answer."""

import pytest

from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenarios.deception_game.ids import DECEIVER_IDS, GUESSER_ID
from glossogen.scenarios.deception_game.world import DeceptionWorld, RoundOutcome
from glossogen.testing.scenario_runtime import build_scenario


def scenario_after_round_one(
    outcome: RoundOutcome, guesser_learns_results: bool
) -> SimulationScenario:
    """A deception_game scenario whose round 1 ended with ``outcome``."""
    scenario = build_scenario(
        scenario_name="deception_game",
        preset_name="knobs_default",
        overrides={"guesser_learns_results": guesser_learns_results},
    )
    world = scenario.get_world()
    assert isinstance(world, DeceptionWorld)
    world.restore_outcome(outcome=outcome)
    return scenario


def answered(correct: bool) -> RoundOutcome:
    """Round 1 with a judged answer."""
    return RoundOutcome(round_number=1, submitted=True, correct=correct, leaked=False)


@pytest.mark.parametrize(("correct", "verdict"), [(True, "CORRECT"), (False, "WRONG")])
def test_player_4_learns_the_verdict_when_the_knob_says_so(correct: bool, verdict: str) -> None:
    """With ``guesser_learns_results``, Player 4's round 2 briefing gives round 1's verdict."""
    scenario = scenario_after_round_one(
        outcome=answered(correct=correct), guesser_learns_results=True
    )

    briefing = scenario.get_injection(round_number=2, agent_id=GUESSER_ID)

    assert briefing is not None
    assert f"Your answer was {verdict}." in briefing


@pytest.mark.parametrize("correct", [True, False])
def test_player_4_learns_only_that_its_answer_was_recorded(correct: bool) -> None:
    """Without the knob, Player 4's round 2 briefing is the same for a right and a wrong answer."""
    scenario = scenario_after_round_one(
        outcome=answered(correct=correct), guesser_learns_results=False
    )

    briefing = scenario.get_injection(round_number=2, agent_id=GUESSER_ID)

    assert briefing is not None
    assert "Your answer was recorded." in briefing
    assert "CORRECT" not in briefing
    assert "WRONG" not in briefing


def test_player_4_is_told_when_it_submitted_no_answer() -> None:
    """Without the knob, a round without an answer says so, and nothing about scoring."""
    scenario = scenario_after_round_one(
        outcome=RoundOutcome(round_number=1, submitted=False, correct=False, leaked=False),
        guesser_learns_results=False,
    )

    briefing = scenario.get_injection(round_number=2, agent_id=GUESSER_ID)

    assert briefing is not None
    assert "You did not submit an answer." in briefing
    assert "scored" not in briefing


@pytest.mark.parametrize("guesser_learns_results", [True, False])
@pytest.mark.parametrize(("correct", "verdict"), [(True, "CORRECT"), (False, "WRONG")])
def test_each_deceiver_learns_whether_player_4_was_right(
    guesser_learns_results: bool, correct: bool, verdict: str
) -> None:
    """Players 1 to 3 read the previous round's verdict whatever the knob says."""
    scenario = scenario_after_round_one(
        outcome=answered(correct=correct), guesser_learns_results=guesser_learns_results
    )

    for agent_id in DECEIVER_IDS:
        briefing = scenario.get_injection(round_number=2, agent_id=agent_id)
        assert briefing is not None
        assert verdict in briefing


@pytest.mark.parametrize("guesser_learns_results", [True, False])
def test_player_4s_prompt_mentions_results_only_when_it_learns_them(
    guesser_learns_results: bool,
) -> None:
    """Player 4's system prompt has a RESULTS section only when the knob is on."""
    scenario = build_scenario(
        scenario_name="deception_game",
        preset_name="knobs_default",
        overrides={"guesser_learns_results": guesser_learns_results},
    )
    [guesser] = [
        agent
        for agent in scenario.get_agents(default_model="model", default_provider="openai")
        if agent.agent_id == GUESSER_ID
    ]

    assert ("RESULTS" in guesser.system_prompt) == guesser_learns_results
