"""Which of a round's objects one player is given a description of."""

from enum import StrEnum


class HeldObject(StrEnum):
    """One player's object in one round.

    ``target`` is the object the judge accepts. ``other`` is an object from another
    category. ``second_other`` is a third object, from a category different from both,
    which only an ``object_schedule`` round can hand out.
    """

    TARGET = "target"
    OTHER = "other"
    SECOND_OTHER = "second_other"
