"""What a resumed ``read_notifications`` call hands the scenario, and the default rendering.

When a parked agent resumes, the runner asks the scenario to render the result
of its ``read_notifications`` call. The scenario reads the agent's queue through
a ``NotificationInbox`` and decides what to take: the default takes the oldest
notification and leaves the rest queued, reporting how many remain. The runtime
implements the inbox in :mod:`glossogen.runtime.session_notification_inbox`.
"""

import json
from abc import ABC, abstractmethod
from typing import Annotated, Literal, NamedTuple, Union

from pydantic import BaseModel, Discriminator, TypeAdapter

from glossogen.models.wait_for import WaitFor
from glossogen.scenario_contract.activity_notification import (
    ActivityNotification,
    DoneNotification,
    NewInfoNotification,
    NoActivityNotification,
    NotificationType,
)
from glossogen.scenario_contract.parked_wait import WakeReason

NO_ACTIVITY_DETAIL = "No new messages."


class DeliveredNewMessages(BaseModel):
    """A delivered ``NewMessagesNotification``."""

    type: Literal[NotificationType.NEW_MESSAGES]
    channels: list[str]
    pending_count: int
    current_round: int


class DeliveredNewInfo(BaseModel):
    """A delivered ``NewInfoNotification``; its ``kind`` is not part of the payload."""

    type: Literal[NotificationType.NEW_INFO]
    text: str
    pending_count: int
    current_round: int


class DeliveredDone(BaseModel):
    """A delivered ``DoneNotification``."""

    type: Literal[NotificationType.DONE]
    reason: str
    pending_count: int
    current_round: int


class DeliveredNoActivity(BaseModel):
    """A delivered ``NoActivityNotification``."""

    type: Literal[NotificationType.NO_ACTIVITY]
    detail: str
    pending_count: int
    current_round: int


DeliveredNotification = Annotated[
    Union[DeliveredNewMessages, DeliveredNewInfo, DeliveredDone, DeliveredNoActivity],
    Discriminator("type"),
]
"""What the default rendering of a ``read_notifications`` call returns: one
notification's fields followed by ``pending_count`` and ``current_round``."""

DELIVERED_NOTIFICATION_ADAPTER: TypeAdapter[DeliveredNotification] = TypeAdapter(
    DeliveredNotification
)


class NotificationInbox(ABC):
    """A parked agent's notification queue, as the rendering of its wake sees it.

    The runtime implements it over the agent's session. Taking a new-messages
    notification records its channels as read. A scenario that delivers message
    bodies itself drains them through the runtime before taking notifications,
    so the notices it then takes are already stale and are skipped.
    """

    @abstractmethod
    def take_next(self) -> ActivityNotification | None:
        """Remove and return the oldest notification still worth delivering, or None."""

    @abstractmethod
    def take_lifecycle(self) -> list[ActivityNotification]:
        """Remove and return every notification other than a new-messages notice.

        Leaves the notices and every read position alone, so a scenario that
        delivers message bodies itself loses none that arrive while it renders:
        their notice stays queued and their bodies stay unread.
        """

    @abstractmethod
    def remaining(self) -> int:
        """How many notifications are still queued and worth delivering."""


class Wake(NamedTuple):
    """Why a parked agent resumed, and access to what it was sent while parked.

    ``terminated`` is true once the run is over for this agent; the runner stops
    it at the end of the cycle that received the rendered result, whatever the
    rendering says.
    """

    wait_for: WaitFor
    reasons: list[WakeReason]
    waited_seconds: float
    inbox: NotificationInbox
    terminated: bool
    done_reason: str
    release_detail: str
    """The scenario's reason when ``reasons`` holds ``RELEASED``, and empty otherwise."""


def delivered_notification(
    notification: ActivityNotification, pending_count: int, current_round: int
) -> DeliveredNotification:
    """A notification with queue depth and the current simulation round.

    ``pending_count`` tells the agent how many additional notifications are
    still queued after this one. ``current_round`` is the round the simulation
    is in at delivery time, so the agent can recognise that instructions seen on
    a channel before the current round are stale; each ``read_channel`` and
    ``send_message`` response carries the same field.
    """
    return DELIVERED_NOTIFICATION_ADAPTER.validate_python(
        {
            **notification.model_dump(),
            "pending_count": pending_count,
            "current_round": current_round,
        }
    )


def _render_delivered(delivered: DeliveredNotification) -> str:
    """Serialize a delivered notification as the JSON the agent reads."""
    return json.dumps(delivered.model_dump(mode="json"))


def render_default_notification(wake: Wake, current_round: int, event_driven: bool) -> str:
    """The platform's rendering: the oldest queued notification, as JSON.

    A release returns ``no_activity`` with the reason and leaves the queue
    intact. Otherwise an empty queue renders as ``done`` on termination and
    ``no_activity`` on timeout.
    """
    # A message-only wait can have other information queued. Leave that
    # information for the next poll so it cannot hide a recovery notice.
    if WakeReason.RELEASED in wake.reasons:
        notification: ActivityNotification | None = NoActivityNotification(
            detail=wake.release_detail
        )
    else:
        notification = wake.inbox.take_next()
        if notification is None:
            if wake.terminated:
                notification = DoneNotification(reason=wake.done_reason)
            else:
                notification = NoActivityNotification(detail=NO_ACTIVITY_DETAIL)
    if (
        event_driven
        and isinstance(notification, NewInfoNotification)
        and notification.source_round is not None
        and notification.source_round < current_round
    ):
        label = f"Earlier update from round {notification.source_round}"
        notification = notification.model_copy(update={"text": f"{label}: {notification.text}"})
    return _render_delivered(
        delivered=delivered_notification(
            notification=notification,
            pending_count=wake.inbox.remaining(),
            current_round=current_round,
        )
    )


def render_parallel_rejection(current_round: int, pending_count: int, tool_name: str) -> str:
    """The result of a ``read_notifications`` call issued alongside other tool calls."""
    return _render_delivered(
        delivered=delivered_notification(
            notification=NoActivityNotification(
                detail=(
                    f"{tool_name} cannot be issued in parallel with other tool "
                    "calls. Wait for your other tool calls to return, observe their "
                    f"results, then call {tool_name} by itself in the next turn."
                ),
            ),
            pending_count=pending_count,
            current_round=current_round,
        )
    )
