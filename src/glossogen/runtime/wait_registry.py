"""Agents parked in ``read_notifications`` and the conditions that resume them.

The runner answers a ``read_notifications`` call by registering the agent here
and awaiting the wait. While parked, the agent makes no model request.

Every wake condition is evaluated against the agent's notification queue, never
against an edge signal that could have fired before the wait was registered.
Registration therefore checks the conditions first and resumes at once if any
already holds, which rules out a lost wake-up between the agent's last tool
result and its wait. After that, the session's notification listener
re-evaluates the wait each time a notification is queued.

Each registered wait resumes at most once, with the reasons that held when it
was first found satisfied; a notification queued after that is left for the
rendering to deliver. A scenario can also resume a parked agent itself through
``release``, with a reason the agent reads, which is how a team parked on each
other's messages is told that nobody is going to write.
"""

import asyncio
import itertools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from glossogen.models.event import WaitRegistered
from glossogen.models.wait_for import WaitFor
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.channel_router import ChannelRouter
from glossogen.scenario_contract.activity_notification import (
    ActivityNotification,
    NewInfoNotification,
    NewMessagesNotification,
)
from glossogen.scenario_contract.parked_wait import ParkedWait, WakeReason

logger = logging.getLogger(__name__)

CancelTimer = Callable[[], None]
ScheduleWaitTimeout = Callable[[str, float, Callable[[], None]], CancelTimer]
"""Arm a timer for ``agent_id`` that runs ``fire`` after ``timeout_s``; returns a cancel.

The scenario supplies it, so a scenario that simulates time can count virtual
seconds, and a test can fire the timer itself instead of waiting.
"""

AgentTransition = Callable[[str], None]
"""Told the agent id when that agent parks or resumes."""


class WakeSignal(NamedTuple):
    """The reasons a wait resumed and how long the agent was parked.

    ``release_detail`` is the scenario's reason when the wake is a release,
    and empty otherwise.
    """

    reasons: list[WakeReason]
    waited_seconds: float
    release_detail: str


@dataclass
class RegisteredWait:
    """One parked agent: what it waits for, its deadline and the future the runner awaits."""

    wait_id: str
    agent_id: str
    wait_for: WaitFor
    deadline_s: float | None
    explicit_timeout: bool
    registered_at: float
    future: asyncio.Future[WakeSignal]
    cancel_timer: CancelTimer | None
    parked: bool
    """True from ``on_park`` until ``on_resume``, so the two hooks always pair."""

    @property
    def resumed(self) -> bool:
        """True once a wake signal has been delivered or the wait was cancelled."""
        return self.future.done()


def is_stale_message_notice(
    notification: ActivityNotification,
    session: AgentSession,
    channel_router: ChannelRouter,
) -> bool:
    """True when no channel in this notice has unread history the agent can access."""
    if not isinstance(notification, NewMessagesNotification):
        return False
    return not any(
        channel_router.has_unread_messages(
            channel_id=channel_id,
            agent_id=session.agent_id,
            seen_count=session.get_last_seen_count(channel_id=channel_id),
        )
        for channel_id in notification.channels
    )


def wait_deadline(
    wait_for: WaitFor, timeout_s: float | None, default_any_timeout_s: float | None
) -> float | None:
    """The seconds after which a wait times out, or None for no deadline.

    An explicit ``timeout_s`` wins. Otherwise ``any`` uses the scenario's
    ``default_any_timeout_s``, and the other kinds have no deadline.
    """
    if timeout_s is not None:
        return timeout_s
    if wait_for is WaitFor.ANY:
        return default_any_timeout_s
    return None


class WaitRegistry:
    """Registers waits, evaluates their conditions, and resumes each at most once."""

    def __init__(
        self,
        channel_router: ChannelRouter,
        session_for: Callable[[str], AgentSession],
        default_any_timeout_s: Callable[[], float | None],
        schedule_wait_timeout: ScheduleWaitTimeout,
        clock: Callable[[], float],
        on_park: AgentTransition,
        on_resume: AgentTransition,
        reversible_finish: bool,
    ) -> None:
        """``session_for`` resolves an agent's current session, which an in-run swap
        replaces. ``on_park`` runs once a wait is installed and nothing satisfies it
        yet; ``on_resume`` runs as such a wait resumes. A wait satisfied at
        registration never parks, so neither runs for it.
        """
        self._reversible_finish = reversible_finish
        self._channel_router = channel_router
        self._session_for = session_for
        self._default_any_timeout_s = default_any_timeout_s
        self._schedule_wait_timeout = schedule_wait_timeout
        self._clock = clock
        self._on_park = on_park
        self._on_resume = on_resume
        self._waits_by_agent: dict[str, RegisteredWait] = {}
        self._wait_ids = itertools.count(1)

    def continue_ids(self, count: int) -> None:
        """Keep new wait ids distinct from those in the resumed log."""
        self._wait_ids = itertools.count(count + 1)

    def register(
        self,
        agent_id: str,
        wait_for: WaitFor,
        deadline_s: float | None,
        restored_timer: WaitRegistered | None,
    ) -> RegisteredWait:
        """Park ``agent_id`` until a condition of ``wait_for`` holds or ``deadline_s`` passes.

        ``deadline_s`` is the timeout requested by the agent. When absent,
        plain polls get the scenario's fallback timeout, which allows idle
        detection. The conditions are checked before the wait is installed; one that already
        holds resumes the returned wait immediately. An agent may hold one pending
        wait at a time.
        """
        existing = self._waits_by_agent.get(agent_id)
        if existing is not None and not existing.resumed:
            raise ValueError(f"Agent '{agent_id}' already has a pending wait {existing.wait_id}")
        # Only an agent-requested timer prevents the quiet-period idle check.
        # A plain poll's fallback timer can be interrupted when everyone waits.
        explicit_timeout = deadline_s is not None
        deadline_s = wait_deadline(
            wait_for=wait_for,
            timeout_s=deadline_s,
            default_any_timeout_s=self._default_any_timeout_s(),
        )
        now = self._clock()
        registered_at = now
        timer_delay = deadline_s
        if restored_timer is None:
            wait_id = f"wait-{next(self._wait_ids)}"
        else:
            wait_id = restored_timer.wait_id
            if (
                restored_timer.virtual_deadline_s is not None
                and restored_timer.deadline_s is not None
            ):
                # Keep the original start for the logged duration and the
                # scenario's wake, but arm only the unelapsed part of the wait.
                registered_at = restored_timer.virtual_deadline_s - restored_timer.deadline_s
                timer_delay = max(0.0, restored_timer.virtual_deadline_s - now)
        wait = RegisteredWait(
            explicit_timeout=explicit_timeout,
            wait_id=wait_id,
            agent_id=agent_id,
            wait_for=wait_for,
            deadline_s=deadline_s,
            registered_at=registered_at,
            future=asyncio.get_running_loop().create_future(),
            cancel_timer=None,
            parked=False,
        )
        self._waits_by_agent[agent_id] = wait
        reasons = self._satisfied_reasons(wait=wait)
        if reasons:
            self._resume(wait=wait, reasons=reasons, release_detail="")
            return wait
        self._session_for(agent_id).set_notification_listener(
            listener=lambda: self._publish_to(wait=wait)
        )
        # The timer is armed before the scenario hears of the park: a scenario
        # clock may advance once an agent parks, and the deadline has to be on
        # the clock before that. A clock that fires the timer from inside the
        # arming call resumes the wait at once, and then nothing parked.
        if timer_delay is not None:
            cancel_timer = self._schedule_wait_timeout(
                agent_id,
                timer_delay,
                lambda: self._resume(wait=wait, reasons=[WakeReason.TIMEOUT], release_detail=""),
            )
            if wait.future.done():
                return wait
            wait.cancel_timer = cancel_timer
        wait.parked = True
        self._on_park(agent_id)
        return wait

    def pending_wait(self, agent_id: str) -> RegisteredWait | None:
        """The agent's wait that has not resumed yet, or None when it is not parked."""
        wait = self._waits_by_agent.get(agent_id)
        if wait is None or wait.resumed:
            return None
        return wait

    def parked_waits(self) -> dict[str, ParkedWait]:
        """Every parked agent's wait, by agent id."""
        return {
            agent_id: ParkedWait(wait_for=wait.wait_for, deadline_s=wait.deadline_s)
            for agent_id, wait in self._waits_by_agent.items()
            if not wait.resumed
        }

    def release(self, agent_id: str, detail: str) -> bool:
        """Resume ``agent_id``'s wait with ``RELEASED`` and ``detail`` as the reason.

        Returns False when the agent is not parked. A release from inside
        ``on_park`` resumes the wait being registered.
        """
        wait = self.pending_wait(agent_id=agent_id)
        if wait is None:
            return False
        self._resume(wait=wait, reasons=[WakeReason.RELEASED], release_detail=detail)
        return True

    def cancel(self, wait: RegisteredWait) -> None:
        """Drop ``wait`` without a wake signal, as when its runner is cancelled.

        Removes its listener and timer, and tells the scenario the agent is no
        longer parked if it was.
        """
        if self._waits_by_agent.get(wait.agent_id) is wait:
            del self._waits_by_agent[wait.agent_id]
        self._detach(wait=wait)
        if not wait.future.done():
            wait.future.cancel()
        self._unpark(wait=wait)

    def _publish_to(self, wait: RegisteredWait) -> None:
        """Resume ``wait`` if any of its conditions holds now."""
        if wait.resumed:
            return
        reasons = self._satisfied_reasons(wait=wait)
        if reasons:
            self._resume(wait=wait, reasons=reasons, release_detail="")

    def _satisfied_reasons(self, wait: RegisteredWait) -> list[WakeReason]:
        """Every wake condition that holds for ``wait`` right now.

        New-message notices for channels the agent has already read are dropped
        from the queue first: they announce nothing the agent has not seen.
        """
        session = self._session_for(wait.agent_id)
        session.discard_notifications(
            discard=lambda notification: is_stale_message_notice(
                notification=notification,
                session=session,
                channel_router=self._channel_router,
            )
        )
        queued = session.pending_notifications()
        reasons: list[WakeReason] = []
        if session.terminated:
            reasons.append(WakeReason.DONE)
        has_injection = any(
            isinstance(notification, NewInfoNotification) and notification.kind == "injection"
            for notification in queued
        )
        has_message = any(
            isinstance(notification, NewMessagesNotification) for notification in queued
        )
        if wait.wait_for is WaitFor.ANY and queued:
            reasons.append(WakeReason.NEW_NOTIFICATION)
        if has_message and (
            wait.wait_for is WaitFor.MESSAGE
            or (self._reversible_finish and wait.wait_for is WaitFor.NEXT_ROUND)
        ):
            reasons.append(WakeReason.NEW_MESSAGE)
        if wait.wait_for is not WaitFor.ANY and has_injection:
            reasons.append(WakeReason.NEXT_ROUND)
        return reasons

    def _resume(self, wait: RegisteredWait, reasons: list[WakeReason], release_detail: str) -> None:
        """Deliver the wake signal once; later calls for the same wait are no-ops."""
        if wait.future.done():
            return
        self._detach(wait=wait)
        self._waits_by_agent.pop(wait.agent_id, None)
        signal = WakeSignal(
            reasons=reasons,
            waited_seconds=self._clock() - wait.registered_at,
            release_detail=release_detail,
        )
        wait.future.set_result(signal)
        self._unpark(wait=wait)
        logger.info(
            "Agent %s wait %s (%s) resumed after %.1fs: %s",
            wait.agent_id,
            wait.wait_id,
            wait.wait_for.value,
            signal.waited_seconds,
            [reason.value for reason in reasons],
        )

    def _unpark(self, wait: RegisteredWait) -> None:
        """Run ``on_resume`` once for a wait that parked."""
        if wait.parked:
            wait.parked = False
            self._on_resume(wait.agent_id)

    def _detach(self, wait: RegisteredWait) -> None:
        """Remove the listener and timer a pending wait installed."""
        self._session_for(wait.agent_id).set_notification_listener(listener=None)
        if wait.cancel_timer is not None:
            wait.cancel_timer()
            wait.cancel_timer = None
