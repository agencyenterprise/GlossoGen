"""The wait registry: conditions are read from the queue, and each wait resumes once."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from glossogen.models.channel import Channel
from glossogen.models.event import WaitRegistered
from glossogen.models.message import SimulationMessage
from glossogen.models.wait_for import WaitFor
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.channel_router import ChannelRouter
from glossogen.runtime.session_notification_inbox import SessionNotificationInbox
from glossogen.runtime.wait_registry import WaitRegistry, wait_deadline
from glossogen.scenario_contract.activity_notification import (
    DoneNotification,
    NewInfoNotification,
    NewMessagesNotification,
)
from glossogen.scenario_contract.notification_delivery import Wake, render_default_notification
from glossogen.scenario_contract.parked_wait import (
    DEFAULT_ANY_TIMEOUT_SECONDS,
    ParkedWait,
    WakeReason,
)

CHANNEL = "link"


class ManualTimer:
    """A timer the test fires by hand, so no test waits for real time."""

    def __init__(self) -> None:
        self.scheduled: list[tuple[str, float, Callable[[], None]]] = []
        self.cancelled = 0

    def schedule(
        self, agent_id: str, timeout_s: float, fire: Callable[[], None]
    ) -> Callable[[], None]:
        self.scheduled.append((agent_id, timeout_s, fire))

        def cancel() -> None:
            self.cancelled += 1

        return cancel

    def fire_all(self) -> None:
        for _agent_id, _timeout_s, fire in list(self.scheduled):
            fire()


class Fixture:
    """One channel, two sessions, and a registry over them with a hand-driven clock."""

    def __init__(self, reversible_finish: bool) -> None:
        self.router = ChannelRouter(
            channels=[Channel(channel_id=CHANNEL, name="link", member_agent_ids=["a", "b"])]
        )
        self.sessions = {"a": AgentSession(agent_id="a"), "b": AgentSession(agent_id="b")}
        self.timer = ManualTimer()
        self.now = 100.0
        self.parked: list[str] = []
        self.resumed: list[str] = []
        self.registry = WaitRegistry(
            channel_router=self.router,
            reversible_finish=reversible_finish,
            session_for=lambda agent_id: self.sessions[agent_id],
            default_any_timeout_s=lambda: None,
            schedule_wait_timeout=self.timer.schedule,
            clock=lambda: self.now,
            on_park=self.parked.append,
            on_resume=self.resumed.append,
        )

    def post_from_b(self, text: str) -> None:
        """Append a message from ``b`` and tell ``a``, as ``send_message`` does."""
        self.router.append_message(
            message=SimulationMessage(
                message_id=f"m{self.router.get_message_count(channel_id=CHANNEL) + 1}",
                channel_id=CHANNEL,
                sender_agent_id="b",
                sender_display_name="b",
                text=text,
                timestamp=datetime.now(tz=UTC),
                round_number=1,
            )
        )
        self.sessions["a"].push_notification(
            notification=NewMessagesNotification(channels=[CHANNEL])
        )


async def test_an_any_wait_resumes_at_once_when_a_notification_is_already_queued() -> None:
    fixture = Fixture(reversible_finish=False)
    fixture.sessions["a"].push_notification(
        notification=NewInfoNotification(text="briefing", kind="injection")
    )
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
    )
    signal = await wait.future
    assert signal.reasons == [WakeReason.NEW_NOTIFICATION]
    assert fixture.parked == []


async def test_an_any_wait_resumes_on_a_later_notification() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
    )
    assert fixture.registry.pending_wait(agent_id="a") is wait
    fixture.sessions["a"].push_notification(
        notification=NewInfoNotification(text="budget at 75%", kind="world")
    )
    signal = await wait.future
    assert signal.reasons == [WakeReason.NEW_NOTIFICATION]
    assert fixture.registry.pending_wait(agent_id="a") is None
    assert fixture.parked == ["a"]
    assert fixture.resumed == ["a"]


async def test_a_message_wait_ignores_world_info_and_resumes_on_a_message() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    fixture.sessions["a"].push_notification(
        notification=NewInfoNotification(text="budget at 75%", kind="world")
    )
    assert not wait.resumed
    fixture.post_from_b(text="column one is mine")
    signal = await wait.future
    assert signal.reasons == [WakeReason.NEW_MESSAGE]


async def test_a_message_wait_resumes_on_the_next_injection() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    fixture.sessions["a"].push_notification(
        notification=NewInfoNotification(text="round 2", kind="injection")
    )
    signal = await wait.future
    assert signal.reasons == [WakeReason.NEXT_ROUND]


async def test_a_next_round_wait_ignores_messages_and_resumes_on_the_next_injection() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.NEXT_ROUND, deadline_s=None, restored_timer=None
    )
    fixture.post_from_b(text="are you there")
    assert not wait.resumed
    fixture.sessions["a"].push_notification(
        notification=NewInfoNotification(text="round 2", kind="injection")
    )
    signal = await wait.future
    assert signal.reasons == [WakeReason.NEXT_ROUND]


@pytest.mark.parametrize("change", ["read", "removed", "hidden"])
async def test_stale_channel_alerts_do_not_wake_an_agent_in_a_new_phase(change: str) -> None:
    fixture = Fixture(reversible_finish=True)
    session = fixture.sessions["a"]
    fixture.post_from_b(text="hello")
    session.close_phase()
    if change == "read":
        session.record_channel_read(channel_id=CHANNEL, message_count=1)
    elif change == "removed":
        fixture.router.update_membership(channel_id=CHANNEL, member_agent_ids=["b"])
    else:
        fixture.router.apply_replacement_visibility(
            agent_id="a", per_channel_join_index={CHANNEL: 1}
        )
    session.start_phase()
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
    )
    assert not wait.resumed
    assert fixture.sessions["a"].pending_notifications() == []


@pytest.mark.parametrize("wait_for", list(WaitFor))
async def test_done_resumes_every_kind_of_wait(wait_for: WaitFor) -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=wait_for, deadline_s=None, restored_timer=None
    )
    fixture.sessions["a"].push_notification(notification=DoneNotification(reason="run over"))
    signal = await wait.future
    assert WakeReason.DONE in signal.reasons


async def test_a_deadline_resumes_through_the_scenario_timer_and_reports_the_wait() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=30.0, restored_timer=None
    )
    assert [(agent, seconds) for agent, seconds, _fire in fixture.timer.scheduled] == [("a", 30.0)]
    fixture.now = 130.0
    fixture.timer.fire_all()
    signal = await wait.future
    assert signal.reasons == [WakeReason.TIMEOUT]
    assert signal.waited_seconds == 30.0


async def test_a_wait_resumed_by_a_notification_cancels_its_timer() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=30.0, restored_timer=None
    )
    fixture.post_from_b(text="done")
    await wait.future
    assert fixture.timer.cancelled == 1
    fixture.timer.fire_all()
    assert (await wait.future).reasons == [WakeReason.NEW_MESSAGE]


async def test_an_agent_holds_one_pending_wait_at_a_time() -> None:
    fixture = Fixture(reversible_finish=False)
    fixture.registry.register(
        agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
    )
    with pytest.raises(ValueError, match="already has a pending wait"):
        fixture.registry.register(
            agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
        )


def test_any_takes_the_scenarios_default_and_the_others_have_none() -> None:
    default = DEFAULT_ANY_TIMEOUT_SECONDS
    assert wait_deadline(wait_for=WaitFor.ANY, timeout_s=None, default_any_timeout_s=default) == (
        default
    )
    assert wait_deadline(wait_for=WaitFor.ANY, timeout_s=None, default_any_timeout_s=None) is None
    assert (
        wait_deadline(wait_for=WaitFor.MESSAGE, timeout_s=None, default_any_timeout_s=default)
        is None
    )
    assert (
        wait_deadline(wait_for=WaitFor.NEXT_ROUND, timeout_s=5.0, default_any_timeout_s=default)
        == 5.0
    )


async def test_cancelling_a_parked_wait_removes_its_timer_and_listener_and_unparks() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=30.0, restored_timer=None
    )
    waiter = asyncio.ensure_future(wait.future)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert wait.future.cancelled()
    fixture.registry.cancel(wait=wait)
    assert fixture.timer.cancelled == 1
    assert fixture.resumed == ["a"]
    assert fixture.registry.pending_wait(agent_id="a") is None
    fixture.post_from_b(text="too late")
    assert fixture.resumed == ["a"]
    assert fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    ).future.done()


def test_taking_lifecycle_leaves_message_notices_and_read_positions_alone() -> None:
    fixture = Fixture(reversible_finish=False)
    fixture.post_from_b(text="unread")
    briefing = NewInfoNotification(text="round 2", kind="injection")
    fixture.sessions["a"].push_notification(notification=briefing)
    inbox = SessionNotificationInbox(session=fixture.sessions["a"], channel_router=fixture.router)
    assert inbox.take_lifecycle() == [briefing]
    assert fixture.sessions["a"].get_last_seen_count(channel_id=CHANNEL) == 0
    assert fixture.sessions["a"].pending_notifications() == [
        NewMessagesNotification(channels=[CHANNEL])
    ]


async def test_a_release_resumes_the_wait_with_the_scenarios_reason() -> None:
    fixture = Fixture(reversible_finish=False)
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    fixture.now = 130.0
    assert fixture.registry.release(agent_id="a", detail="Nobody is going to write first.")
    signal = await wait.future
    assert signal.reasons == [WakeReason.RELEASED]
    assert signal.release_detail == "Nobody is going to write first."
    assert signal.waited_seconds == 30.0
    assert fixture.resumed == ["a"]
    assert fixture.registry.pending_wait(agent_id="a") is None


def test_a_recovery_notice_leaves_queued_world_updates_for_the_next_poll() -> None:
    fixture = Fixture(reversible_finish=False)
    update = NewInfoNotification(text="budget at 75%", kind="world")
    fixture.sessions["a"].push_notification(notification=update)
    inbox = SessionNotificationInbox(session=fixture.sessions["a"], channel_router=fixture.router)
    wake = Wake(
        wait_for=WaitFor.MESSAGE,
        reasons=[WakeReason.RELEASED],
        waited_seconds=1,
        inbox=inbox,
        terminated=False,
        done_reason="",
        release_detail="Everyone is waiting.",
    )
    response = json.loads(
        render_default_notification(wake=wake, current_round=1, event_driven=True)
    )
    assert response["detail"] == wake.release_detail
    assert response["pending_count"] == 1
    assert inbox.take_next() == update


def test_releasing_an_agent_that_is_not_parked_does_nothing() -> None:
    fixture = Fixture(reversible_finish=False)
    assert not fixture.registry.release(agent_id="a", detail="unused")
    assert fixture.resumed == []


async def test_parked_waits_lists_each_parked_agents_wait() -> None:
    fixture = Fixture(reversible_finish=False)
    fixture.registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    fixture.registry.register(
        agent_id="b", wait_for=WaitFor.ANY, deadline_s=120.0, restored_timer=None
    )
    assert fixture.registry.parked_waits() == {
        "a": ParkedWait(wait_for=WaitFor.MESSAGE, deadline_s=None),
        "b": ParkedWait(wait_for=WaitFor.ANY, deadline_s=120.0),
    }
    fixture.registry.release(agent_id="b", detail="go")
    assert list(fixture.registry.parked_waits()) == ["a"]


async def test_a_release_from_inside_on_park_resumes_the_wait_being_registered() -> None:
    """A scenario that sees the whole team parked releases one of them at once."""
    fixture = Fixture(reversible_finish=False)
    parked: list[str] = []

    def release_when_both_parked(agent_id: str) -> None:
        parked.append(agent_id)
        if set(fixture.registry.parked_waits()) == {"a", "b"}:
            fixture.registry.release(agent_id=agent_id, detail="deadlock")

    registry = WaitRegistry(
        reversible_finish=False,
        channel_router=fixture.router,
        session_for=lambda agent_id: fixture.sessions[agent_id],
        default_any_timeout_s=lambda: None,
        schedule_wait_timeout=fixture.timer.schedule,
        clock=lambda: fixture.now,
        on_park=release_when_both_parked,
        on_resume=fixture.resumed.append,
    )
    fixture.registry = registry
    first = registry.register(
        agent_id="a", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    second = registry.register(
        agent_id="b", wait_for=WaitFor.MESSAGE, deadline_s=None, restored_timer=None
    )
    assert not first.resumed
    assert second.resumed
    assert (await second.future).reasons == [WakeReason.RELEASED]
    assert parked == ["a", "b"] and fixture.resumed == ["b"]


async def test_finish_with_an_unread_message_resumes_at_registration() -> None:
    fixture = Fixture(reversible_finish=True)
    fixture.post_from_b(text="Please confirm")
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.NEXT_ROUND, deadline_s=None, restored_timer=None
    )
    assert wait.resumed
    assert (await wait.future).reasons == [WakeReason.NEW_MESSAGE]
    assert not fixture.parked


def test_a_new_briefing_takes_priority_over_old_notices() -> None:
    fixture = Fixture(reversible_finish=False)
    agent = fixture.sessions["a"]
    agent.push_notification(notification=NewInfoNotification(text="Result", kind="world"))
    agent.push_briefing(text="Old task", event_driven=True)
    fixture.post_from_b(text="Old request")
    agent.close_phase()
    agent.start_phase()
    agent.push_briefing(text="New task", event_driven=True)
    assert agent.pending_notifications() == [
        NewInfoNotification(text="New task", kind="injection"),
        NewInfoNotification(text="Result", kind="world"),
        NewMessagesNotification(channels=[CHANNEL]),
    ]


@pytest.mark.parametrize("briefing", [True, False])
async def test_unread_message_survives_phase_change(briefing: bool) -> None:
    fixture = Fixture(reversible_finish=True)
    session = fixture.sessions["a"]
    fixture.post_from_b(text="The code is blue")
    session.close_phase()
    session.start_phase()
    inbox = SessionNotificationInbox(session=session, channel_router=fixture.router)
    if briefing:
        session.push_briefing(text="Next round", event_driven=True)
        assert inbox.take_next() == NewInfoNotification(text="Next round", kind="injection")
    wait = fixture.registry.register(
        agent_id="a", wait_for=WaitFor.ANY, deadline_s=None, restored_timer=None
    )
    assert wait.resumed
    assert inbox.take_next() == NewMessagesNotification(channels=[CHANNEL])
    assert inbox.remaining() == 0


@pytest.mark.parametrize("early_message", [False, True])
async def test_restored_virtual_timer_includes_time_before_interruption(
    early_message: bool,
) -> None:
    fixture = Fixture(reversible_finish=True)
    fixture.now = 140.0
    timer = WaitRegistered(
        round_number=1,
        agent_id="a",
        wait_id="wait-9",
        wait_for=WaitFor.ANY,
        deadline_s=60.0,
        virtual_deadline_s=160.0,
    )
    wait = fixture.registry.register(
        agent_id="a", wait_for=timer.wait_for, deadline_s=timer.deadline_s, restored_timer=timer
    )
    assert wait.wait_id == timer.wait_id
    assert fixture.timer.scheduled[0][1] == 20.0
    if early_message:
        fixture.now = 145.0
        fixture.post_from_b(text="ready")
        assert (await wait.future).waited_seconds == 45.0
    else:
        fixture.now = 160.0
        fixture.timer.fire_all()
        assert (await wait.future).waited_seconds == 60.0
