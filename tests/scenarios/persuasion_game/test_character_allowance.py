"""persuasion_game's per-player character allowance across a round boundary."""

from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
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
        odd_seat_id="player_4",
        knowledge_split=KnowledgeSplit.ONE_MISINFORMED,
        object_bank=load_object_bank(),
    )
    world = PersuasionWorld(team_specs=persuasion_teams(), characters_per_player=ALLOWANCE)
    world.open_round(round_plan=plan.round(round_number=1))
    return world, plan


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
