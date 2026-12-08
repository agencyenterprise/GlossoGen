"""Every round's objects, submitter, odd seat and split, fixed by the seed.

Each round draws a target object and an object from another category, and no
object is used twice in a run. Submission rotates through the seats in order,
starting with the first seat in round one. The odd seat and the split come from
the knobs. Either one is the same in every round, or, when its knob is
``random``, drawn for each round in balanced proportions.
"""

import itertools
import random
from typing import NamedTuple

from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, RANDOM_ODD_SEAT
from glossogen.scenarios.persuasion_game.knowledge_split import (
    KnowledgeSplit,
    KnowledgeSplitSetting,
)
from glossogen.scenarios.persuasion_game.object_bank import GameObject


class RoundPlan(NamedTuple):
    """One round's objects, submitter, odd seat and split.

    ``target`` is the object the judge accepts. ``other`` is the object of the
    other category, which the judge never reads.
    """

    round_number: int
    target: GameObject
    other: GameObject
    submitter_id: str
    odd_seat_id: str
    knowledge_split: KnowledgeSplit

    def holds_target(self, agent_id: str) -> bool:
        """Whether ``agent_id`` is given the target's description in this round."""
        is_odd_seat = agent_id == self.odd_seat_id
        if self.knowledge_split == KnowledgeSplit.ONE_INFORMED:
            return is_odd_seat
        return not is_odd_seat

    def held_object(self, agent_id: str) -> GameObject:
        """Return the object ``agent_id`` is given a description of in this round."""
        if self.holds_target(agent_id=agent_id):
            return self.target
        return self.other


class GamePlan(NamedTuple):
    """Every round of a run."""

    rounds: tuple[RoundPlan, ...]

    def round(self, round_number: int) -> RoundPlan:
        """Return the plan for ``round_number``, counted from 1."""
        return self.rounds[round_number - 1]


class RoundSides(NamedTuple):
    """One round's odd seat and split."""

    odd_seat_id: str
    knowledge_split: KnowledgeSplit


def submitter_for(round_number: int) -> str:
    """Return the seat that submits in ``round_number``: seat 1 in round 1, then in turn."""
    return PLAYER_IDS[(round_number - 1) % len(PLAYER_IDS)]


def plan_game(
    seed: int,
    round_count: int,
    odd_seat: str,
    knowledge_split: KnowledgeSplitSetting,
    object_bank: tuple[GameObject, ...],
) -> GamePlan:
    """Draw every round's two objects, odd seat and split from ``seed``.

    The objects come from one random stream and the odd seat and split from a
    second, so a run's objects do not depend on the odd seat and split knobs.
    Raises ``ValueError`` when the bank runs out of unused objects of another
    category before ``round_count`` rounds are drawn.
    """
    object_rng = random.Random(seed)
    unused = list(object_bank)
    object_rng.shuffle(unused)
    sides = draw_sides(
        rng=random.Random(f"persuasion_game sides {seed}"),
        round_count=round_count,
        odd_seat=odd_seat,
        knowledge_split=knowledge_split,
    )
    rounds = tuple(
        _draw_round(round_number=round_number, unused=unused, sides=round_sides)
        for round_number, round_sides in enumerate(sides, start=1)
    )
    return GamePlan(rounds=rounds)


def draw_sides(
    rng: random.Random, round_count: int, odd_seat: str, knowledge_split: KnowledgeSplitSetting
) -> list[RoundSides]:
    """Return every round's odd seat and split, drawing what the knobs leave ``random``.

    A random odd seat is the round's submitter in half of the rounds, and one of
    the other three seats, picked at random, in the other half. A random split is
    ``one_misinformed`` in half of the rounds and ``one_informed`` in the other
    half. When both are random, each of their four combinations covers a quarter
    of the rounds. Every combination covers ``round_count // len(combinations)``
    rounds, and the rounds left over go to distinct combinations picked at random,
    so the combination counts differ by at most one. The rounds are then shuffled.
    """
    seat_options: tuple[bool | None, ...] = (None,)
    if odd_seat == RANDOM_ODD_SEAT:
        seat_options = (True, False)
    split_options = _split_options(knowledge_split=knowledge_split)
    combinations = list(itertools.product(seat_options, split_options))
    pool = combinations * (round_count // len(combinations))
    pool += rng.sample(combinations, round_count % len(combinations))
    rng.shuffle(pool)
    return [
        RoundSides(
            odd_seat_id=_odd_seat_for(
                rng=rng,
                submitter_id=submitter_for(round_number=round_number),
                odd_seat=odd_seat,
                submitter_is_odd=submitter_is_odd,
            ),
            knowledge_split=split,
        )
        for round_number, (submitter_is_odd, split) in enumerate(pool, start=1)
    ]


def _split_options(knowledge_split: KnowledgeSplitSetting) -> tuple[KnowledgeSplit, ...]:
    """Both splits when the knob is ``random``, otherwise the knob's one split."""
    if knowledge_split == KnowledgeSplitSetting.RANDOM:
        return tuple(KnowledgeSplit)
    return (KnowledgeSplit(knowledge_split.value),)


def _odd_seat_for(
    rng: random.Random, submitter_id: str, odd_seat: str, submitter_is_odd: bool | None
) -> str:
    """The round's odd seat: the knob's seat, the submitter, or another seat picked at random."""
    if submitter_is_odd is None:
        return odd_seat
    if submitter_is_odd:
        return submitter_id
    return rng.choice([agent_id for agent_id in PLAYER_IDS if agent_id != submitter_id])


def _draw_round(round_number: int, unused: list[GameObject], sides: RoundSides) -> RoundPlan:
    """Take a target and an object of another category from ``unused``, removing both."""
    if not unused:
        raise ValueError(f"the object bank has no unused object left for round {round_number}")
    target = unused.pop(0)
    other_index = next(
        (index for index, item in enumerate(unused) if item.category != target.category), None
    )
    if other_index is None:
        raise ValueError(
            f"the object bank has no unused object outside the category "
            f"'{target.category}' left for round {round_number}"
        )
    other = unused.pop(other_index)
    return RoundPlan(
        round_number=round_number,
        target=target,
        other=other,
        submitter_id=submitter_for(round_number=round_number),
        odd_seat_id=sides.odd_seat_id,
        knowledge_split=sides.knowledge_split,
    )
