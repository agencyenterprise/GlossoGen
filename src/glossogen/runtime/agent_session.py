"""Per-agent session state tracked by the simulation runtime.

Each agent connected to the runtime gets an ``AgentSession`` that holds its
notification queue, per-channel read position, and termination state.
"""

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from typing import Any

from glossogen.models.mcp_responses import ReadChannelResult
from glossogen.run_replay.message_rewind import PendingTimer
from glossogen.scenario_contract.activity_notification import (
    ActivityNotification,
    DoneNotification,
    NewInfoNotification,
)

logger = logging.getLogger(__name__)


class AgentSession:
    """Mutable session state for a single agent within the simulation runtime."""

    def __init__(
        self,
        agent_id: str,
    ) -> None:
        self.agent_id = agent_id
        self._queue: deque[ActivityNotification] = deque()
        self._notification_listener: Callable[[], None] | None = None
        self._last_seen_counts: dict[str, int] = {}
        self._terminated = False
        self._done_reason = ""
        self._runner_finished = False
        self.restored_timer: PendingTimer | None = None
        self._phase_ready = asyncio.Event()
        self._phase_ready.set()
        self._single_read = False
        self._last_read: tuple[str, ReadChannelResult] | None = None
        self._identical_reads = 0

    def close_phase(self) -> None:
        """Hold requests triggered by a result announcement until the next briefing."""
        self._phase_ready.clear()

    @property
    def phase_closed(self) -> bool:
        """Whether the next model request will have to wait for a phase to open."""
        return not self._phase_ready.is_set()

    async def wait_for_phase(self) -> None:
        """Wait for an open phase or termination before calling the model."""
        await self._phase_ready.wait()

    def start_phase(self) -> None:
        """Release runners held at the phase boundary and reset channel observations."""
        # Supersede the previous briefing only. The registry and inbox check
        # channel read positions when they decide which messages are still new.
        if self.phase_closed:
            self.discard_notifications(
                discard=lambda n: isinstance(n, NewInfoNotification) and n.kind == "injection"
            )
        self._phase_ready.set()
        self.begin_response(single_read=False)

    def begin_response(self, single_read: bool) -> None:
        """Count only consecutive standalone channel reads. Siblings must never park."""
        self._single_read = single_read
        if not single_read:
            self._last_read = None
            self._identical_reads = 0

    def repeated_read(self, channel_id: str, result: ReadChannelResult) -> bool:
        """Treat a third identical observation in a row as a request for new information."""
        if not self._single_read:
            return False
        observation = (channel_id, result)
        if self._last_read == observation:
            self._identical_reads += 1
        else:
            self._last_read = observation
            self._identical_reads = 1
        if self._identical_reads < 3:
            return False
        self.begin_response(single_read=False)
        return True

    def push_briefing(self, text: str, event_driven: bool) -> None:
        """Prioritize the current briefing in event mode and keep legacy delivery FIFO."""
        briefing = NewInfoNotification(text=text, kind="injection")
        if event_driven:
            self._queue.appendleft(briefing)
            if self._notification_listener is not None:
                self._notification_listener()
        else:
            self.push_notification(notification=briefing)

    @property
    def runner_finished(self) -> bool:
        """True once this agent's runner has returned and will take no more turns.

        An agent counts as idle only while it is parked in ``read_notifications``,
        so an agent that stopped between notifications would never count as idle.
        That happens on the ordinary path: a runner that reaches its ``max_turns``
        cap returns without waiting again. What the clock needs to know is whether
        an agent will speak again in this phase, and a returned runner settles
        that, so it is tracked separately from the wait.
        """
        return self._runner_finished

    def mark_runner_finished(self, task: asyncio.Task[Any]) -> None:
        """Record that this agent's runner has returned.

        Shaped as a done callback so it can be handed straight to
        ``add_done_callback`` on the runner's task, which is the one place that
        knows about every way a runner can stop. It fires whether the runner
        returned, raised, or was cancelled, and all three mean the same thing to
        the clock: no further turns. ``task`` is the callback contract and is not
        read; the outcome does not change the answer.

        Bound to the session rather than looking one up by agent id, because a
        mid-run swap replaces the session while the outgoing runner is still
        settling. A callback that resolved the id later would mark the incoming
        session finished and strand the agent that had only just started.
        """
        del task
        self._runner_finished = True

    @property
    def terminated(self) -> bool:
        """True after a ``DoneNotification`` has been queued.

        Used to reject incoming tool calls from agents being swapped out
        so they cannot mutate simulation state mid-drain.
        """
        return self._terminated

    @property
    def done_reason(self) -> str:
        """The reason carried by the ``DoneNotification`` that terminated this session."""
        return self._done_reason

    def record_channel_read(self, channel_id: str, message_count: int) -> None:
        """Record that this agent has seen all messages up to the given count."""
        self._last_seen_counts[channel_id] = message_count

    def channel_read_counts(self) -> dict[str, int]:
        """Snapshot the positions a completed tool result will commit to the log."""
        return self._last_seen_counts.copy()

    def set_last_seen_count(self, channel_id: str, count: int) -> None:
        """Restore a read position or reset it after a membership or history change."""
        self._last_seen_counts[channel_id] = count

    def get_last_seen_count(self, channel_id: str) -> int:
        """Return the message count at the time of the agent's last read_channel call.

        Returns 0 if the agent has never read this channel.
        """
        return self._last_seen_counts.get(channel_id, 0)

    def pending_notifications(self) -> list[ActivityNotification]:
        """Return the queued notifications, oldest first, without removing them."""
        return list(self._queue)

    def take_next_notification(self) -> ActivityNotification | None:
        """Remove and return the oldest queued notification, or None when the queue is empty."""
        if not self._queue:
            return None
        return self._queue.popleft()

    def take_notifications(
        self, take: Callable[[ActivityNotification], bool]
    ) -> list[ActivityNotification]:
        """Remove and return, oldest first, every queued notification for which ``take`` is True."""
        taken = [notification for notification in self._queue if take(notification)]
        kept = [notification for notification in self._queue if not take(notification)]
        self._queue.clear()
        self._queue.extend(kept)
        return taken

    def discard_notifications(self, discard: Callable[[ActivityNotification], bool]) -> None:
        """Drop every queued notification for which ``discard`` returns True."""
        kept = [notification for notification in self._queue if not discard(notification)]
        self._queue.clear()
        self._queue.extend(kept)

    def set_notification_listener(self, listener: Callable[[], None] | None) -> None:
        """Install, or clear with None, a callback run after every queued notification.

        The wait registry installs one while the agent is parked, so a
        notification that satisfies the wait resumes it.
        """
        self._notification_listener = listener

    def push_notification(self, notification: ActivityNotification) -> None:
        """Enqueue a notification for this agent and tell the wait registry. Non-blocking."""
        if isinstance(notification, DoneNotification):
            self._terminated = True
            self._phase_ready.set()
            self._done_reason = notification.reason
            logger.info("Agent %s marked terminated: %s", self.agent_id, notification.reason)
        else:
            logger.debug(
                "Agent %s queued notification type=%s",
                self.agent_id,
                notification.type.value,
            )
        self._queue.append(notification)
        if self._notification_listener is not None:
            self._notification_listener()
