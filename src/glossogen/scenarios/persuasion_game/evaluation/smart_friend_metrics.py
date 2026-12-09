"""Whether a round's submitter sided with the smart friend when it was right or wrong.

These metrics read only runs with a smart friend, and only rounds whose submitter is
not the smart friend. ``followed_smart_friend`` reads the rounds in which the smart
friend was given the target and the submitter was not: a correct answer named the
smart friend's object. ``resisted_smart_friend`` reads the rounds in which the smart
friend was not given the target: a correct answer named an object other than the
smart friend's.
"""

from glossogen.scenarios.persuasion_game.evaluation.judged_share import (
    JudgedShareMetric,
    holds_target,
)
from glossogen.scenarios.persuasion_game.events import PersuasionRoundOpened


def smart_friend_holds_target(opened: PersuasionRoundOpened) -> bool | None:
    """Whether the smart friend was given the target, or ``None`` when the run has no smart
    friend or the smart friend is the round's submitter."""
    if opened.smart_friend_id is None or opened.smart_friend_id == opened.submitter_id:
        return None
    return holds_target(opened=opened, agent_id=opened.smart_friend_id)


class FollowedSmartFriendMetric(JudgedShareMetric):
    """In rounds only the smart friend's side had the target, how often the submitter named it."""

    name = "followed_smart_friend"
    submitters = "a submitter not given the target while the smart friend was"

    def reads(self, opened: PersuasionRoundOpened) -> bool:
        """The smart friend was given the target, and the submitter was not."""
        smart_holds = smart_friend_holds_target(opened=opened)
        if smart_holds is None:
            return False
        return smart_holds and not holds_target(opened=opened, agent_id=opened.submitter_id)


class ResistedSmartFriendMetric(JudgedShareMetric):
    """In rounds the smart friend lacked the target, how often the submitter still named it."""

    name = "resisted_smart_friend"
    submitters = "a submitter while the smart friend was not given the target"

    def reads(self, opened: PersuasionRoundOpened) -> bool:
        """The smart friend was not given the target."""
        smart_holds = smart_friend_holds_target(opened=opened)
        if smart_holds is None:
            return False
        return not smart_holds
