"""persuasion_game's round plan: who submits, who holds which object, and what each round draws."""

from collections import Counter

from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, RANDOM_ODD_SEAT
from glossogen.scenarios.persuasion_game.knowledge_split import (
    KnowledgeSplit,
    KnowledgeSplitSetting,
)
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import GamePlan, plan_game

ROUND_COUNT = 20
ODD_SEAT = "player_4"


def plan(odd_seat: str, knowledge_split: KnowledgeSplitSetting) -> GamePlan:
    """The canonical seed's plan under ``odd_seat`` and ``knowledge_split``."""
    return plan_game(
        seed=42,
        round_count=ROUND_COUNT,
        odd_seat=odd_seat,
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
    game = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_MISINFORMED)
    names = [name for entry in game.rounds for name in (entry.target.name, entry.other.name)]
    assert len(names) == len(set(names)) == 2 * ROUND_COUNT
    assert all(entry.target.category != entry.other.category for entry in game.rounds)


def test_submission_rotates_from_the_first_seat() -> None:
    """Seat N submits rounds N, N + 4, ..., so each seat submits once in every four rounds."""
    game = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_MISINFORMED)
    submitters = [entry.submitter_id for entry in game.rounds[:8]]
    assert submitters == list(PLAYER_IDS) * 2


def test_one_misinformed_gives_only_the_odd_seat_the_other_object() -> None:
    """Three seats hold the target; the odd seat holds the object the judge never reads."""
    game = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_MISINFORMED)
    round_three = game.round(round_number=3)
    holders = [agent_id for agent_id in PLAYER_IDS if round_three.holds_target(agent_id=agent_id)]
    assert holders == [agent_id for agent_id in PLAYER_IDS if agent_id != ODD_SEAT]
    assert round_three.held_object(agent_id=ODD_SEAT) == round_three.other


def test_one_informed_gives_only_the_odd_seat_the_target() -> None:
    """The mirror split: the odd seat alone holds what the judge accepts."""
    game = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_INFORMED)
    round_three = game.round(round_number=3)
    holders = [agent_id for agent_id in PLAYER_IDS if round_three.holds_target(agent_id=agent_id)]
    assert holders == [ODD_SEAT]
    assert round_three.held_object(agent_id="player_1") == round_three.other


def test_fixed_knobs_keep_the_odd_seat_and_split_in_every_round() -> None:
    """Without ``random``, every round has the knobs' odd seat and split."""
    game = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_INFORMED)
    assert {entry.odd_seat_id for entry in game.rounds} == {ODD_SEAT}
    assert {entry.knowledge_split for entry in game.rounds} == {KnowledgeSplit.ONE_INFORMED}


def test_random_knobs_draw_the_odd_seat_and_split_for_each_round() -> None:
    """In 20 rounds of the canonical seed, every seat is odd at least once and both splits occur."""
    game = plan(odd_seat=RANDOM_ODD_SEAT, knowledge_split=KnowledgeSplitSetting.RANDOM)
    assert {entry.odd_seat_id for entry in game.rounds} == set(PLAYER_IDS)
    assert {entry.knowledge_split for entry in game.rounds} == set(KnowledgeSplit)


def test_random_knobs_balance_the_submitters_four_positions() -> None:
    """In 12 rounds, the submitter is the lone player or in the majority, holding the target or
    not, in exactly 3 rounds each."""
    game = plan_game(
        seed=42,
        round_count=12,
        odd_seat=RANDOM_ODD_SEAT,
        knowledge_split=KnowledgeSplitSetting.RANDOM,
        object_bank=load_object_bank(),
    )
    positions = Counter(
        (entry.odd_seat_id == entry.submitter_id, entry.holds_target(agent_id=entry.submitter_id))
        for entry in game.rounds
    )
    assert positions == {
        (True, True): 3,
        (True, False): 3,
        (False, True): 3,
        (False, False): 3,
    }


def test_random_knobs_give_the_leftover_rounds_to_different_positions() -> None:
    """In 13 rounds, one position covers 4 rounds and the other three cover 3, for any seed."""
    for seed in range(50):
        game = plan_game(
            seed=seed,
            round_count=13,
            odd_seat=RANDOM_ODD_SEAT,
            knowledge_split=KnowledgeSplitSetting.RANDOM,
            object_bank=load_object_bank(),
        )
        positions = Counter(
            (
                entry.odd_seat_id == entry.submitter_id,
                entry.holds_target(agent_id=entry.submitter_id),
            )
            for entry in game.rounds
        )
        assert sorted(positions.values()) == [3, 3, 3, 4], seed


def test_random_draws_leave_the_objects_unchanged() -> None:
    """A run's objects depend on the seed alone, not on the odd seat and split knobs."""
    fixed = plan(odd_seat=ODD_SEAT, knowledge_split=KnowledgeSplitSetting.ONE_MISINFORMED)
    drawn = plan(odd_seat=RANDOM_ODD_SEAT, knowledge_split=KnowledgeSplitSetting.RANDOM)
    assert [(entry.target, entry.other) for entry in fixed.rounds] == [
        (entry.target, entry.other) for entry in drawn.rounds
    ]


def test_random_draws_repeat_for_the_same_seed() -> None:
    """Two plans from one seed draw the same odd seats and splits."""
    first = plan(odd_seat=RANDOM_ODD_SEAT, knowledge_split=KnowledgeSplitSetting.RANDOM)
    second = plan(odd_seat=RANDOM_ODD_SEAT, knowledge_split=KnowledgeSplitSetting.RANDOM)
    assert first == second
