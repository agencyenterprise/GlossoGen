"""Shared simulation state accessed by the agents' tools and the game clock.

Holds channel state, per-agent notification queues, per-channel write locks,
per-agent tool lists, world context, and event logging. Does not define the
tools; the base ones live in ``communication_tools`` and the runner builds each
agent's set in ``glossogen.runners.agent_tools``.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple
from uuid import uuid4

from glossogen.llm.token_counter import TokenCounter, create_token_counter
from glossogen.models.agent_config import AgentConfig
from glossogen.models.canvas import CanvasDrawing, ToolResultImage
from glossogen.models.channel import DIRECT_CHANNEL_PREFIX, Channel
from glossogen.models.event import (
    ChannelCreated,
    InjectionDelivered,
    MessageSent,
    PostmortemStarted,
)
from glossogen.models.mcp_responses import (
    ChannelMessage,
    DrawingSendResult,
    SendMessageResult,
    SendStatus,
)
from glossogen.models.message import SimulationMessage
from glossogen.models.unread_channel_messages import UnreadChannelMessages
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.channel_message_views import channel_message_views
from glossogen.runtime.channel_router import ChannelRouter
from glossogen.runtime.event_logger import EventLogger
from glossogen.runtime.wait_registry import WaitRegistry
from glossogen.runtime.world_context import RuntimeWorldContext
from glossogen.scenario_contract.activity_notification import (
    DoneNotification,
    NewInfoNotification,
    NewMessagesNotification,
)
from glossogen.scenario_contract.parked_wait import ParkedWait
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.scenario_world import MessageEvent

logger = logging.getLogger(__name__)


class OutgoingMessage(NamedTuple):
    """What an agent sends: text, or a drawing with empty text."""

    text: str
    drawing: CanvasDrawing | None


class PublishedSend(NamedTuple):
    """What ``_publish`` did with one send, before it becomes the result the agent reads.

    ``token_count`` is 0 for a drawing and for a send that posted nothing.
    ``drawing_charge`` is what the world charged for a sent drawing, and 0
    otherwise.
    """

    status: SendStatus
    detail: str
    new_messages: list[ChannelMessage]
    attached_images: list[ToolResultImage]
    current_round: int
    message_id: str | None
    token_count: int
    drawing_charge: int


class SimulationRuntime:
    """Shared world state that the agents' tools and the game clock interact with."""

    def __init__(
        self,
        scenario: SimulationScenario,
        channels: list[Channel],
        event_logger: EventLogger,
        agent_sessions: dict[str, AgentSession],
        agent_tool_allowlists: dict[str, frozenset[str]],
        world_context: RuntimeWorldContext,
        agent_configs: list[AgentConfig],
        simulation_start_time: datetime,
    ) -> None:
        self._scenario = scenario
        self._channel_router = ChannelRouter(channels=channels)
        self._event_logger = event_logger
        self._agent_sessions = agent_sessions
        self._retired_agents: set[str] = set()
        self._agent_tool_allowlists = agent_tool_allowlists
        self._world_context = world_context
        self._current_round = 1
        self._simulation_start_time = simulation_start_time
        world_context.channel_router = self._channel_router
        world_context.get_current_round = lambda: self._current_round
        self._agent_configs_by_id = {c.agent_id: c for c in agent_configs}
        self._token_counters: dict[str, TokenCounter] = {}
        self._channel_locks: dict[str, asyncio.Lock] = {
            ch.channel_id: asyncio.Lock() for ch in channels
        }
        self._on_message_callbacks: list[Callable[[], None]] = []
        self._channel_message_count_at_round_start: dict[int, dict[str, int]] = {}
        self._last_injected_rounds: dict[str, int] = {}
        event_driven = scenario.get_knobs().wait_protocol == "event"

        def default_timeout() -> float | None:
            if event_driven:
                return None
            return scenario.default_any_wait_timeout_s()

        self._wait_registry = WaitRegistry(
            channel_router=self._channel_router,
            session_for=self.resolve_session,
            reversible_finish=event_driven,
            default_any_timeout_s=default_timeout,
            schedule_wait_timeout=lambda agent_id, timeout_s, fire: (
                scenario.schedule_wait_timeout(agent_id=agent_id, timeout_s=timeout_s, fire=fire)
            ),
            clock=scenario.clock_now_s,
            on_park=lambda agent_id: scenario.on_agent_parked(agent_id=agent_id),
            on_resume=lambda agent_id: scenario.on_agent_resumed(agent_id=agent_id),
        )

    @property
    def scenario(self) -> SimulationScenario:
        """Access the scenario for display name lookups."""
        return self._scenario

    @property
    def channel_router(self) -> ChannelRouter:
        """Access the underlying channel router."""
        return self._channel_router

    @property
    def event_logger(self) -> EventLogger:
        """Access the event logger for writing JSONL events."""
        return self._event_logger

    @property
    def current_round(self) -> int:
        """The simulation round number in effect right now.

        Written by the game clock when it logs a ``RoundAdvanced``, and by the
        supervisor when seeding round state on resume. Read by the tools,
        scenario hooks, the world context, and runners.
        """
        return self._current_round

    def set_current_round(self, round_number: int) -> None:
        """Update the active round number. Called by the game clock and the supervisor."""
        self._current_round = round_number

    @property
    def simulation_start_time(self) -> datetime:
        """UTC time the simulation began, used to express message times as elapsed seconds.

        Set once at construction: to ``now`` on a fresh run, or to the original
        run's ``SimulationStarted`` timestamp on resume, so elapsed values stay
        anchored to the same origin across a resume boundary.
        """
        return self._simulation_start_time

    @property
    def agent_sessions(self) -> dict[str, AgentSession]:
        """Access per-agent sessions."""
        return self._agent_sessions

    @property
    def wait_registry(self) -> WaitRegistry:
        """The registry of parked agents, read by the game clock and the runner."""
        return self._wait_registry

    def has_read_round_briefing(self, agent_id: str) -> bool:
        """Check that this seat received and consumed the current round's briefing."""
        if self._last_injected_rounds.get(agent_id) != self.current_round:
            return False
        session = self.resolve_session(agent_id=agent_id)
        return not any(
            isinstance(n, NewInfoNotification) and n.kind == "injection"
            for n in session.pending_notifications()
        )

    def parked_waits(self) -> dict[str, ParkedWait]:
        """Every parked agent's wait, by agent id."""
        return self._wait_registry.parked_waits()

    def running_agent_ids(self) -> frozenset[str]:
        """The agents whose runner has not returned, so they can still act."""
        return frozenset(
            agent_id
            for agent_id, session in self._agent_sessions.items()
            if not session.runner_finished
        )

    def release_wait(self, agent_id: str, detail: str) -> bool:
        """Resume ``agent_id``'s parked ``read_notifications`` call with ``detail`` as the reason.

        The agent's call returns with ``released`` among its wake reasons; the
        default rendering answers ``no_activity`` carrying ``detail``. Returns
        False when the agent is not parked.
        """
        return self._wait_registry.release(agent_id=agent_id, detail=detail)

    def get_channel_lock(self, channel_id: str) -> asyncio.Lock:
        """Return the write lock for a channel."""
        return self._channel_locks[channel_id]

    def add_on_message_callback(self, callback: Callable[[], None]) -> None:
        """Register a callback invoked after every message is sent.

        Used by the game clock to reset the quiet-period timer.
        """
        self._on_message_callbacks.append(callback)

    def fire_on_message_callbacks(self) -> None:
        """Invoke all registered on-message callbacks."""
        for callback in self._on_message_callbacks:
            callback()

    def resolve_session(self, agent_id: str) -> AgentSession:
        """Look up the session for an agent, raising if unknown."""
        session = self._agent_sessions.get(agent_id)
        if session is None:
            raise ValueError(f"Unknown agent: {agent_id}")
        return session

    @property
    def channel_message_count_at_round_start(self) -> dict[int, dict[str, int]]:
        """Per-round per-channel message counts captured when each round began.

        Populated by ``snapshot_round_start`` on every round advance.
        Used by the in-run swap flow to compute per-channel
        ``member_join_index`` for ``ChannelVisibilityFromRound`` config.
        """
        return self._channel_message_count_at_round_start

    def snapshot_round_start(self, round_number: int) -> None:
        """Snapshot per-channel message counts as ``round_number`` begins.

        Called by the game clock right after emitting ``RoundAdvanced``.
        The snapshot is keyed by ``round_number``; subsequent calls for
        the same round overwrite the prior entry.
        """
        snapshot: dict[str, int] = {}
        for channel_id in self._channels_iter():
            snapshot[channel_id] = self._channel_router.get_message_count(channel_id=channel_id)
        self._channel_message_count_at_round_start[round_number] = snapshot

    def seed_round_snapshots(self, snapshots: dict[int, dict[str, int]]) -> None:
        """Pre-populate the round-start snapshots from a resumed run's history.

        Called once on resume so that ``ChannelVisibilityFromRound``
        lookups in subsequent in-run swaps can reference rounds that
        ran in the source simulation.
        """
        self._channel_message_count_at_round_start.update(snapshots)

    def _channels_iter(self) -> list[str]:
        """Return the list of channel IDs currently registered with the router."""
        return [ch_id for ch_id in self._channel_router.get_all_messages()]

    def update_agent_config(self, agent_id: str, config: AgentConfig) -> None:
        """Replace the stored ``AgentConfig`` for an agent (used by mid-run swaps).

        Discards any cached token counter for the agent so the next
        ``count_tokens`` call rebuilds it for the new model/provider.
        """
        self._agent_configs_by_id[agent_id] = config
        self._token_counters.pop(agent_id, None)

    def retire_agent(self, agent_id: str) -> None:
        """Remove a runner from scheduling once, even when a swap starts its shutdown."""
        if agent_id not in self._retired_agents:
            self._retired_agents.add(agent_id)
            self._scenario.on_agent_retired(agent_id=agent_id)

    def replace_agent_session(self, agent_id: str, session: AgentSession) -> None:
        """Swap the active ``AgentSession`` for an agent (used by mid-run swaps)."""
        self._retired_agents.discard(agent_id)
        self._last_injected_rounds.pop(agent_id, None)
        self._agent_sessions[agent_id] = session

    def get_agent_config(self, agent_id: str) -> AgentConfig:
        """Look up the active ``AgentConfig`` for an agent, raising if unknown."""
        config = self._agent_configs_by_id.get(agent_id)
        if config is None:
            raise ValueError(f"Unknown agent: {agent_id}")
        return config

    def is_tool_allowed(self, agent_id: str, tool_name: str) -> bool:
        """Check whether an agent is authorized to call a scenario tool."""
        allowlist = self._agent_tool_allowlists.get(agent_id)
        if allowlist is None:
            return False
        return tool_name in allowlist

    def is_base_tool_hidden(self, agent_id: str, tool_name: str) -> bool:
        """Whether the scenario withholds the base tool ``tool_name`` from ``agent_id``."""
        return tool_name in self._scenario.hidden_base_tools(agent_id=agent_id)

    async def count_tokens(self, agent_id: str, text: str) -> int:
        """Count tokens using the calling agent's provider-specific tokenizer.

        Creates and caches the token counter on first use for each agent.
        """
        counter = self._token_counters.get(agent_id)
        if counter is None:
            config = self._agent_configs_by_id[agent_id]
            counter = create_token_counter(
                provider=config.provider,
                model=config.model,
            )
            self._token_counters[agent_id] = counter
        return await counter.count(text=text)

    async def notify_world_of_message(
        self,
        agent_id: str,
        channel_id: str,
        outgoing: OutgoingMessage,
        token_count: int,
    ) -> int | None:
        """Update world state, then let the world react, before the send returns.

        The world sees a message twice: once for state the sending agent must
        observe on its own turn (``on_message``, or ``on_drawing`` for a
        drawing), and once for the reactions, which is where budget
        notifications come from. Both happen here, in that order, while the
        sender waits. Returns what the world charged for a drawing, and
        ``None`` for a text message.
        """
        world = self._scenario.get_world()
        drawing_charge: int | None = None
        if outgoing.drawing is None:
            world.on_message(
                agent_id=agent_id,
                channel_id=channel_id,
                text=outgoing.text,
                token_count=token_count,
            )
        else:
            drawing_charge = world.on_drawing(
                agent_id=agent_id, channel_id=channel_id, drawing=outgoing.drawing
            )
        await world.on_message_async(
            event=MessageEvent(
                agent_id=agent_id,
                channel_id=channel_id,
                text=outgoing.text,
                token_count=token_count,
                drawing=outgoing.drawing,
            ),
            context=self._world_context,
        )
        return drawing_charge

    async def publish_message(
        self, agent_id: str, channel_id: str, text: str, force: bool
    ) -> SendMessageResult:
        """Post ``text`` from ``agent_id`` to ``channel_id`` and tell the other members.

        Refuses empty or whitespace-only text with ``ValueError``: an empty
        message would cost no characters while still telling the others who
        sent it. Otherwise follows ``_publish``.
        """
        if not text.strip():
            raise ValueError("text is empty")
        published = await self._publish(
            agent_id=agent_id,
            channel_id=channel_id,
            outgoing=OutgoingMessage(text=text, drawing=None),
            force=force,
        )
        return SendMessageResult(
            status=published.status,
            detail=published.detail,
            new_messages=published.new_messages,
            token_count=published.token_count,
            current_round=published.current_round,
            message_id=published.message_id,
            attached_images=published.attached_images,
        )

    async def publish_drawing(
        self, agent_id: str, channel_id: str, drawing: CanvasDrawing, force: bool
    ) -> DrawingSendResult:
        """Post ``drawing`` from ``agent_id`` to ``channel_id`` and tell the other members.

        The message's text is empty and its token count zero. A reader receives
        the drawing as an image. The result gives the sender what the world
        charged for the drawing. Otherwise follows ``_publish``.
        """
        published = await self._publish(
            agent_id=agent_id,
            channel_id=channel_id,
            outgoing=OutgoingMessage(text="", drawing=drawing),
            force=force,
        )
        return DrawingSendResult(
            status=published.status,
            detail=published.detail,
            new_messages=published.new_messages,
            current_round=published.current_round,
            message_id=published.message_id,
            drawing_charge=published.drawing_charge,
            attached_images=published.attached_images,
        )

    async def _publish(
        self, agent_id: str, channel_id: str, outgoing: OutgoingMessage, force: bool
    ) -> PublishedSend:
        """Store ``outgoing`` on ``channel_id`` unless the channel or the scenario refuses it.

        Refuses a channel the agent does not belong to with ``ValueError``.
        Returns ``rejected`` when the scenario's ``validate_outgoing_message``
        refuses the send, and ``conflict`` with the unseen messages when the
        channel moved since the agent last read it, unless ``force``. Otherwise
        stores the message, logs ``message_sent``, notifies the other members
        and the world. The sender's read position moves past its own message
        only when it had read everything before it.
        """
        if not self._channel_router.validate_membership(agent_id=agent_id, channel_id=channel_id):
            raise ValueError(f"You are not a member of channel '{channel_id}'")
        rejection_reason = self._scenario.validate_outgoing_message(
            agent_id=agent_id, channel_id=channel_id
        )
        if rejection_reason is not None:
            return self._rejected_result(detail=rejection_reason)
        # Count tokens before acquiring the lock to avoid holding the lock
        # during a potentially slow external API call.
        token_count = 0
        if outgoing.drawing is None:
            token_count = await self.count_tokens(agent_id=agent_id, text=outgoing.text)
        session = self.resolve_session(agent_id=agent_id)
        async with self.get_channel_lock(channel_id=channel_id):
            # Token counting may await a provider. Membership can change, or a
            # scheduled swap can terminate this session, while it is in flight.
            # Recheck both immediately before mutating the channel.
            if not self._channel_router.validate_membership(
                agent_id=agent_id,
                channel_id=channel_id,
            ):
                raise ValueError(f"You are not a member of channel '{channel_id}'")
            if session.terminated:
                raise ValueError(f"Agent '{agent_id}' is no longer active")
            rejection_reason = self._scenario.validate_outgoing_message(
                agent_id=agent_id,
                channel_id=channel_id,
            )
            if rejection_reason is not None:
                return self._rejected_result(detail=rejection_reason)
            last_seen = session.get_last_seen_count(channel_id=channel_id)
            if (
                not force
                and self._channel_router.get_message_count(channel_id=channel_id) > last_seen
            ):
                return self._conflict_result(
                    agent_id=agent_id, channel_id=channel_id, last_seen=last_seen
                )
            message = await self._store_message(
                session=session, channel_id=channel_id, outgoing=outgoing, token_count=token_count
            )
        charged = await self.notify_world_of_message(
            agent_id=agent_id, channel_id=channel_id, outgoing=outgoing, token_count=token_count
        )
        logger.info("Agent %s sent %d tokens to channel %s", agent_id, token_count, channel_id)
        drawing_charge = 0
        if charged is not None:
            drawing_charge = charged
        return PublishedSend(
            status=SendStatus.SENT,
            detail=f"Message sent to channel '{channel_id}'",
            new_messages=[],
            attached_images=[],
            current_round=self._current_round,
            message_id=message.message_id,
            token_count=token_count,
            drawing_charge=drawing_charge,
        )

    def _rejected_result(self, detail: str) -> PublishedSend:
        """The ``rejected`` answer to a send the scenario refused, with its reason."""
        return PublishedSend(
            status=SendStatus.REJECTED,
            detail=detail,
            new_messages=[],
            attached_images=[],
            current_round=self._current_round,
            message_id=None,
            token_count=0,
            drawing_charge=0,
        )

    def _conflict_result(self, agent_id: str, channel_id: str, last_seen: int) -> PublishedSend:
        """The ``conflict`` answer carrying the visible messages the sender has not seen."""
        history = self._channel_router.get_history(channel_id=channel_id)
        visible = self._channel_router.get_visible_history(channel_id=channel_id, agent_id=agent_id)
        unseen = history[max(last_seen, len(history) - len(visible)) :]
        logger.info(
            "Agent %s send_message conflict on channel %s: last_seen=%d (%d new)",
            agent_id,
            channel_id,
            last_seen,
            len(unseen),
        )
        views = channel_message_views(
            messages=unseen, simulation_start_time=self._simulation_start_time
        )
        return PublishedSend(
            status=SendStatus.CONFLICT,
            detail=(
                f"{len(unseen)} new message(s) arrived since your last read. "
                "Review them and either revise your message or re-send with force=true."
            ),
            new_messages=views.messages,
            attached_images=views.images,
            current_round=self._current_round,
            message_id=None,
            token_count=0,
            drawing_charge=0,
        )

    async def _store_message(
        self, session: AgentSession, channel_id: str, outgoing: OutgoingMessage, token_count: int
    ) -> SimulationMessage:
        """Append and log one message, then tell every other member of the channel.

        A text message is stored as the scenario's ``transform_outgoing_message``
        returns it; a drawing is stored as drawn. The sender's read position
        moves past its own message only when it had read everything before it.
        A forced send over messages the sender has not seen leaves them unread,
        so they are still delivered to it.
        """
        agent_id = session.agent_id
        was_up_to_date = session.get_last_seen_count(
            channel_id=channel_id
        ) == self._channel_router.get_message_count(channel_id=channel_id)
        text = outgoing.text
        if outgoing.drawing is None:
            text = self._scenario.transform_outgoing_message(
                agent_id=agent_id, channel_id=channel_id, text=outgoing.text
            )
        message = SimulationMessage(
            message_id=str(uuid4()),
            channel_id=channel_id,
            sender_agent_id=agent_id,
            sender_display_name=self._scenario.get_agent_display_name_at_round(
                agent_id=agent_id, round_number=self._current_round
            ),
            text=text,
            timestamp=datetime.now(tz=UTC),
            round_number=self._current_round,
            drawing=outgoing.drawing,
        )
        self._channel_router.append_message(message=message)
        await self._event_logger.log(
            event=MessageSent(
                message=message, round_number=self._current_round, token_count=token_count
            )
        )
        if was_up_to_date:
            session.record_channel_read(
                channel_id=channel_id,
                message_count=self._channel_router.get_message_count(channel_id=channel_id),
            )
        for member_id in self._channel_router.get_channel_member_ids(channel_id=channel_id):
            member_session = self._agent_sessions.get(member_id)
            if member_id != agent_id and member_session is not None:
                member_session.push_notification(
                    notification=NewMessagesNotification(channels=[channel_id])
                )
        self.fire_on_message_callbacks()
        return message

    async def direct_channel_for(self, agent_id: str, recipient_agent_ids: list[str]) -> str:
        """Return the channel whose members are ``agent_id`` and ``recipient_agent_ids``.

        A primary channel with exactly those members is returned as is, so
        addressing everyone on it posts there. Otherwise the direct channel
        ``dm:<sorted ids joined by +>`` is returned, created and logged with
        ``channel_created`` the first time. Raises ``ValueError`` for an empty list,
        the sender among the recipients, a recipient not in the simulation, or a
        request the scenario's ``validate_direct_channel`` refuses.
        """
        if not recipient_agent_ids:
            raise ValueError("Name at least one teammate to address.")
        for recipient in recipient_agent_ids:
            if recipient == agent_id or recipient not in self._agent_configs_by_id:
                raise ValueError(f"'{recipient}' is not a teammate you can address.")
        rejection_reason = self._scenario.validate_direct_channel(
            agent_id=agent_id, recipient_agent_ids=list(recipient_agent_ids)
        )
        if rejection_reason is not None:
            raise ValueError(rejection_reason)
        participants = sorted({agent_id, *recipient_agent_ids})
        for primary in self._scenario.get_primary_channels():
            members = self._channel_router.get_channel_member_ids(channel_id=primary.channel_id)
            if sorted(members) == participants:
                return primary.channel_id
        direct_channel_id = DIRECT_CHANNEL_PREFIX + "+".join(participants)
        if self._channel_router.channel_exists(channel_id=direct_channel_id):
            return direct_channel_id
        channel = Channel(
            channel_id=direct_channel_id,
            name="Direct: "
            + ", ".join(self._scenario.get_agent_display_name(agent_id=p) for p in participants),
            member_agent_ids=participants,
        )
        self.restore_created_channel(channel=channel)
        await self._event_logger.log(
            event=ChannelCreated(
                round_number=self._current_round,
                channel_id=channel.channel_id,
                name=channel.name,
                member_agent_ids=channel.member_agent_ids,
            )
        )
        logger.info("Created direct channel %s", channel.channel_id)
        return channel.channel_id

    def restore_created_channel(self, channel: Channel) -> None:
        """Add a channel created during a run, without logging it.

        The live path logs ``channel_created`` itself once the channel is new;
        a resumed run replays the source's event.
        """
        if self._channel_router.channel_exists(channel_id=channel.channel_id):
            return
        self._channel_router.add_channel(channel=channel)
        self._channel_locks[channel.channel_id] = asyncio.Lock()

    def drain_unread_channel_messages(self, agent_id: str) -> list[UnreadChannelMessages]:
        """Every message visible to ``agent_id`` that it has not read, grouped by channel.

        Channels come in channel-id order, and only channels with unread
        messages are returned. The agent's read position on each channel moves
        to the end, so the same messages are not returned twice.
        """
        session = self.resolve_session(agent_id=agent_id)
        drained: list[UnreadChannelMessages] = []
        for channel_id in sorted(self._channel_router.get_agent_channel_ids(agent_id=agent_id)):
            history = self._channel_router.get_history(channel_id=channel_id)
            visible = self._channel_router.get_visible_history(
                channel_id=channel_id, agent_id=agent_id
            )
            first_visible = len(history) - len(visible)
            start = max(session.get_last_seen_count(channel_id=channel_id), first_visible)
            session.record_channel_read(channel_id=channel_id, message_count=len(history))
            if start < len(history):
                drained.append(
                    UnreadChannelMessages(channel_id=channel_id, messages=history[start:])
                )
        return drained

    def broadcast_done(self, reason: str) -> None:
        """Tell the scenario the run is stopping, then push a done notification to all agents."""
        logger.info(
            "Broadcasting done to %d agents: %s",
            len(self._agent_sessions),
            reason,
        )
        self._scenario.on_simulation_stopping()
        for session in self._agent_sessions.values():
            session.push_notification(
                notification=DoneNotification(reason=reason),
            )

    def seed_last_injected_rounds(self, injected_rounds: dict[str, int]) -> None:
        """Seed per-agent last-read briefing rounds from a resumed run's state.

        Subsequent ``deliver_round_injections`` calls skip any agent whose
        round number is already covered, so briefings already returned by
        ``read_notifications`` are not re-emitted on resume.
        """
        self._last_injected_rounds = dict(injected_rounds)

    def has_postmortem_for_round(self, round_number: int) -> bool:
        """True if any agent has a postmortem injection scheduled for ``round_number``."""
        for agent_id in self._agent_sessions:
            injection = self._scenario.get_postmortem_injection(
                round_number=round_number,
                agent_id=agent_id,
            )
            if injection is not None:
                return True
        return False

    async def deliver_round_injections(self, round_number: int) -> None:
        """Push round injections to every agent that has one for ``round_number``.

        Every agent is notified before any delivery is logged, so the briefings
        reach the agents at one point of the event loop and a scenario clock sees
        every agent woken at the same instant. Skips agents whose
        briefing was already queued or restored from the recorded history.
        """
        for session in self._agent_sessions.values():
            session.start_phase()
        delivered: list[tuple[str, str]] = []
        for agent_id, session in self._agent_sessions.items():
            already_injected_round = self._last_injected_rounds.get(agent_id, 0)
            if round_number <= already_injected_round:
                logger.debug(
                    "Skipping injection for %s round %d (already injected up to round %d)",
                    agent_id,
                    round_number,
                    already_injected_round,
                )
                continue

            injection_text = self._scenario.get_injection(
                round_number=round_number,
                agent_id=agent_id,
            )
            if not injection_text:
                continue

            session.push_briefing(
                text=injection_text,
                event_driven=self._scenario.get_knobs().wait_protocol == "event",
            )
            self._last_injected_rounds[agent_id] = round_number
            delivered.append((agent_id, injection_text))
        await self._log_injections(round_number=round_number, delivered=delivered)

    async def _log_injections(self, round_number: int, delivered: list[tuple[str, str]]) -> None:
        """Write deliveries only after every session has its briefing queued."""
        for agent_id, injection_text in delivered:
            await self._event_logger.log(
                event=InjectionDelivered(
                    agent_id=agent_id,
                    round_number=round_number,
                    text=injection_text,
                )
            )
            logger.debug("Injection delivered to %s for round %d", agent_id, round_number)

    async def deliver_postmortem_injections(self, round_number: int) -> None:
        """Log ``PostmortemStarted`` and push postmortem injections to agents.

        Phase-transition state (the clock's ``_in_postmortem`` flag, timing
        resets) is set by the caller before invoking this method.
        """
        await self._event_logger.log(
            event=PostmortemStarted(round_number=round_number),
        )
        self._scenario.on_postmortem_started(round_number=round_number)
        for session in self._agent_sessions.values():
            session.start_phase()
        delivered: list[tuple[str, str]] = []
        logger.info("Postmortem started for round %d", round_number)

        for agent_id, session in self._agent_sessions.items():
            injection_text = self._scenario.get_postmortem_injection(
                round_number=round_number,
                agent_id=agent_id,
            )
            if not injection_text:
                continue

            session.push_briefing(
                text=injection_text,
                event_driven=self._scenario.get_knobs().wait_protocol == "event",
            )
            delivered.append((agent_id, injection_text))
        await self._log_injections(round_number=round_number, delivered=delivered)
