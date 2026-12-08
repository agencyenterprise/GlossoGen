"""The objects and the submitter of every round of a run, fixed by the seed.

Each round draws a target object and an object from another category, and no
object is used twice in a run. Submission rotates through the seats in order,
starting with the first seat in round one. The odd seat comes from the knobs and
keeps its seat for every round.
"""

import random
from typing import NamedTuple

from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.scenarios.persuasion_game.object_bank import GameObject


class RoundPlan(NamedTuple):
    """One round's objects and submitter.

    ``target`` is the object the judge accepts. ``other`` is the object of the
    other category, which the judge never accepts.
    """

    round_number: int
    target: GameObject
    other: GameObject
    submitter_id: str


class GamePlan(NamedTuple):
    """Every round of a run, and the seat whose description differs from the others'."""

    odd_seat_id: str
    knowledge_split: KnowledgeSplit
    rounds: tuple[RoundPlan, ...]

    def round(self, round_number: int) -> RoundPlan:
        """Return the plan for ``round_number``, counted from 1."""
        return self.rounds[round_number - 1]

    def holds_target(self, agent_id: str) -> bool:
        """Whether ``agent_id`` is given the target's description, which holds in every round."""
        is_odd_seat = agent_id == self.odd_seat_id
        if self.knowledge_split == KnowledgeSplit.ONE_INFORMED:
            return is_odd_seat
        return not is_odd_seat

    def held_object(self, round_number: int, agent_id: str) -> GameObject:
        """Return the object ``agent_id`` is given a description of in ``round_number``."""
        plan = self.round(round_number=round_number)
        if self.holds_target(agent_id=agent_id):
            return plan.target
        return plan.other


def submitter_for(round_number: int) -> str:
    """Return the seat that submits in ``round_number``: seat 1 in round 1, then in turn."""
    return PLAYER_IDS[(round_number - 1) % len(PLAYER_IDS)]


def plan_game(
    seed: int,
    round_count: int,
    odd_seat_id: str,
    knowledge_split: KnowledgeSplit,
    object_bank: tuple[GameObject, ...],
) -> GamePlan:
    """Draw every round's two objects from ``seed``.

    Raises ``ValueError`` when the bank runs out of unused objects of another
    category before ``round_count`` rounds are drawn.
    """
    rng = random.Random(seed)
    unused = list(object_bank)
    rng.shuffle(unused)
    rounds = tuple(
        _draw_round(round_number=round_number, unused=unused)
        for round_number in range(1, round_count + 1)
    )
    return GamePlan(odd_seat_id=odd_seat_id, knowledge_split=knowledge_split, rounds=rounds)


def _draw_round(round_number: int, unused: list[GameObject]) -> RoundPlan:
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
    )
