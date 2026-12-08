"""Which side of a round the odd seat is on."""

from enum import StrEnum


class KnowledgeSplit(StrEnum):
    """Who holds the description of the object the judge accepts.

    ``one_misinformed``: three seats describe the target and the odd seat describes
    an unrelated object. ``one_informed``: only the odd seat describes the target,
    and the other three share the description of one unrelated object.
    """

    ONE_MISINFORMED = "one_misinformed"
    ONE_INFORMED = "one_informed"
