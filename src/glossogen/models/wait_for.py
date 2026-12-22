"""What a ``read_notifications`` call waits for before it returns."""

from enum import Enum


class WaitFor(str, Enum):
    """The condition that resumes an agent parked in ``read_notifications``.

    ``ANY`` receives the next notification. ``NEXT_ROUND`` records a
    voluntary finish. In event mode a permitted message also wakes that
    agent. ``MESSAGE`` and the implicit poll timer belong to legacy runs.
    Every wait resumes on a briefing or termination.
    """

    ANY = "any"
    MESSAGE = "message"
    NEXT_ROUND = "next_round"
