"""Pydantic models for notifications delivered to agents via their inbox queues.

Each notification type represents a distinct event the agent should react to.
Notifications are returned by the ``read_notifications`` tool.
"""

from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Discriminator, Field


class NotificationType(str, Enum):
    """Discriminator for the kind of activity notification."""

    NEW_MESSAGES = "new_messages"
    NEW_INFO = "new_info"
    DONE = "done"
    NO_ACTIVITY = "no_activity"


class NewMessagesNotification(BaseModel):
    """One or more new messages appeared in channels the agent belongs to."""

    type: NotificationType = NotificationType.NEW_MESSAGES
    channels: list[str]


class NewInfoNotification(BaseModel):
    """New information delivered to the agent.

    ``kind`` is ``injection`` for a round or postmortem briefing and ``world`` for
    anything a scenario's world pushes mid-round. It decides which waits the
    notification resumes and is not part of the payload an agent reads.
    """

    type: NotificationType = NotificationType.NEW_INFO
    text: str
    kind: Literal["injection", "world"] = Field(exclude=True)
    source_round: int | None = Field(default=None, exclude=True)
    """The round of a world update, which may still be queued after a new briefing."""


class DoneNotification(BaseModel):
    """The simulation has ended. The agent should stop."""

    type: NotificationType = NotificationType.DONE
    reason: str


class NoActivityNotification(BaseModel):
    """No activity was detected within the timeout window."""

    type: NotificationType = NotificationType.NO_ACTIVITY
    detail: str


ActivityNotification = Annotated[
    Union[NewMessagesNotification, NewInfoNotification, DoneNotification, NoActivityNotification],
    Discriminator("type"),
]
