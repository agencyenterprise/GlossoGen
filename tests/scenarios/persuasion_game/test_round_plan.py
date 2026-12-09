"""persuasion_game's round plan: who submits, who holds which object, and what each round draws."""

from collections import Counter

from glossogen.scenarios.persuasion_game.held_object import HeldObject
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, RANDOM_ODD_SEAT
from glossogen.scenarios.persuasion_game.knowledge_split import (
    KnowledgeSplit,
    KnowledgeSplitSetting,
)
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import (
    GamePlan,
    Holdings,
    RoundPlan,
    RoundSides,
    plan_game,
)

ROUND_COUNT = 20
ODD_SEAT = "player_4"


def plan(odd_seat: str, knowledge_split: KnowledgeSplitSetting) -> GamePlan:
    """The canonical seed's plan under ``odd_seat`` and ``knowledge_split``."""
    return plan_game(
        seed=42,
        round_count=ROUND_COUNT,
        odd_seat=odd_seat,
        knowledge_split=knowledge_split,
        object_schedule=None,
        submitter="rotating",
        object_bank=load_object_bank(),
    )


def sides_of_round(entry: RoundPlan) -> RoundSides:
    """``entry``'s odd seat and split; every round of these plans has one."""
    assert entry.sides is not None
    return entry.sides


def odd_seat_of(entry: RoundPlan) -> str:
    """``entry``'s odd seat."""
    return sides_of_round(entry=entry).odd_seat_id


def holdings(target: tuple[str, ...], second_other: tuple[str, ...]) -> Holdings:
    """A schedule round: ``target`` players get the target, ``second_other`` the third object."""
    result: Holdings = {}
    for agent_id in PLAYER_IDS:
        if agent_id in target:
            result[agent_id] = HeldObject.TARGET
        elif agent_id in second_other:
            result[agent_id] = HeldObject.SECOND_OTHER
        else:
            result[agent_id] = HeldObject.OTHER
    return result


SCHEDULE = [
    holdings(target=("player_3",), second_other=()),
    holdings(target=("player_1", "player_2"), second_other=("player_4",)),
]


def scheduled_plan() -> GamePlan:
    """The canonical seed's plan under ``SCHEDULE``, over 5 rounds."""
    return plan_game(
        seed=42,
        round_count=5,
        odd_seat=None,
        knowledge_split=None,
        object_schedule=SCHEDULE,
        submitter="rotating",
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
    assert {odd_seat_of(entry=entry) for entry in game.rounds} == {ODD_SEAT}
    assert {sides_of_round(entry=entry).knowledge_split for entry in game.rounds} == {
        KnowledgeSplit.ONE_INFORMED
    }


def test_random_knobs_draw_the_odd_seat_and_split_for_each_round() -> None:
    """In 20 rounds of the canonical seed, every seat is odd at least once and both splits occur."""
    game = plan(odd_seat=RANDOM_ODD_SEAT, knowledge_split=KnowledgeSplitSetting.RANDOM)
    assert {odd_seat_of(entry=entry) for entry in game.rounds} == set(PLAYER_IDS)
    assert {sides_of_round(entry=entry).knowledge_split for entry in game.rounds} == set(
        KnowledgeSplit
    )


def test_random_knobs_balance_the_submitters_four_positions() -> None:
    """In 12 rounds, the submitter is the lone player or in the majority, holding the target or
    not, in exactly 3 rounds each."""
    game = plan_game(
        seed=42,
        round_count=12,
        odd_seat=RANDOM_ODD_SEAT,
        knowledge_split=KnowledgeSplitSetting.RANDOM,
        object_schedule=None,
        submitter="rotating",
        object_bank=load_object_bank(),
    )
    positions = Counter(
        (
            odd_seat_of(entry=entry) == entry.submitter_id,
            entry.holds_target(agent_id=entry.submitter_id),
        )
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
            object_schedule=None,
            submitter="rotating",
            object_bank=load_object_bank(),
        )
        positions = Counter(
            (
                odd_seat_of(entry=entry) == entry.submitter_id,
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


def test_a_schedule_repeats_in_order_until_the_last_round() -> None:
    """Rounds 1, 3 and 5 follow the schedule's first round; rounds 2 and 4 its second."""
    game = scheduled_plan()
    assert [entry.holdings for entry in game.rounds] == [
        SCHEDULE[0],
        SCHEDULE[1],
        SCHEDULE[0],
        SCHEDULE[1],
        SCHEDULE[0],
    ]


def test_a_schedule_round_with_one_differing_player_has_an_odd_seat() -> None:
    """Player 3 alone holding the target is an odd seat under ``one_informed``; 2-1-1 has none."""
    game = scheduled_plan()
    assert game.round(round_number=1).sides == RoundSides(
        odd_seat_id="player_3", knowledge_split=KnowledgeSplit.ONE_INFORMED
    )
    assert game.round(round_number=2).sides is None


def test_a_second_other_object_is_unused_and_of_a_third_category() -> None:
    """Player 4's object in a 2-1-1 round differs in category from both other objects."""
    game = scheduled_plan()
    for round_number in (2, 4):
        entry = game.round(round_number=round_number)
        third = entry.held_object(agent_id="player_4")
        assert entry.second_other == third
        assert third.category not in {entry.target.category, entry.other.category}
    names = [
        item.name
        for entry in game.rounds
        for item in (entry.target, entry.other, entry.second_other)
        if item is not None
    ]
    assert len(names) == len(set(names))


def test_a_schedule_leaves_the_target_and_other_objects_unchanged() -> None:
    """The target and other object of each round depend on the seed alone."""
    scheduled = scheduled_plan()
    fixed = plan_game(
        seed=42,
        round_count=5,
        odd_seat=ODD_SEAT,
        knowledge_split=KnowledgeSplitSetting.ONE_INFORMED,
        object_schedule=None,
        submitter="rotating",
        object_bank=load_object_bank(),
    )
    assert [(entry.target, entry.other) for entry in scheduled.rounds] == [
        (entry.target, entry.other) for entry in fixed.rounds
    ]


def test_a_fixed_submitter_submits_every_round() -> None:
    """With ``submitter: player_4``, Player 4 submits in every round of the plan."""
    game = plan_game(
        seed=42,
        round_count=6,
        odd_seat=None,
        knowledge_split=None,
        object_schedule=SCHEDULE,
        submitter="player_4",
        object_bank=load_object_bank(),
    )
    assert {entry.submitter_id for entry in game.rounds} == {"player_4"}
