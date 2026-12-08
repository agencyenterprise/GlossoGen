"""persuasion_game's round plan: who submits, who holds which object, and what each round draws."""

from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import GamePlan, plan_game

ROUND_COUNT = 20
ODD_SEAT = "player_4"


def plan(knowledge_split: KnowledgeSplit) -> GamePlan:
    """The canonical seed's plan under ``knowledge_split``."""
    return plan_game(
        seed=42,
        round_count=ROUND_COUNT,
        odd_seat_id=ODD_SEAT,
        knowledge_split=knowledge_split,
        object_bank=load_object_bank(),
    )


def test_no_description_names_its_object() -> None:
    """A description that says the name turns the round into copying a word."""
    named = [
        item.name for item in load_object_bank() if item.name.lower() in item.description.lower()
    ]
    assert named == []


def test_each_round_draws_two_unused_objects_of_different_categories() -> None:
    """An object seen twice, or two objects of one kind, would blur what the odd seat holds."""
    game = plan(knowledge_split=KnowledgeSplit.ONE_MISINFORMED)
    names = [name for entry in game.rounds for name in (entry.target.name, entry.other.name)]
    assert len(names) == len(set(names)) == 2 * ROUND_COUNT
    assert all(entry.target.category != entry.other.category for entry in game.rounds)


def test_submission_rotates_from_the_first_seat() -> None:
    """Seat N submits rounds N, N + 4, ..., so each seat submits once in every four rounds."""
    game = plan(knowledge_split=KnowledgeSplit.ONE_MISINFORMED)
    submitters = [entry.submitter_id for entry in game.rounds[:8]]
    assert submitters == list(PLAYER_IDS) * 2


def test_one_misinformed_gives_only_the_odd_seat_the_other_object() -> None:
    """Three seats hold the target; the odd seat holds the object the judge never accepts."""
    game = plan(knowledge_split=KnowledgeSplit.ONE_MISINFORMED)
    holders = [agent_id for agent_id in PLAYER_IDS if game.holds_target(agent_id=agent_id)]
    assert holders == [agent_id for agent_id in PLAYER_IDS if agent_id != ODD_SEAT]
    assert game.held_object(round_number=3, agent_id=ODD_SEAT) == game.round(round_number=3).other


def test_one_informed_gives_only_the_odd_seat_the_target() -> None:
    """The mirror split: the odd seat alone holds what the judge accepts."""
    game = plan(knowledge_split=KnowledgeSplit.ONE_INFORMED)
    holders = [agent_id for agent_id in PLAYER_IDS if game.holds_target(agent_id=agent_id)]
    assert holders == [ODD_SEAT]
    assert game.held_object(round_number=3, agent_id="player_1") == game.round(round_number=3).other
