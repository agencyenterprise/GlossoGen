"""Why the publish command refuses to publish.

A run that cannot be published raises ``RunRefused`` with the one reason that
stopped it. Publishing gathers every run's reason, and every other problem it
finds, into one ``PublishRefused``, so the publisher sees the whole list at once.
"""


class RunRefused(Exception):
    """One run cannot be published, for the reason in the message."""


class PublishRefused(Exception):
    """Nothing was published, for each of ``reasons``."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("\n".join(reasons))
        self.reasons = reasons
