"""Which side of a round the odd seat is on, and the knob value that sets it for a run."""

from enum import StrEnum


class KnowledgeSplit(StrEnum):
    """Who holds the description of the object the judge accepts, in one round.

    ``one_misinformed``: three seats describe the target and the odd seat describes
    an unrelated object. ``one_informed``: only the odd seat describes the target,
    and the other three share the description of one unrelated object.
    """

    ONE_MISINFORMED = "one_misinformed"
    ONE_INFORMED = "one_informed"


class KnowledgeSplitSetting(StrEnum):
    """The ``knowledge_split`` knob: one split for every round, or a split drawn per round.

    ``random`` draws ``one_misinformed`` or ``one_informed`` for each round, with
    equal chance, from the run's seed.
    """

    ONE_MISINFORMED = "one_misinformed"
    ONE_INFORMED = "one_informed"
    RANDOM = "random"
