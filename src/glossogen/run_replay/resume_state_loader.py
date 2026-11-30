"""Building the rewind state a resumed run starts from.

One entry point, :func:`load_resume_state`, covers the resumed shapes: a
cross-run replace-agent run (an imported agent carries another run's history), a
replace-agent or fork-at-round run (anchored at a fork boundary by its
manifest), and a plain ``--resume`` of an interrupted run (no fork manifest). A
history-transfer run resumes the plain way, with each transferred seat's saved
history put back in front of its turns.

A fork whose boundary was the source's final round has no ``RoundAdvanced`` for
the round it should enter: its clone ends with the boundary round completed.
:func:`load_resume_state` detects that from the log itself (the last advanced
round is one behind the manifest's entry round) and marks the state with
``enter_round_by_advancing`` so the supervisor advances into the entry round
instead of re-opening a finished one.

Crash recovery classifies what the log holds past the manifest's anchor. Agent
re-registrations alone mean a launch that never got going, so the boundary
anchor still applies. Agent activity is the event types history reconstruction
consumes, an exact set by construction; everything else (a fresh advance,
injection delivery attempts, a round that ended with no agent activity, scenario
and world events the clock flushes while opening a round) is progress the anchor
would replay, so recovery re-anchors at the log's end. An injection suppresses
redelivery only when a completed ``read_notifications`` result contains it.
Play is also recovered at the log's end for replace-agent and
fork-at-round runs, with the manifest's seeding filters bounded to the
predecessor's rounds so the replacement keeps its own turns. A cross-run fork
whose imported agent may have played is refused instead: its history is
rebuilt exclusively from source B's events, so post-boundary turns cannot be
re-seeded.
"""

import logging
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.channel_visibility import (
    ChannelVisibility,
    ChannelVisibilityFromRound,
    ChannelVisibilityFull,
    ChannelVisibilityNone,
)
from glossogen.models.event import (
    AgentConnected,
    AgentRegistered,
    ContextCompacted,
    LLMResponseReceived,
    MessageSent,
    SimulationEvent,
    ToolCallInvoked,
    ToolResultReceived,
)
from glossogen.run_replay.message_rewind import (
    AgentHistoryFilter,
    ImportedHistory,
    RewindState,
    build_rewind_state_at_event,
    build_rewind_state_from_log_end,
    find_event_timestamp,
)
from glossogen.run_replay.transferred_history import splice_transferred_histories
from glossogen.run_storage.cross_run_replace_manifest import read_cross_run_replace_manifest
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.replace_manifest import read_replace_manifest
from glossogen.run_storage.run_archive import resume_round_from_log
from glossogen.run_storage.run_file_paths import event_log_path

logger = logging.getLogger(__name__)


class ReplaceManifestInfo(NamedTuple):
    """Replace-agent / fork-at-round manifest fields needed at resume time.

    ``replaced_agent_id`` is ``None`` for a fork-at-round run; the resume code
    path then treats every agent as a non-replaced agent (full reconstructed
    history, no channel-visibility filtering). ``entry_round`` is the round the
    fork enters, recorded in the manifest as ``round_start``.
    ``history_floor_round`` is the manifest's floor for the replaced seat's
    non-channel tool calls.
    """

    replaced_agent_id: str | None
    channel_visibility: dict[str, ChannelVisibility]
    history_floor_round: int | None
    target_event_id: str
    entry_round: int
    replacement_provider: str | None


class CrossRunManifestInfo(NamedTuple):
    """Cross-run replace-agent manifest fields needed to configure resume."""

    replaced_agent_id: str
    channel_visibility: dict[str, ChannelVisibility]
    target_event_id: str
    entry_round: int
    imported_history_path: Path
    source_b_round_end: int
    source_b_cutoff_event_id: str
    imported_provider: str


class ForkProgress(Enum):
    """How far past its boundary anchor a fork's log has grown."""

    PRISTINE = "pristine"
    ADVANCED = "advanced"
    PLAYED = "played"


_LAUNCH_BOOKKEEPING_EVENT_TYPES = (
    AgentRegistered,
    AgentConnected,
)

# The event types an agent's own activity produces: exactly what
# ``build_message_history`` reads into a reconstructed history, plus the
# channel state ``MessageSent`` carries and the live-context compaction a
# rebuild cannot reproduce. The set is exact by construction, so any other
# event type past the anchor is clock, world, or scenario lifecycle that
# recovery keeps by re-anchoring at the log's end.
_AGENT_ACTIVITY_EVENT_TYPES = (
    MessageSent,
    LLMResponseReceived,
    ToolCallInvoked,
    ToolResultReceived,
    ContextCompacted,
)


def _channel_visibility_from_manifest(
    visible_channels: list[str],
    blocked_channels: list[str],
    history_floors: dict[str, int],
) -> dict[str, ChannelVisibility]:
    """Translate replace-agent manifest channel lists into a visibility dict.

    ``visible_channels`` (channels whose prior history remains visible)
    map to ``ChannelVisibilityFull``, except channels named in
    ``history_floors`` which map to ``ChannelVisibilityFromRound`` (their
    history is windowed from the floor round onward). ``blocked_channels``
    (channels whose tool calls are stripped from the predecessor's
    history) map to ``ChannelVisibilityNone``. Channels not in any list
    are omitted (caller decides default behaviour).
    """
    result: dict[str, ChannelVisibility] = {}
    for channel_id in visible_channels:
        floor = history_floors.get(channel_id)
        if floor is None:
            result[channel_id] = ChannelVisibilityFull()
        else:
            result[channel_id] = ChannelVisibilityFromRound(round_floor=floor)
    for channel_id in blocked_channels:
        result[channel_id] = ChannelVisibilityNone()
    return result


def read_replace_manifest_info(run_dir: Path) -> ReplaceManifestInfo | None:
    """Read ``replace_manifest.json`` if present and project to resume fields."""
    manifest = read_replace_manifest(run_dir=run_dir)
    if manifest is None:
        return None
    return ReplaceManifestInfo(
        replaced_agent_id=manifest.replaced_agent_id,
        channel_visibility=_channel_visibility_from_manifest(
            visible_channels=list(manifest.channels_with_visible_history),
            blocked_channels=list(manifest.blocked_tool_call_channels),
            history_floors=dict(manifest.channel_history_floors),
        ),
        history_floor_round=manifest.history_floor_round,
        target_event_id=manifest.target_event_id,
        entry_round=manifest.round_start,
        replacement_provider=manifest.replacement_provider,
    )


def read_cross_run_manifest_info(run_dir: Path) -> CrossRunManifestInfo | None:
    """Read ``cross_run_replace_manifest.json`` if present and project to resume fields."""
    manifest = read_cross_run_replace_manifest(run_dir=run_dir)
    if manifest is None:
        return None
    return CrossRunManifestInfo(
        replaced_agent_id=manifest.replaced_agent_id,
        channel_visibility=_channel_visibility_from_manifest(
            visible_channels=list(manifest.channels_with_visible_history),
            blocked_channels=list(manifest.blocked_tool_call_channels),
            history_floors={},
        ),
        target_event_id=manifest.target_event_id,
        entry_round=manifest.round_start,
        imported_history_path=run_dir / manifest.imported_history_source,
        source_b_round_end=manifest.source_b_round_end,
        source_b_cutoff_event_id=manifest.source_b_cutoff_event_id,
        imported_provider=manifest.imported_provider,
    )


def classify_fork_progress(
    events: list[SimulationEvent],
    target_event_id: str,
) -> ForkProgress:
    """Classify what the fork's log holds past its boundary anchor.

    A launch appends agent re-registrations before anything happens, so those
    alone still mean a first launch (``PRISTINE``). Agent activity means the
    fork played (``PLAYED``); the set of event types agents produce is exact,
    because history reconstruction reads precisely those types. Anything else
    is clock, world, or scenario lifecycle the clock flushes while opening a
    round (a fresh advance, injections, a scenario's case events from
    ``on_round_advanced``), which a boundary-anchored rebuild would replay
    (``ADVANCED``).
    """
    anchor_seen = False
    progress = ForkProgress.PRISTINE
    for event in events:
        if anchor_seen:
            if isinstance(event, _AGENT_ACTIVITY_EVENT_TYPES):
                return ForkProgress.PLAYED
            if isinstance(event, _LAUNCH_BOOKKEEPING_EVENT_TYPES):
                continue
            progress = ForkProgress.ADVANCED
            continue
        if event.event_id == target_event_id:
            anchor_seen = True
    return progress


def apply_fork_boundary(state: RewindState, entry_round: int) -> RewindState:
    """Mark the state to advance when the clone ends at a completed boundary.

    A fork whose boundary was the source's final round has no
    ``RoundAdvanced(entry_round)``: the clone's last advanced round is
    ``entry_round - 1``. The supervisor must then advance into the entry round.
    A state at or past the entry round needs no advance; recovery of a fork
    that already logged its fresh ``RoundAdvanced`` lands here, which is what
    keeps the advance from being recorded twice.
    The message-count snapshot for the entry round is synthesized from the
    walked messages, because ``ChannelVisibilityFromRound(entry_round)`` on a
    replaced agent would otherwise find no snapshot and fall back to a join
    index of zero, silently granting full history.
    """
    if state.round_number >= entry_round:
        return state
    if state.round_number != entry_round - 1:
        raise ValueError(
            f"clone is inconsistent with its manifest: last advanced round is "
            f"{state.round_number} but the manifest enters round {entry_round}"
        )
    snapshot = dict(state.channel_message_count_at_round_start)
    snapshot[entry_round] = {
        channel_id: len(messages) for channel_id, messages in state.messages_by_channel.items()
    }
    return state._replace(
        enter_round_by_advancing=True,
        channel_message_count_at_round_start=snapshot,
    )


def _boundary_anchored_visibility(
    channel_visibility: dict[str, ChannelVisibility],
    entry_round: int,
) -> dict[str, ChannelVisibility]:
    """Anchor hidden channels at the fork boundary instead of the recovery point.

    ``ChannelVisibilityNone`` translates to a join index of every message so
    far, which at recovery time is the crash point: messages the replacement
    had already seen on that channel would become hidden. ``FromRound`` at the
    entry round pins the join index to the boundary count the original launch
    used, read from the entry round's message-count snapshot.
    """
    result: dict[str, ChannelVisibility] = {}
    for channel_id, visibility in channel_visibility.items():
        if isinstance(visibility, ChannelVisibilityNone):
            result[channel_id] = ChannelVisibilityFromRound(round_floor=entry_round)
        else:
            result[channel_id] = visibility
    return result


async def imported_seat_history_filter(cross_run_info: CrossRunManifestInfo) -> AgentHistoryFilter:
    """The filter that seeds a cross-run's imported seat from source B's log.

    Loads source B's events from ``imported_history_path`` and cuts them at Sim B's
    ``RoundAdvanced(source_b_round_end + 1)``, or at Sim B's last event when Sim B
    did not advance further.
    """
    imported_events = await load_events(log_path=cross_run_info.imported_history_path)
    if not imported_events:
        raise ValueError(
            f"imported history at {cross_run_info.imported_history_path} holds no events"
        )
    if cross_run_info.source_b_cutoff_event_id:
        imported_target_timestamp = find_event_timestamp(
            events=imported_events,
            target_event_id=cross_run_info.source_b_cutoff_event_id,
        )
    else:
        imported_target_timestamp = imported_events[-1].timestamp
    return AgentHistoryFilter(
        tool_calls_only=False,
        channel_visibility=cross_run_info.channel_visibility,
        history_floor_round=None,
        imported=ImportedHistory(
            events=tuple(imported_events),
            target_timestamp=imported_target_timestamp,
            cutoff_round=cross_run_info.source_b_round_end + 1,
        ),
        filter_below_round=None,
        split_parallel_tool_calls=cross_run_info.imported_provider == Provider.SELF_HOSTED,
    )


def replaced_seat_history_filter(replace_info: ReplaceManifestInfo) -> AgentHistoryFilter:
    """The filter that seeds a replace-agent run's replaced seat from its predecessor.

    Keeps the predecessor's tool calls on visible channels from the rounds before
    the entry round, its other tool calls from ``history_floor_round`` onward, and
    none of its text or thinking.
    """
    return AgentHistoryFilter(
        tool_calls_only=True,
        channel_visibility=replace_info.channel_visibility,
        history_floor_round=replace_info.history_floor_round,
        imported=None,
        filter_below_round=replace_info.entry_round,
        split_parallel_tool_calls=replace_info.replacement_provider == Provider.SELF_HOSTED,
    )


type ForkManifestInfo = ReplaceManifestInfo | CrossRunManifestInfo


def read_fork_manifest_info(run_dir: Path) -> ForkManifestInfo | None:
    """Read the derived run's manifest, or ``None`` for a run that was not derived.

    Each derivation writes its own manifest and a clone does not copy its
    source's, so a run holds at most one. The cross-run manifest is read first.
    """
    cross_run_info = read_cross_run_manifest_info(run_dir=run_dir)
    if cross_run_info is not None:
        return cross_run_info
    return read_replace_manifest_info(run_dir=run_dir)


def _fork_kind(manifest_info: ForkManifestInfo) -> str:
    """The derivation's name, for log lines."""
    if isinstance(manifest_info, CrossRunManifestInfo):
        return "Cross-run replace-agent"
    if manifest_info.replaced_agent_id is None:
        return "Fork-at-round"
    return "Replace-agent"


async def seeded_seat_filters(manifest_info: ForkManifestInfo) -> dict[str, AgentHistoryFilter]:
    """The history filter of the seat the manifest seeds, keyed by its agent id.

    A cross-run run seeds its imported seat from source B's log, a replace-agent
    run its replaced seat from the predecessor's turns. A fork-at-round run seeds
    no seat and gets an empty dict.
    """
    agent_id = manifest_info.replaced_agent_id
    if agent_id is None:
        return {}
    if isinstance(manifest_info, CrossRunManifestInfo):
        return {agent_id: await imported_seat_history_filter(cross_run_info=manifest_info)}
    return {agent_id: replaced_seat_history_filter(replace_info=manifest_info)}


def rebuild_fork_state(
    events: list[SimulationEvent],
    manifest_info: ForkManifestInfo,
    progress: ForkProgress,
    agent_filters: dict[str, AgentHistoryFilter],
) -> RewindState:
    """Rebuild a derived run's state from its log, before its seat and entry round apply.

    A pristine clone is rebuilt at the manifest's boundary event. When a seat is
    seeded, every agent's tool calls are then cut by round at the entry round,
    which keeps a call whose LLM cycle straddled the boundary. A clone that grew
    past the boundary is rebuilt at its own last event and cut by time, so the
    state walk carries every advance and verdict the previous launch logged. An
    injection stays eligible for redelivery until a tool result shows that the
    agent received it.
    """
    if progress is not ForkProgress.PRISTINE:
        return build_rewind_state_at_event(
            events=events,
            target_event_id=events[-1].event_id,
            cutoff_round=None,
            agent_filters=agent_filters,
        )
    cutoff_round: int | None = None
    if manifest_info.replaced_agent_id is not None:
        cutoff_round = manifest_info.entry_round
    return build_rewind_state_at_event(
        events=events,
        target_event_id=manifest_info.target_event_id,
        cutoff_round=cutoff_round,
        agent_filters=agent_filters,
    )


async def _load_fork_state(
    events: list[SimulationEvent],
    manifest_info: ForkManifestInfo,
) -> RewindState:
    """Resume a derived run, from its boundary or from where it crashed.

    A cross-run run whose imported seat already played is refused before source
    B's log is read. On recovery, the seeded seat's hidden channels stay anchored
    at the boundary: the state walk ends at the log's end, and a ``None``
    visibility resolved there would hide the post-boundary messages the seat had
    already seen. Its history filter keeps the manifest's visibility, windowed by
    ``filter_below_round`` for a replace-agent run.
    """
    progress = classify_fork_progress(
        events=events,
        target_event_id=manifest_info.target_event_id,
    )
    if progress is ForkProgress.PLAYED and isinstance(manifest_info, CrossRunManifestInfo):
        raise ValueError(
            "this cross-run fork already played past its boundary; crash "
            "recovery cannot re-seed the imported agent's post-boundary "
            "turns, so re-create the fork with cross-run-replace-agent"
        )
    kind = _fork_kind(manifest_info=manifest_info)
    if progress is ForkProgress.PRISTINE:
        logger.info(
            "%s run detected: entering round %d, seeded seat %s, channel_visibility=%s",
            kind,
            manifest_info.entry_round,
            manifest_info.replaced_agent_id,
            manifest_info.channel_visibility,
        )
    else:
        logger.info("%s run grew past its boundary; recovering at the log's end", kind)
    state = rebuild_fork_state(
        events=events,
        manifest_info=manifest_info,
        progress=progress,
        agent_filters=await seeded_seat_filters(manifest_info=manifest_info),
    )
    agent_id = manifest_info.replaced_agent_id
    if agent_id is not None:
        live_visibility = manifest_info.channel_visibility
        if progress is not ForkProgress.PRISTINE:
            live_visibility = _boundary_anchored_visibility(
                channel_visibility=manifest_info.channel_visibility,
                entry_round=manifest_info.entry_round,
            )
        state = state._replace(
            replaced_agent_ids=frozenset({agent_id}),
            replaced_agent_channel_visibility={agent_id: live_visibility},
        )
    return apply_fork_boundary(state=state, entry_round=manifest_info.entry_round)


async def load_resume_state(
    run_dir: Path,
    events: list[SimulationEvent],
) -> RewindState:
    """Build the rewind state for a resumed run from its directory and events.

    A derived run resumes from its manifest. A plain ``--resume`` has none, and
    a plain resume of a history-transfer run puts each transferred seat's saved
    history in front of its turns in the run.
    """
    manifest_info = read_fork_manifest_info(run_dir=run_dir)
    if manifest_info is None:
        return await splice_transferred_histories(
            run_dir=run_dir,
            events=events,
            state=build_rewind_state_from_log_end(events=events, agent_filters={}),
        )
    return await _load_fork_state(events=events, manifest_info=manifest_info)


def resume_first_round(resume_dir: Path | None, scenario_name: str) -> int:
    """Return the round this launch will open at, which fresh runs answer with 1.

    A resumed run inherits its source's schedule, and the boundaries below where
    it opens are ones the clock will never cross. The run's own log answers for
    a plain ``--resume``; a fork past the source's final round holds no
    ``RoundAdvanced`` for its entry round, so the manifest's entry round wins
    when it is higher. This is the preflight's projection of the decision
    :func:`load_resume_state` makes with the full event log in hand; the two
    live side by side so a change to one is a change to both.
    """
    if resume_dir is None:
        return 1
    first_round = resume_round_from_log(
        log_path=event_log_path(run_dir=resume_dir, scenario_name=scenario_name)
    )
    manifest_info = read_fork_manifest_info(run_dir=resume_dir)
    if manifest_info is None:
        return first_round
    return max(first_round, manifest_info.entry_round)
