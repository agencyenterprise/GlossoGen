"""Reconstructs simulation state at any event, for resumes and derived runs.

Given a target event (a ``MessageSent`` by message id, any event by event id, or
the last event in the log), replays the event log up to that point
and extracts everything needed to resume the simulation: channel messages,
current round, injections returned to agents, and agent/scenario metadata.

State reconstruction (channels, injections, current round) is always
timestamp-anchored: every event with ``timestamp <= target_timestamp``
is replayed, including the boundary ``RoundAdvanced`` whose timestamp
equals the anchor, so the resumed simulation knows which round the clone
last entered. Per-agent history reconstruction additionally accepts
a ``cutoff_round`` (set by the replace-agent and cross-run flows): individual tool
calls are kept iff their own ``ToolCallInvoked.round_number <
cutoff_round``, which preserves pre-anchor calls whose parent
``LLMResponseReceived`` was logged after the anchor because the LLM
cycle straddled a round boundary. Fork and ``--resume`` callers pass
``cutoff_round=None`` and fall back to the same timestamp filter at
the per-call level.
"""

import json
import logging
from datetime import datetime
from typing import Any, NamedTuple, cast

from pydantic_ai.messages import ModelMessage

from glossogen.models.channel import Channel
from glossogen.models.channel_visibility import ChannelVisibility
from glossogen.models.communication_tool_names import READ_CHANNEL_TOOL_NAME
from glossogen.models.elapsed_time import find_simulation_start_time
from glossogen.models.event import (
    AgentRegistered,
    AgentResumed,
    AgentSwappedMidRun,
    CaseInjectedMidRun,
    ChannelCreated,
    ChannelHistoryCleared,
    DeadlockRecovery,
    InjectionDelivered,
    MessageSent,
    PostmortemDisabledMidRun,
    RoundAdvanced,
    RoundEnded,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
    ToolCallInvoked,
    ToolResultReceived,
    WaitRegistered,
)
from glossogen.models.event_base import InlineMessageDelivery
from glossogen.models.message import SimulationMessage
from glossogen.models.read_notifications_schema import (
    FINISH_ROUND_TOOL_NAME,
    READ_NOTIFICATIONS_TOOL_NAME,
)
from glossogen.run_replay.message_history_builder import build_message_history
from glossogen.scenario_contract.platform_runner_prompts import registered_prompts

logger = logging.getLogger(__name__)


class ImportedHistory(NamedTuple):
    """Redirect for an agent's history reconstruction to a different event stream.

    Used by the cross-run replace-agent flow to import an agent from a
    different completed run. When attached to an ``AgentHistoryFilter``,
    the per-agent history is built from ``events`` up to
    ``target_timestamp`` with ``cutoff_round`` driving the per-tool-call
    filter, and the ``AgentRegistered`` for that agent inside ``events``
    supplies the system prompt. The state walk (channels, injections,
    current round) still uses the caller's primary event list.
    """

    events: tuple[SimulationEvent, ...]
    target_timestamp: datetime
    cutoff_round: int


class AgentHistoryFilter(NamedTuple):
    """Per-agent filter applied while reconstructing pydantic-ai history.

    ``tool_calls_only`` strips text and thinking parts from the agent's
    prior responses; only tool call parts survive. ``channel_visibility``
    maps channel_id to a ``ChannelVisibility`` variant. ``Full`` keeps
    every send/read tool call on that channel, ``None`` drops them all,
    ``FromRound(R)`` drops every ``read_channel`` and drops
    ``send_message`` calls with ``ToolCallInvoked.round_number < R``.
    Channels absent from the dict default to ``Full``. ``imported``
    redirects history reconstruction to a different event stream (see
    ``ImportedHistory``); when ``None`` the agent's history is built
    from the caller's primary event list.

    ``history_floor_round`` drops the agent's non-channel tool calls from
    rounds below it, which is how a seat belonging to no channel is windowed
    (see ``build_message_history``). ``None`` applies no such floor.

    ``filter_below_round`` bounds ``tool_calls_only`` and
    ``channel_visibility`` to content from rounds strictly below it; later
    rounds pass through unfiltered. Crash recovery of a replace-agent fork
    sets it to the fork's entry round so the seeding filters strip only the
    predecessor's turns, never the replacement's own. ``None`` applies the
    filters to the whole history.
    """

    tool_calls_only: bool
    channel_visibility: dict[str, ChannelVisibility]
    history_floor_round: int | None
    imported: ImportedHistory | None
    filter_below_round: int | None
    split_parallel_tool_calls: bool


_PASS_THROUGH_FILTER = AgentHistoryFilter(
    tool_calls_only=False,
    channel_visibility={},
    history_floor_round=None,
    imported=None,
    filter_below_round=None,
    split_parallel_tool_calls=False,
)


def _result_contains_text(result: str, text: str) -> bool:
    """Return whether a JSON tool result contains ``text`` as a complete value."""
    try:
        payload = cast(object, json.loads(result))
    except json.JSONDecodeError, ValueError:
        return False

    def contains(value: object) -> bool:
        if value == text:
            return True
        if isinstance(value, list):
            items = cast(list[object], value)
            return any(contains(item) for item in items)
        if isinstance(value, dict):
            mapping = cast(dict[object, object], value)
            return any(contains(item) for item in mapping.values())
        return False

    return contains(payload)


def _restore_inline_reads(
    result: ToolResultReceived,
    deliveries: list[InlineMessageDelivery],
    messages_by_channel: dict[str, list[SimulationMessage]],
    positions: dict[str, int],
) -> None:
    """Match older inline deliveries to completed results, including parallel calls."""
    for delivery in list(deliveries):
        last_id = delivery.last_message_in_result(result=result.result)
        if last_id is None:
            continue
        deliveries.remove(delivery)
        channel = delivery.channel_id
        messages = messages_by_channel.get(channel, [])
        # A teammate may have sent another message while the result was
        # being logged. Advance through the last ID actually delivered.
        for index in range(len(messages) - 1, positions.get(channel, 0) - 1, -1):
            if messages[index].message_id == last_id:
                seen = index + 1
                # Inline inboxes omit the reader's own sends.
                while seen < len(messages) and messages[seen].sender_agent_id == result.agent_id:
                    seen += 1
                positions[channel] = seen
                break


def _restore_read_positions(
    result: ToolResultReceived,
    positions: dict[str, int],
    deliveries: list[InlineMessageDelivery],
    messages_by_channel: dict[str, list[SimulationMessage]],
) -> None:
    """Restore only observations the agent actually received.

    Older logs lack snapshots. A successful channel read or a delivered
    new-messages notice acknowledges the messages logged up to that point.
    """
    if result.channel_read_counts is not None:
        deliveries.clear()
        positions.clear()
        positions.update(result.channel_read_counts)
        return
    if deliveries:
        _restore_inline_reads(
            result=result,
            deliveries=deliveries,
            messages_by_channel=messages_by_channel,
            positions=positions,
        )
    if result.tool_name not in (
        READ_CHANNEL_TOOL_NAME,
        READ_NOTIFICATIONS_TOOL_NAME,
        FINISH_ROUND_TOOL_NAME,
    ):
        return
    try:
        payload = json.loads(result.result)
    except json.JSONDecodeError:
        return
    if not isinstance(payload, dict):
        return
    data = cast(dict[str, Any], payload)
    if data.get("type") == "new_messages" and isinstance(data.get("channels"), list):
        for channel in cast(list[object], data["channels"]):
            if isinstance(channel, str):
                positions[channel] = len(messages_by_channel.get(channel, []))
    elif result.tool_name == READ_CHANNEL_TOOL_NAME and isinstance(data.get("messages"), list):
        channel = result.arguments.get("channel_id")
        if isinstance(channel, str):
            positions[channel] = len(messages_by_channel.get(channel, []))


class PendingTimer(NamedTuple):
    """A suspended timer and the tool call that will receive its result."""

    wait: WaitRegistered
    call: ToolCallInvoked


class RewindState(NamedTuple):
    """Everything needed to resume a simulation from a specific message.

    ``replaced_agent_ids`` lists agents whose channel-history visibility
    must be reconfigured on resume (replace-agent flow). Empty for plain
    `--resume` and fork.

    ``replaced_agent_channel_visibility`` maps agent_id to a per-channel
    visibility config. The supervisor consults this map and the
    ``channel_message_count_at_round_start`` snapshot to compute each
    replaced agent's ``member_join_index`` per channel on resume. Channels
    not listed in the inner dict are left untouched (preserve existing
    visibility). Defaults to an empty mapping for `--resume`/fork flows.

    ``channel_message_count_at_round_start`` snapshots, per round,
    how many ``MessageSent`` events had appeared on each channel before
    the ``RoundAdvanced(round_number)`` anchor. Used to translate
    ``ChannelVisibilityFromRound(R)`` into a concrete
    ``member_join_index`` for windowed channel visibility on a
    swapped-in agent.

    ``enter_round_by_advancing`` is ``True`` only for a fork whose boundary
    was the source's final round: the clone ends with ``round_number``
    completed and no ``RoundAdvanced`` for the round after it, so the
    supervisor must advance into ``round_number + 1`` with a fresh
    ``RoundAdvanced`` instead of re-opening a finished round.

    ``created_channels`` are the channels the source created during the run,
    such as direct channels, up to the resume point. The resumed runtime
    registers them before restoring messages, since the scenario does not
    declare them.

    ``completed_scheduler_event_count_by_round`` records how many scheduled
    interventions completed in each round. The scheduler resumes at that index,
    so a crash between two interventions in the same round does not either
    repeat the first one or skip the second one.

    ``channel_read_counts`` maps each agent to its last observed position
    per channel, so a message logged after the agent's last read stays unread.

    ``injected_rounds`` records the latest round briefing that appeared in each
    agent's completed ``read_notifications`` result. A delivery event without a
    matching result is omitted so a crash cannot discard an unread briefing.
    """

    round_number: int
    messages_by_channel: dict[str, list[SimulationMessage]]
    injected_rounds: dict[str, int]
    channel_read_counts: dict[str, dict[str, int]]
    scenario_name: str
    scenario_config: dict[str, Any]
    agent_registrations: list[AgentRegistered]
    agent_message_histories: dict[str, list[ModelMessage]]
    replaced_agent_ids: frozenset[str]
    replaced_agent_channel_visibility: dict[str, dict[str, ChannelVisibility]]
    channel_message_count_at_round_start: dict[int, dict[str, int]]
    completed_scheduler_event_count_by_round: dict[int, int]
    deadlock_attempts: int
    enter_round_by_advancing: bool
    simulation_start_time: datetime
    created_channels: list[Channel]
    pending_timers: tuple[PendingTimer, ...]
    wait_count: int


def build_rewind_state(
    events: list[SimulationEvent],
    target_message_id: str,
    message_edits: dict[str, str],
    agent_filters: dict[str, AgentHistoryFilter],
    cutoff_round: int | None,
) -> RewindState:
    """Build state at a specific message, optionally applying text edits.

    ``agent_filters`` lets callers customize each agent's reconstructed
    pydantic-ai history. Agents not in the dict get the default
    pass-through filter (full history). ``cutoff_round`` is forwarded
    to the history builder; ``None`` filters each tool call by the
    message's timestamp instead.

    Raises:
        ValueError: If no ``MessageSent`` event with the target ID is found.
    """
    target_timestamp = _find_message_timestamp(
        events=events,
        target_message_id=target_message_id,
    )
    return _build_rewind_state_at_timestamp(
        events=events,
        target_timestamp=target_timestamp,
        cutoff_round=cutoff_round,
        message_edits=message_edits,
        agent_filters=agent_filters,
    )


def build_rewind_state_at_event(
    events: list[SimulationEvent],
    target_event_id: str,
    cutoff_round: int | None,
    agent_filters: dict[str, AgentHistoryFilter],
) -> RewindState:
    """Build rewind state targeting any event by ``event_id``.

    Every resume anchors here: a derived run at the ``RoundAdvanced`` its
    manifest names (no associated message_id), a plain ``--resume`` at the
    log's last event. The walk includes the target event
    itself, so the resulting ``round_number`` reflects the round that has
    just started at the anchor. ``cutoff_round`` selects round-based
    filtering when set.

    Raises ``ValueError`` if no event with ``target_event_id`` exists.
    """
    target_timestamp = find_event_timestamp(
        events=events,
        target_event_id=target_event_id,
    )
    return _build_rewind_state_at_timestamp(
        events=events,
        target_timestamp=target_timestamp,
        cutoff_round=cutoff_round,
        message_edits={},
        agent_filters=agent_filters,
    )


def _build_rewind_state_at_timestamp(
    events: list[SimulationEvent],
    target_timestamp: datetime,
    cutoff_round: int | None,
    message_edits: dict[str, str],
    agent_filters: dict[str, AgentHistoryFilter],
) -> RewindState:
    """Walk ``events`` up to the timestamp anchor and assemble a ``RewindState``.

    The state walk is timestamp-anchored regardless of ``cutoff_round``
    so the boundary ``RoundAdvanced`` (whose timestamp is the anchor) is
    included and the resumed run picks up at the correct round.
    ``cutoff_round`` is forwarded to the per-agent history builder for
    its per-tool-call round filter.
    """
    round_number = 0
    deadlock_attempts = 0
    messages_by_channel: dict[str, list[SimulationMessage]] = {}
    injected_rounds: dict[str, int] = {}
    delivered_injections: list[InjectionDelivered] = []
    notification_results: dict[tuple[str, int], list[str]] = {}
    scenario_name = ""
    scenario_config: dict[str, Any] = {}
    agent_registrations: list[AgentRegistered] = []
    channel_count_at_round_start: dict[int, dict[str, int]] = {}
    running_channel_counts: dict[str, int] = {}
    channel_read_counts: dict[str, dict[str, int]] = {}
    inline_deliveries: dict[str, list[InlineMessageDelivery]] = {}
    completed_scheduler_event_count_by_round: dict[int, int] = {}
    created_channels: list[Channel] = []

    for event in events:
        if event.timestamp > target_timestamp:
            break

        if isinstance(event, SimulationStarted):
            scenario_name = event.scenario_name
            scenario_config = event.scenario_config

        elif isinstance(event, AgentRegistered):
            agent_registrations.append(event)

        elif isinstance(event, RoundAdvanced):
            round_number = event.round_number
            deadlock_attempts = 0
            channel_count_at_round_start[event.round_number] = dict(running_channel_counts)

        elif isinstance(event, DeadlockRecovery):
            deadlock_attempts = event.attempt

        elif isinstance(event, (AgentSwappedMidRun, PostmortemDisabledMidRun, CaseInjectedMidRun)):
            completed_scheduler_event_count_by_round[event.round_number] = (
                completed_scheduler_event_count_by_round.get(event.round_number, 0) + 1
            )

        elif isinstance(event, ChannelCreated):
            created_channels.append(
                Channel(
                    channel_id=event.channel_id,
                    name=event.name,
                    member_agent_ids=event.member_agent_ids,
                )
            )

        elif isinstance(event, InjectionDelivered):
            delivered_injections.append(event)

        elif isinstance(event, ChannelHistoryCleared):
            messages_by_channel[event.channel_id] = []
            running_channel_counts[event.channel_id] = 0
            for positions in channel_read_counts.values():
                positions.pop(event.channel_id, None)

        elif isinstance(event, InlineMessageDelivery):
            inline_deliveries.setdefault(event.agent_id, []).append(event)

        elif isinstance(event, ToolResultReceived):
            _restore_read_positions(
                result=event,
                positions=channel_read_counts.setdefault(event.agent_id, {}),
                deliveries=inline_deliveries.get(event.agent_id, []),
                messages_by_channel=messages_by_channel,
            )
            if event.tool_name in (
                READ_NOTIFICATIONS_TOOL_NAME,
                FINISH_ROUND_TOOL_NAME,
                READ_CHANNEL_TOOL_NAME,
            ):
                key = (event.agent_id, event.round_number)
                notification_results.setdefault(key, []).append(event.result)

        elif isinstance(event, MessageSent):
            msg = event.message
            if msg.message_id in message_edits:
                msg = SimulationMessage(
                    message_id=msg.message_id,
                    channel_id=msg.channel_id,
                    sender_agent_id=msg.sender_agent_id,
                    sender_display_name=msg.sender_display_name,
                    text=message_edits[msg.message_id],
                    timestamp=msg.timestamp,
                    round_number=msg.round_number,
                )
            channel_id = msg.channel_id
            if channel_id not in messages_by_channel:
                messages_by_channel[channel_id] = []
            messages_by_channel[channel_id].append(msg)
            # Match _store_message: a forced send over unread messages
            # cannot acknowledge those messages on the sender's behalf.
            count = running_channel_counts.get(channel_id, 0)
            sender = channel_read_counts.setdefault(msg.sender_agent_id, {})
            if sender.get(channel_id, 0) == count:
                sender[channel_id] = count + 1
            running_channel_counts[channel_id] = count + 1

    for injection in delivered_injections:
        results = notification_results.get(
            (injection.agent_id, injection.round_number),
            [],
        )
        if any(_result_contains_text(result=result, text=injection.text) for result in results):
            current = injected_rounds.get(injection.agent_id, 0)
            if injection.round_number > current:
                injected_rounds[injection.agent_id] = injection.round_number

    agent_message_histories: dict[str, list[ModelMessage]] = {}
    for reg in agent_registrations:
        history_filter = agent_filters.get(reg.agent_id, _PASS_THROUGH_FILTER)
        history_events: list[SimulationEvent]
        history_target_timestamp: datetime
        history_cutoff_round: int | None
        if history_filter.imported is not None:
            history_events = list(history_filter.imported.events)
            history_target_timestamp = history_filter.imported.target_timestamp
            history_cutoff_round = history_filter.imported.cutoff_round
            prompts = registered_prompts(
                registration=find_first_registration(events=history_events, agent_id=reg.agent_id)
            )
        else:
            history_events = events
            history_target_timestamp = target_timestamp
            history_cutoff_round = cutoff_round
            prompts = registered_prompts(registration=reg)
        agent_message_histories[reg.agent_id] = build_message_history(
            events=history_events,
            agent_id=reg.agent_id,
            system_prompt=prompts.full_system_prompt,
            runner_prompts=prompts.runner_prompts,
            target_timestamp=history_target_timestamp,
            cutoff_round=history_cutoff_round,
            tool_calls_only=history_filter.tool_calls_only,
            channel_visibility=history_filter.channel_visibility,
            history_floor_round=history_filter.history_floor_round,
            filter_below_round=history_filter.filter_below_round,
            split_parallel_tool_calls=history_filter.split_parallel_tool_calls,
        )

    logger.info(
        "Rewind state built: round=%d, channels=%d, messages=%d, agents=%d",
        round_number,
        len(messages_by_channel),
        sum(len(msgs) for msgs in messages_by_channel.values()),
        len(agent_registrations),
    )

    return RewindState(
        round_number=round_number,
        messages_by_channel=messages_by_channel,
        injected_rounds=injected_rounds,
        channel_read_counts=channel_read_counts,
        scenario_name=scenario_name,
        scenario_config=scenario_config,
        agent_registrations=agent_registrations,
        agent_message_histories=agent_message_histories,
        replaced_agent_ids=frozenset(),
        replaced_agent_channel_visibility={},
        channel_message_count_at_round_start=channel_count_at_round_start,
        completed_scheduler_event_count_by_round=completed_scheduler_event_count_by_round,
        deadlock_attempts=deadlock_attempts,
        enter_round_by_advancing=False,
        pending_timers=(),
        wait_count=0,
        simulation_start_time=find_simulation_start_time(events=events),
        created_channels=created_channels,
    )


def build_rewind_state_from_last_message(
    events: list[SimulationEvent],
    agent_filters: dict[str, AgentHistoryFilter],
) -> RewindState:
    """Build rewind state targeting the last MessageSent event in the log.

    No edits are applied, and tool calls are filtered by the message's
    timestamp rather than a round. ``--resume`` anchors at the log's end
    instead (``build_rewind_state_from_log_end``).

    Raises ``ValueError`` if no ``MessageSent`` event exists in the log.
    """
    last_message_id: str | None = None
    for event in events:
        if isinstance(event, MessageSent):
            last_message_id = event.message.message_id

    if last_message_id is None:
        raise ValueError("No MessageSent events found in the log. Cannot resume.")

    return build_rewind_state(
        events=events,
        target_message_id=last_message_id,
        message_edits={},
        agent_filters=agent_filters,
        cutoff_round=None,
    )


def build_rewind_state_from_log_end(
    events: list[SimulationEvent],
    agent_filters: dict[str, AgentHistoryFilter],
) -> RewindState:
    """Build resume state from the last persisted event.

    Plain crash recovery must retain clock, injection, and scenario events that
    were flushed after the last channel message. It also has to support rounds
    in which no agent sent a channel message. Incomplete tool calls are handled
    by ``build_message_history``, which drops calls without a matching result.

    Raises ``ValueError`` when the event log is empty.
    """
    if not events:
        raise ValueError("Cannot resume from an empty event log.")
    state = build_rewind_state_at_event(
        events=events,
        target_event_id=events[-1].event_id,
        cutoff_round=None,
        agent_filters=agent_filters,
    )
    # Only an interrupted run continues a live timer. A fork starts at
    # a new boundary, and a legacy poll's fallback is not an explicit timer.
    timers: dict[str, PendingTimer] = {}
    calls: dict[str, ToolCallInvoked] = {}
    count = 0
    for event in events:
        if isinstance(event, (RoundAdvanced, RoundEnded, SimulationEnded)):
            timers.clear()
            calls.clear()
        elif isinstance(event, ToolCallInvoked):
            calls.pop(event.agent_id, None)
            if event.tool_name == READ_NOTIFICATIONS_TOOL_NAME:
                calls[event.agent_id] = event
        elif isinstance(event, WaitRegistered):
            count += 1
            call = calls.pop(event.agent_id, None)
            if (
                call is not None
                and event.deadline_s is not None
                and (
                    event.virtual_deadline_s is not None
                    or call.arguments.get("timeout_s") is not None
                )
            ):
                timers[event.agent_id] = PendingTimer(wait=event, call=call)
        elif isinstance(event, ToolResultReceived):
            # A second crash can fall between the restored result and AgentResumed.
            timer = timers.get(event.agent_id)
            if timer is not None and timer.call.call_id == event.call_id:
                del timers[event.agent_id]
        elif isinstance(event, AgentResumed):
            timers.pop(event.agent_id, None)
    return state._replace(pending_timers=tuple(timers.values()), wait_count=count)


def _find_message_timestamp(
    events: list[SimulationEvent],
    target_message_id: str,
) -> datetime:
    """Find the timestamp of the MessageSent event with the given message_id.

    Raises ``ValueError`` if no matching event exists.
    """
    for event in events:
        if isinstance(event, MessageSent) and event.message.message_id == target_message_id:
            return event.timestamp

    raise ValueError(
        f"No MessageSent event with message_id={target_message_id!r} found in the log."
    )


class RoundEndCutoff(NamedTuple):
    """Where a run's events are cut to keep every round up to ``round_end``.

    ``event_id`` is the run's ``RoundAdvanced(round_end + 1)``, or the empty
    string when the run never advanced past ``round_end``. ``timestamp`` is that
    event's timestamp, or the run's last event's when there is none.
    ``cutoff_round`` is ``round_end + 1``, the exclusive bound
    ``build_message_history`` takes.
    """

    event_id: str
    timestamp: datetime
    cutoff_round: int


def last_advanced_round(events: list[SimulationEvent]) -> int:
    """The highest round a ``RoundAdvanced`` in ``events`` opened, or 0 when none did."""
    return max(
        (event.round_number for event in events if isinstance(event, RoundAdvanced)),
        default=0,
    )


def resolve_round_end_cutoff(events: list[SimulationEvent], round_end: int) -> RoundEndCutoff:
    """Locate the cut that keeps rounds ``1..round_end`` of ``events``.

    Raises ``ValueError`` when ``round_end`` is below 1 or the run never reached it.
    """
    if round_end < 1:
        raise ValueError(f"the round to cut at must be >= 1 (got {round_end})")
    max_round = last_advanced_round(events=events)
    cutoff_event = next(
        (
            event
            for event in events
            if isinstance(event, RoundAdvanced) and event.round_number == round_end + 1
        ),
        None,
    )
    if max_round < round_end:
        raise ValueError(
            f"the run did not reach round {round_end} (max observed round: {max_round})"
        )
    if cutoff_event is None:
        return RoundEndCutoff(
            event_id="", timestamp=events[-1].timestamp, cutoff_round=round_end + 1
        )
    return RoundEndCutoff(
        event_id=cutoff_event.event_id,
        timestamp=cutoff_event.timestamp,
        cutoff_round=round_end + 1,
    )


def find_event_timestamp(
    events: list[SimulationEvent],
    target_event_id: str,
) -> datetime:
    """Find the timestamp of any event by ``event_id``.

    Raises ``ValueError`` if no matching event exists.
    """
    for event in events:
        if event.event_id == target_event_id:
            return event.timestamp

    raise ValueError(f"No event with event_id={target_event_id!r} found in the log.")


def find_first_registration(
    events: list[SimulationEvent],
    agent_id: str,
) -> AgentRegistered:
    """Locate the first ``AgentRegistered`` event for ``agent_id`` in ``events``.

    Used when an agent's history is rebuilt from a different run's events: the
    system prompt for the rebuilt history must come from that run, not the live
    one.

    Raises ``ValueError`` if no matching event exists.
    """
    for event in events:
        if isinstance(event, AgentRegistered) and event.agent_id == agent_id:
            return event
    raise ValueError(
        f"No AgentRegistered event for agent_id={agent_id!r} in the imported event stream."
    )
