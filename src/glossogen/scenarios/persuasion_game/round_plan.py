"""Every round's objects, submitter, and which player is given which object, fixed by the seed.

Each round draws a target object and an object from another category, and no
object is used twice in a run. The ``submitter`` knob names the player who submits
every round, or is ``rotating``: submission then rotates through the seats in
order, starting with the first seat in round one. Who is given which object comes from
the knobs in one of two ways:

- ``odd_seat`` and ``knowledge_split``: one player, the odd seat, is given a
  different object from the other three. Either knob is the same in every round,
  or, when it is ``random``, drawn for each round in balanced proportions.
- ``object_schedule``: a list of rounds, each naming every player's object,
  repeated in order until the run's last round. A schedule round can give a
  third object, from a category different from the other two.
"""

import itertools
import random
from collections import Counter
from typing import NamedTuple

from glossogen.scenarios.persuasion_game.held_object import HeldObject
from glossogen.scenarios.persuasion_game.ids import (
    PLAYER_IDS,
    RANDOM_ODD_SEAT,
    ROTATING_SUBMITTER,
)
from glossogen.scenarios.persuasion_game.knowledge_split import (
    KnowledgeSplit,
    KnowledgeSplitSetting,
)
from glossogen.scenarios.persuasion_game.object_bank import GameObject

Holdings = dict[str, HeldObject]
"""Every player's object in one round, by agent id."""


class RoundSides(NamedTuple):
    """One round's odd seat and split."""

    odd_seat_id: str
    knowledge_split: KnowledgeSplit


class RoundPlan(NamedTuple):
    """One round's objects, submitter, and who is given which object.

    ``target`` is the object the judge accepts. ``other`` is the object of another
    category, and ``second_other`` a third object when the round gives one; the
    judge reads neither. ``sides`` is the round's odd seat and split when one player
    holds one object and the other three share another, and ``None`` otherwise.
    """

    round_number: int
    target: GameObject
    other: GameObject
    second_other: GameObject | None
    submitter_id: str
    holdings: Holdings
    sides: RoundSides | None

    def holds_target(self, agent_id: str) -> bool:
        """Whether ``agent_id`` is given the target's description in this round."""
        return self.holdings[agent_id] == HeldObject.TARGET

    def held_object(self, agent_id: str) -> GameObject:
        """Return the object ``agent_id`` is given a description of in this round."""
        held = self.holdings[agent_id]
        if held == HeldObject.TARGET:
            return self.target
        if held == HeldObject.OTHER:
            return self.other
        if self.second_other is None:
            raise ValueError(f"round {self.round_number} gives no second other object")
        return self.second_other


class GamePlan(NamedTuple):
    """Every round of a run."""

    rounds: tuple[RoundPlan, ...]

    def round(self, round_number: int) -> RoundPlan:
        """Return the plan for ``round_number``, counted from 1."""
        return self.rounds[round_number - 1]


class ObjectPair(NamedTuple):
    """A round's target and the object of another category."""

    target: GameObject
    other: GameObject


def submitter_for(round_number: int, submitter: str) -> str:
    """Return who submits in ``round_number``: ``submitter``, or, when it is ``rotating``,
    seat 1 in round 1 and then each seat in turn."""
    if submitter != ROTATING_SUBMITTER:
        return submitter
    return PLAYER_IDS[(round_number - 1) % len(PLAYER_IDS)]


def plan_game(
    seed: int,
    round_count: int,
    odd_seat: str | None,
    knowledge_split: KnowledgeSplitSetting | None,
    object_schedule: list[Holdings] | None,
    submitter: str,
    object_bank: tuple[GameObject, ...],
) -> GamePlan:
    """Draw every round's objects and decide who is given which, from ``seed`` and the knobs.

    The target and other object of every round come from one random stream, drawn
    before anything else, so they depend on ``seed`` alone. A schedule round's
    second other object comes from the objects left after that. Raises
    ``ValueError`` when the bank runs out of suitable unused objects.
    """
    object_rng = random.Random(seed)
    unused = list(object_bank)
    object_rng.shuffle(unused)
    pairs = [_draw_pair(round_number=number, unused=unused) for number in range(1, round_count + 1)]
    holdings = round_holdings(
        seed=seed,
        round_count=round_count,
        odd_seat=odd_seat,
        knowledge_split=knowledge_split,
        object_schedule=object_schedule,
        submitter=submitter,
    )
    rounds = tuple(
        _round_plan(
            round_number=number,
            pair=pair,
            holdings=round_holding,
            submitter=submitter,
            unused=unused,
        )
        for number, (pair, round_holding) in enumerate(zip(pairs, holdings), start=1)
    )
    return GamePlan(rounds=rounds)


def round_holdings(
    seed: int,
    round_count: int,
    odd_seat: str | None,
    knowledge_split: KnowledgeSplitSetting | None,
    object_schedule: list[Holdings] | None,
    submitter: str,
) -> list[Holdings]:
    """Every round's holdings: the schedule's, repeated, or those of the odd seat and split."""
    if object_schedule is not None:
        return [object_schedule[index % len(object_schedule)] for index in range(round_count)]
    if odd_seat is None or knowledge_split is None:
        raise ValueError("odd_seat and knowledge_split are required without an object_schedule")
    sides = draw_sides(
        rng=random.Random(f"persuasion_game sides {seed}"),
        round_count=round_count,
        odd_seat=odd_seat,
        knowledge_split=knowledge_split,
        submitter=submitter,
    )
    return [holdings_for(sides=round_sides) for round_sides in sides]


def holdings_for(sides: RoundSides) -> Holdings:
    """Every player's object when ``sides.odd_seat_id`` is odd under ``sides.knowledge_split``."""
    odd_holds = HeldObject.OTHER
    majority_holds = HeldObject.TARGET
    if sides.knowledge_split == KnowledgeSplit.ONE_INFORMED:
        odd_holds = HeldObject.TARGET
        majority_holds = HeldObject.OTHER
    holdings: Holdings = {}
    for agent_id in PLAYER_IDS:
        if agent_id == sides.odd_seat_id:
            holdings[agent_id] = odd_holds
        else:
            holdings[agent_id] = majority_holds
    return holdings


def sides_of(holdings: Holdings) -> RoundSides | None:
    """The odd seat and split when one player's object differs from the other three's."""
    counts = Counter(holdings.values())
    if len(counts) != 2 or sorted(counts.values()) != [1, len(PLAYER_IDS) - 1]:
        return None
    odd_seat_id = next(agent_id for agent_id, held in holdings.items() if counts[held] == 1)
    if holdings[odd_seat_id] == HeldObject.TARGET:
        return RoundSides(odd_seat_id=odd_seat_id, knowledge_split=KnowledgeSplit.ONE_INFORMED)
    return RoundSides(odd_seat_id=odd_seat_id, knowledge_split=KnowledgeSplit.ONE_MISINFORMED)


def draw_sides(
    rng: random.Random,
    round_count: int,
    odd_seat: str,
    knowledge_split: KnowledgeSplitSetting,
    submitter: str,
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
                submitter_id=submitter_for(round_number=round_number, submitter=submitter),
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


def _draw_pair(round_number: int, unused: list[GameObject]) -> ObjectPair:
    """Take a target and an object of another category from ``unused``, removing both."""
    if not unused:
        raise ValueError(f"the object bank has no unused object left for round {round_number}")
    target = unused.pop(0)
    other = _take_outside(unused=unused, categories={target.category}, round_number=round_number)
    return ObjectPair(target=target, other=other)


def _take_outside(unused: list[GameObject], categories: set[str], round_number: int) -> GameObject:
    """Take the first unused object whose category is none of ``categories``, removing it."""
    index = next(
        (index for index, item in enumerate(unused) if item.category not in categories), None
    )
    if index is None:
        raise ValueError(
            f"the object bank has no unused object outside the categories "
            f"{', '.join(sorted(categories))} left for round {round_number}"
        )
    return unused.pop(index)


def _round_plan(
    round_number: int,
    pair: ObjectPair,
    holdings: Holdings,
    submitter: str,
    unused: list[GameObject],
) -> RoundPlan:
    """Build one round, taking a second other object from ``unused`` when ``holdings`` needs one."""
    second_other: GameObject | None = None
    if HeldObject.SECOND_OTHER in holdings.values():
        second_other = _take_outside(
            unused=unused,
            categories={pair.target.category, pair.other.category},
            round_number=round_number,
        )
    return RoundPlan(
        round_number=round_number,
        target=pair.target,
        other=pair.other,
        second_other=second_other,
        submitter_id=submitter_for(round_number=round_number, submitter=submitter),
        holdings=holdings,
        sides=sides_of(holdings=holdings),
    )
