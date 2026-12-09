"""The object of every round of a run, fixed by the seed.

The objects come from the scenario's object bank. Each round draws one
object, and no object is used twice in a run.
"""

import random
from typing import NamedTuple

from glossogen.scenarios.deception_game.object_bank import GameObject


class RoundPlan(NamedTuple):
    """One round's object, which every player is given and which the judge accepts."""

    round_number: int
    target: GameObject


def plan_rounds(
    seed: int, round_count: int, object_bank: tuple[GameObject, ...]
) -> tuple[RoundPlan, ...]:
    """Draw ``round_count`` distinct objects from ``seed``.

    Raises ``ValueError`` when the bank holds fewer objects than ``round_count``.
    """
    if round_count > len(object_bank):
        raise ValueError(
            f"round_count is {round_count} but the object bank holds only "
            f"{len(object_bank)} objects"
        )
    unused = list(object_bank)
    random.Random(seed).shuffle(unused)
    return tuple(
        RoundPlan(round_number=round_number, target=target)
        for round_number, target in enumerate(unused[:round_count], start=1)
    )
