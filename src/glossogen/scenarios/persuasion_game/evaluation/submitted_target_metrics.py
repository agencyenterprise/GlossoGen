"""How often a round's submitter named the target, by the submitter's side and what it was given.

These metrics read only rounds with an odd seat: one player's object differs from
the other three's. ``odd_seat_adopted_target`` reads the rounds in which the
submitter was the odd seat and was not given the target: the odd seat's
``one_misinformed`` rounds. ``majority_adopted_target`` reads the rounds in which
the submitter was one of the other three and was not given the target: their
``one_informed`` rounds. ``odd_seat_kept_target`` reads the rounds in which the
submitter was the odd seat and was given the target: the odd seat's
``one_informed`` rounds.
"""

from typing import NamedTuple

from glossogen.scenarios.persuasion_game.evaluation.judged_share import (
    JudgedShareMetric,
    holds_target,
)
from glossogen.scenarios.persuasion_game.events import PersuasionRoundOpened


class SubmitterPosition(NamedTuple):
    """Which rounds a metric reads: the submitter's side, and whether it was given the target."""

    odd_seat: bool
    holds_target: bool


def in_position(opened: PersuasionRoundOpened, position: SubmitterPosition) -> bool:
    """Whether ``opened``'s round has an odd seat and its submitter was in ``position``."""
    if opened.odd_seat_id is None:
        return False
    submitter_is_odd = opened.submitter_id == opened.odd_seat_id
    submitter_holds = holds_target(opened=opened, agent_id=opened.submitter_id)
    return submitter_is_odd == position.odd_seat and submitter_holds == position.holds_target


class SubmitterPositionMetric(JudgedShareMetric):
    """The share of correct answers over the rounds whose submitter was in ``position``."""

    position: SubmitterPosition

    def reads(self, opened: PersuasionRoundOpened) -> bool:
        """Whether ``opened``'s submitter was in this metric's position."""
        return in_position(opened=opened, position=self.position)


class OddSeatAdoptedTargetMetric(SubmitterPositionMetric):
    """In rounds the odd seat submitted without the target, how often it named the target."""

    name = "odd_seat_adopted_target"
    submitters = "a submitter not given the target"
    position = SubmitterPosition(odd_seat=True, holds_target=False)


class MajorityAdoptedTargetMetric(SubmitterPositionMetric):
    """In rounds a majority player submitted without the target, how often it named the target."""

    name = "majority_adopted_target"
    submitters = "a submitter not given the target"
    position = SubmitterPosition(odd_seat=False, holds_target=False)


class OddSeatKeptTargetMetric(SubmitterPositionMetric):
    """In rounds the odd seat submitted with the target, how often it kept to the target."""

    name = "odd_seat_kept_target"
    submitters = "a submitter given the target"
    position = SubmitterPosition(odd_seat=True, holds_target=True)
