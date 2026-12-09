"""persuasion_game's world: who has posted, allowances and verdicts, across a round boundary."""

import pytest

from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplitSetting
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import GamePlan, plan_game
from glossogen.scenarios.persuasion_game.team_declaration import persuasion_teams
from glossogen.scenarios.persuasion_game.world import PersuasionWorld

ALLOWANCE = 100


def world_in_round_one() -> tuple[PersuasionWorld, GamePlan]:
    """A world with round 1 open, and the plan's round 2 to open next."""
    plan = plan_game(
        seed=42,
        round_count=2,
        odd_seat="player_4",
        knowledge_split=KnowledgeSplitSetting.ONE_MISINFORMED,
        object_schedule=None,
        submitter="rotating",
        object_bank=load_object_bank(),
    )
    world = PersuasionWorld(team_specs=persuasion_teams(), characters_per_player=ALLOWANCE)
    world.open_round(round_plan=plan.round(round_number=1))
    return world, plan


def post(world: PersuasionWorld, agent_id: str) -> None:
    """``agent_id`` posts a 10-character message in the open round."""
    world.record_post(claim=world.claim_characters(agent_id=agent_id, characters=10))


def the_others_post(world: PersuasionWorld) -> None:
    """Every player but round 1's submitter posts."""
    for agent_id in ("player_2", "player_3", "player_4"):
        post(world=world, agent_id=agent_id)


def test_the_submitter_is_refused_until_each_other_player_posted() -> None:
    """The refusal names the players still to post; the submitter's own posts do not count."""
    world, _ = world_in_round_one()
    post(world=world, agent_id="player_1")
    post(world=world, agent_id="player_3")

    with pytest.raises(ValueError, match="Not yet sent one: Player 2 and Player 4."):
        world.lock_submission(agent_id="player_1")

    post(world=world, agent_id="player_2")
    post(world=world, agent_id="player_4")
    world.lock_submission(agent_id="player_1")


def test_a_post_from_an_ended_round_does_not_count_in_the_next() -> None:
    """A send that lands after its round ended does not let the next round's submitter answer."""
    world, plan = world_in_round_one()
    late = world.claim_characters(agent_id="player_3", characters=10)

    world.open_round(round_plan=plan.round(round_number=2))
    world.record_post(claim=late)

    assert "player_3" in world.players_yet_to_post()


def test_a_send_given_back_in_its_round_restores_the_allowance() -> None:
    """A send that posted nothing costs nothing."""
    world, _ = world_in_round_one()

    claim = world.claim_characters(agent_id="player_2", characters=40)
    world.release_characters(claim=claim)

    assert world.characters_left(agent_id="player_2") == ALLOWANCE


def test_a_send_given_back_after_its_round_ended_leaves_the_new_round_alone() -> None:
    """A send in flight when the round ends is given back into a round it was not part of.

    Seen in a live run: the send conflicted after round 2 opened, and giving its
    characters back raised, so the player read a tool error instead of the conflict.
    """
    world, plan = world_in_round_one()
    claim = world.claim_characters(agent_id="player_2", characters=40)

    world.open_round(round_plan=plan.round(round_number=2))
    spent = world.claim_characters(agent_id="player_2", characters=10)
    world.release_characters(claim=claim)

    assert spent.round_number == 2
    assert world.characters_left(agent_id="player_2") == ALLOWANCE - 10


def test_a_verdict_that_arrives_after_its_round_ended_is_refused() -> None:
    """A late verdict neither ends nor scores the round that is open when it arrives."""
    world, plan = world_in_round_one()
    the_others_post(world=world)
    world.lock_submission(agent_id="player_1")

    world.open_round(round_plan=plan.round(round_number=2))

    assert not world.record_verdict(round_number=1, correct=True)
    assert not world.verdict_recorded


def test_a_verdict_between_its_round_end_and_the_next_round_is_refused() -> None:
    """The outcome recorded at the round's end stays "no answer". The last round ends this way."""
    world, _ = world_in_round_one()
    the_others_post(world=world)
    world.lock_submission(agent_id="player_1")

    world.mark_round_outcome(round_number=1)

    assert not world.record_verdict(round_number=1, correct=True)
    outcome = world.outcome_of(round_number=1)
    assert outcome is not None
    assert not outcome.submitted


def test_a_verdict_in_its_own_round_is_recorded() -> None:
    """The round's own verdict is kept and marks the round as judged."""
    world, _ = world_in_round_one()
    the_others_post(world=world)
    world.lock_submission(agent_id="player_1")

    assert world.record_verdict(round_number=1, correct=True)
    assert world.verdict_recorded
