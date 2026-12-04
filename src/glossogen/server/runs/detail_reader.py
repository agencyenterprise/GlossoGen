"""Loads and parses a full JSONL simulation log into a RunDetailResponse."""

import asyncio
import logging
from datetime import datetime
from pathlib import Path

import aiofiles
import orjson

from glossogen.evaluation.reports.evaluation_report import load_report_tolerant
from glossogen.model_catalog.token_pricing import BilledModel, usage_cost_usd
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    AgentRunCycleFailed,
    AgentSwappedMidRun,
    ChannelCreated,
    ClosingPromptAnswered,
    ClosingPromptFailed,
    ContextCompacted,
    InjectionDelivered,
    LLMResponseReceived,
    MessageSent,
    PostmortemStarted,
    RoundAdvanced,
    RoundEnded,
    RoundResultRecorded,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
    ToolCallInvoked,
    ToolResultReceived,
    UnrecognizedEvent,
)
from glossogen.models.event_base import TokenUsage
from glossogen.models.tool_call_key import tool_call_key
from glossogen.run_storage.derivation_manifest_reader import (
    own_events_start,
    read_cross_run_replace_agent_source,
    read_fork_at_round_source,
    read_fork_source,
    read_replace_agent_source,
)
from glossogen.run_storage.eval_manifest import read_eval_manifest
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.jsonl_lines import iter_nonblank_lines
from glossogen.run_storage.protocol_agreement_file import read_protocol_agreement
from glossogen.run_storage.run_discovery import completed_run_duration_seconds, unended_run_status
from glossogen.run_storage.run_file_paths import evaluation_report_path
from glossogen.run_storage.run_labels_file import read_run_labels
from glossogen.scenario_contract.primary_channel_resolution import resolve_recorded_primary_channels
from glossogen.scenario_contract.run_detail_types import AgentDetail, ChannelMessage
from glossogen.server.runs.models import (
    AgentObservationResponse,
    AgentRunCycleFailedEntry,
    AgentSwapEventDTO,
    AgentTokenUsageResponse,
    ClosingExchangeEntry,
    ClosingExchangeStatus,
    ContextCompactionEventDTO,
    DebugLogEntry,
    DerivedRunReference,
    EvalCostResponse,
    EvalReportResponse,
    MeasurementResponse,
    ReasoningEntry,
    ReasoningKind,
    RoundEnding,
    RoundInjection,
    RoundObservationResponse,
    RoundResult,
    RunDetailResponse,
    ToolUseEntry,
    UnrecognizedEventEntry,
)
from glossogen.server.runs.reasoning_entries import reasoning_entries_of
from glossogen.server.runs.scenario_extension import scenario_extension

logger = logging.getLogger(__name__)


async def load_evaluation_report(report_path: Path) -> EvalReportResponse | None:
    """Load an evaluation report, or None when it does not exist or cannot be read.

    An unreadable report is logged and treated as absent, as the runs list, the
    exports and the MCP browser treat it, so it costs the run its evaluation rather
    than failing the request.
    """
    try:
        report = await load_report_tolerant(report_path=report_path)
    except Exception:
        logger.exception("Could not read the evaluation report at %s", report_path)
        return None
    if report is None:
        return None

    measurements = [
        MeasurementResponse(
            metric_name=m.metric_name,
            score=m.score,
            score_unit=m.score_unit,
            summary=m.summary,
            per_round=[
                RoundObservationResponse(
                    round_number=obs.round_number, value=obs.value, note=obs.note
                )
                for obs in m.per_round
            ],
            per_agent=[
                AgentObservationResponse(agent_id=obs.agent_id, value=obs.value, note=obs.note)
                for obs in m.per_agent
            ],
        )
        for m in report.measurements
    ]

    cost = report.evaluation_cost
    eval_cost = EvalCostResponse(
        input_tokens=cost.usage.input_tokens,
        output_tokens=cost.usage.output_tokens,
        cache_read_input_tokens=cost.usage.cache_read_input_tokens,
        cache_creation_input_tokens=cost.usage.cache_creation_input_tokens,
        estimated_cost_usd=cost.estimated_cost_usd,
        model=cost.model,
        provider_name=cost.provider_name,
    )

    return EvalReportResponse(measurements=measurements, evaluation_cost=eval_cost)


def _load_debug_logs_sync(debug_log_path: Path) -> list[DebugLogEntry]:
    """Parse debug JSONL synchronously; intended to be called via asyncio.to_thread."""
    entries: list[DebugLogEntry] = []
    with open(debug_log_path, mode="rb") as f:
        for line in iter_nonblank_lines(lines=f):
            try:
                raw = orjson.loads(line)
                entries.append(
                    DebugLogEntry(
                        timestamp=raw["timestamp"],
                        logger_name=raw["logger"],
                        level=raw["level"],
                        message=raw["message"],
                    )
                )
            except KeyError, orjson.JSONDecodeError:
                logger.exception("Skipping malformed debug log entry in %s", debug_log_path)
    return entries


async def load_debug_logs(debug_log_path: Path) -> list[DebugLogEntry]:
    """Load debug log entries from a JSONL file, returning an empty list if it does not exist."""
    if not debug_log_path.exists():
        return []
    return await asyncio.to_thread(_load_debug_logs_sync, debug_log_path)


def _link_reasoning_to_channels(
    reasoning: list[ReasoningEntry],
    messages: list[ChannelMessage],
) -> None:
    """Associate each reasoning entry with the channels of surrounding send_message calls.

    For each agent, walks their events in timestamp order and tags each reasoning
    entry with the channel of the previous send and the next send. This lets the
    frontend show only reasoning relevant to the selected channel.
    """
    agent_events: dict[str, list[ReasoningEntry | ChannelMessage]] = {}
    for r in reasoning:
        agent_events.setdefault(r.sender_agent_id, []).append(r)
    for m in messages:
        agent_events.setdefault(m.sender_agent_id, []).append(m)

    for agent_id in agent_events:
        items = sorted(agent_events[agent_id], key=lambda x: x.timestamp)

        prev_channel = ""
        pending_reasoning: list[ReasoningEntry] = []

        for item in items:
            if isinstance(item, ChannelMessage):
                for r in pending_reasoning:
                    channels: set[str] = set()
                    if prev_channel:
                        channels.add(prev_channel)
                    channels.add(item.channel_id)
                    r.channel_ids = sorted(channels)
                pending_reasoning = []
                prev_channel = item.channel_id
            else:
                pending_reasoning.append(item)

        for r in pending_reasoning:
            if prev_channel:
                r.channel_ids = [prev_channel]


async def load_run_detail(
    log_path: Path,
    children: list[DerivedRunReference],
) -> RunDetailResponse:
    """Parse all events from a JSONL log and assemble a RunDetailResponse.

    ``children`` is the list of derived runs surfaced as the parent→child
    link on the FE. Callers without DB access (PDF / MCP browser) pass an
    empty list; the request-path router populates it via
    ``build_derived_run_references``.
    """
    events: list[SimulationEvent] = await load_events(log_path=log_path)

    run_dir = log_path.parent
    fork_source = read_fork_source(run_dir=run_dir)
    replace_agent_source = read_replace_agent_source(run_dir=run_dir)
    cross_run_replace_agent_source = read_cross_run_replace_agent_source(run_dir=run_dir)
    fork_at_round_source = read_fork_at_round_source(run_dir=run_dir)
    own_events_from = own_events_start(run_dir=run_dir)

    run_id = ""
    scenario_name = ""
    scenario_description = ""
    scenario_config: dict[str, object] = {}
    provider = "unknown"
    timestamp = None
    channel_ids: list[str] = []
    agents_by_id: dict[str, AgentDetail] = {}
    direct_channels_by_agent: dict[str, list[str]] = {}
    agent_swap_events: list[AgentSwapEventDTO] = []
    context_compaction_events: list[ContextCompactionEventDTO] = []
    messages: list[ChannelMessage] = []
    reasoning: list[ReasoningEntry] = []
    tool_use: list[ToolUseEntry] = []
    run_cycle_failures: list[AgentRunCycleFailedEntry] = []
    closing_exchanges: list[ClosingExchangeEntry] = []
    round_endings: list[RoundEnding] = []
    round_results: list[RoundResult] = []
    round_injections: list[RoundInjection] = []
    unrecognized_events: list[UnrecognizedEventEntry] = []
    # Postmortem injections share the InjectionDelivered event shape with
    # round-start injections; they always follow a PostmortemStarted for the
    # round and precede the next RoundAdvanced. Track the phase so the
    # postmortem discussion-phase boilerplate is excluded from round_injections.
    in_postmortem = False
    total_messages = 0
    total_cost_usd = 0.0
    duration_seconds = 0.0
    status = None

    # Keyed by tool_call_key: two agents of a run can log the same call_id.
    tool_use_by_call_key: dict[str, ToolUseEntry] = {}
    pending_tool_results_by_call_key: dict[str, ToolResultReceived] = {}
    billed_by_agent: dict[str, BilledModel] = {}
    cost_from_tokens = 0.0
    agent_tokens = AgentTokenUsageResponse(
        input_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )

    for event in events:
        if isinstance(event, SimulationStarted):
            run_id = event.run_id
            scenario_name = event.scenario_name
            scenario_description = event.scenario_description
            scenario_config = event.scenario_config
            provider = event.provider
            timestamp = event.timestamp
            channel_ids = list(event.channel_ids)
        elif isinstance(event, ChannelCreated):
            channel_ids = [*channel_ids, event.channel_id]
            for member_id in event.member_agent_ids:
                direct_channels_by_agent.setdefault(member_id, []).append(event.channel_id)
                member = agents_by_id.get(member_id)
                if member is not None:
                    member.channel_ids = [*member.channel_ids, event.channel_id]
        elif isinstance(event, AgentRegistered):
            # A re-registration (resume, fork, swap) lists the declared channels;
            # the direct channels the agent already belongs to are kept.
            agents_by_id[event.agent_id] = AgentDetail(
                agent_id=event.agent_id,
                role_name=event.role_name,
                channel_ids=[
                    *event.channel_ids,
                    *direct_channels_by_agent.get(event.agent_id, []),
                ],
                tool_names=event.tool_names,
                model=event.model,
                provider=event.provider,
                model_settings=event.model_settings,
                system_prompt=event.system_prompt,
            )
            billed_by_agent[event.agent_id] = BilledModel(
                model=event.model, provider=event.provider
            )

        elif isinstance(event, AgentSwappedMidRun):
            registered = agents_by_id.get(event.agent_id)
            # A swap logged before settings were recorded kept its predecessor's.
            if event.model_settings is not None:
                swap_settings = event.model_settings
            elif registered is not None:
                swap_settings = registered.model_settings
            else:
                swap_settings = AgentModelSettings()
            agent_swap_events.append(
                AgentSwapEventDTO(
                    agent_id=event.agent_id,
                    round_number=event.round_number,
                    timestamp=event.timestamp,
                    new_model=event.new_model,
                    new_provider=event.new_provider,
                    model_settings=swap_settings,
                    system_prompt=registered.system_prompt if registered else "",
                )
            )
            billed_by_agent[event.agent_id] = BilledModel(
                model=event.new_model, provider=event.new_provider
            )

        elif isinstance(event, ContextCompacted):
            context_compaction_events.append(
                ContextCompactionEventDTO(
                    agent_id=event.agent_id,
                    round_number=event.round_number,
                    timestamp=event.timestamp,
                    provider_name=event.provider_name,
                    summary_char_count=event.summary_char_count,
                    summary_text=event.summary_text,
                )
            )

        elif isinstance(event, ToolCallInvoked):
            total_messages += 1
            tu_entry = ToolUseEntry(
                message_id=f"{event.event_id}-{event.call_id}",
                sender_agent_id=event.agent_id,
                tool_name=event.tool_name,
                call_id=event.call_id,
                arguments=event.arguments,
                result=None,
                timestamp=event.timestamp,
                result_timestamp=None,
                round_number=event.round_number,
                result_round_number=None,
            )
            call_key = tool_call_key(agent_id=event.agent_id, call_id=event.call_id)
            pending_result = pending_tool_results_by_call_key.pop(call_key, None)
            if pending_result is not None:
                tu_entry.result = pending_result.result
                tu_entry.result_timestamp = pending_result.timestamp
                tu_entry.result_round_number = pending_result.round_number
            tool_use.append(tu_entry)
            tool_use_by_call_key[call_key] = tu_entry

        elif isinstance(event, LLMResponseReceived):
            # A derived run's cloned responses are its source's spend.
            if own_events_from is None or event.timestamp >= own_events_from:
                _add_token_usage(totals=agent_tokens, usage=event.usage)
                cost_from_tokens += _priced_usage(
                    billed=billed_by_agent.get(event.agent_id),
                    at=event.timestamp,
                    usage=event.usage,
                )

            # The response's exposed reasoning and its text, as separate entries.
            for entry in reasoning_entries_of(event=event):
                if entry.kind is ReasoningKind.TEXT:
                    total_messages += 1
                reasoning.append(entry)

            # Fallback for runs predating ToolCallInvoked: create tool_use
            # entries from the LLMResponseReceived when none was created yet.
            for tc in event.tool_calls:
                call_key = tool_call_key(agent_id=event.agent_id, call_id=tc.call_id)
                if call_key in tool_use_by_call_key:
                    continue
                total_messages += 1
                tu_entry = ToolUseEntry(
                    message_id=f"{event.event_id}-{tc.call_id}",
                    sender_agent_id=event.agent_id,
                    tool_name=tc.tool_name,
                    call_id=tc.call_id,
                    arguments=tc.arguments,
                    result=None,
                    timestamp=event.timestamp,
                    result_timestamp=None,
                    round_number=event.round_number,
                    result_round_number=None,
                )
                pending_result = pending_tool_results_by_call_key.pop(call_key, None)
                if pending_result is not None:
                    tu_entry.result = pending_result.result
                    tu_entry.result_timestamp = pending_result.timestamp
                    tu_entry.result_round_number = pending_result.round_number
                tool_use.append(tu_entry)
                tool_use_by_call_key[call_key] = tu_entry

        elif isinstance(event, ToolResultReceived):
            call_key = tool_call_key(agent_id=event.agent_id, call_id=event.call_id)
            matched = tool_use_by_call_key.get(call_key)
            if matched is not None:
                matched.result = event.result
                matched.result_timestamp = event.timestamp
                matched.result_round_number = event.round_number
            else:
                # Some runs log tool results before the parent LLM response block.
                pending_tool_results_by_call_key[call_key] = event

        elif isinstance(event, (ClosingPromptAnswered, ClosingPromptFailed)):
            _add_token_usage(totals=agent_tokens, usage=event.usage)
            cost_from_tokens += _priced_usage(
                billed=billed_by_agent.get(event.agent_id), at=event.timestamp, usage=event.usage
            )
            closing_exchanges.append(_closing_exchange_entry(event=event))

        elif isinstance(event, AgentRunCycleFailed):
            run_cycle_failures.append(
                AgentRunCycleFailedEntry(
                    message_id=event.event_id,
                    agent_id=event.agent_id,
                    timestamp=event.timestamp,
                    round_number=event.round_number,
                    cycle=event.cycle,
                    error_type=event.error_type,
                    message=event.message,
                )
            )

        elif isinstance(event, MessageSent):
            total_messages += 1
            msg = event.message
            messages.append(
                ChannelMessage(
                    message_id=msg.message_id,
                    channel_id=msg.channel_id,
                    sender_agent_id=msg.sender_agent_id,
                    sender_display_name=msg.sender_display_name,
                    text=msg.text,
                    timestamp=msg.timestamp,
                    round_number=event.round_number,
                    token_count=event.token_count,
                    drawing=msg.drawing,
                )
            )

        elif isinstance(event, RoundEnded):
            round_endings.append(
                RoundEnding(
                    round_number=event.round_number,
                    trigger=event.trigger,
                    timestamp=event.timestamp,
                )
            )

        elif isinstance(event, RoundResultRecorded):
            round_results.append(
                RoundResult(
                    round_number=event.round_number,
                    success=event.success,
                    team_id=event.team_id,
                    reason=event.reason,
                )
            )

        elif isinstance(event, PostmortemStarted):
            in_postmortem = True

        elif isinstance(event, RoundAdvanced):
            in_postmortem = False

        elif isinstance(event, InjectionDelivered):
            if not in_postmortem:
                round_injections.append(
                    RoundInjection(
                        round_number=event.round_number,
                        agent_id=event.agent_id,
                        text=event.text,
                        timestamp=event.timestamp,
                    )
                )

        elif isinstance(event, UnrecognizedEvent):
            unrecognized_events.append(
                UnrecognizedEventEntry(
                    event_id=event.event_id,
                    event_type=event.event_type,
                    round_number=event.round_number,
                    timestamp=event.timestamp,
                    payload=event.payload,
                )
            )

        elif isinstance(event, SimulationEnded):
            status = event.reason
            total_cost_usd = event.total_cost_usd
            if timestamp is not None:
                duration_seconds = completed_run_duration_seconds(
                    run_dir=run_dir,
                    started_at=timestamp,
                    ended_at=event.timestamp,
                    fork_source=fork_source,
                    replace_agent_source=replace_agent_source,
                    cross_run_replace_agent_source=cross_run_replace_agent_source,
                    fork_at_round_source=fork_at_round_source,
                )

    agents = list(agents_by_id.values())

    # When the simulation hasn't logged a SimulationEnded yet (or it logged
    # zero cost), fall back to the per-agent token-based cost accumulated
    # during the walk. A derived run's responses cloned from its source are
    # left out of it, so only the derived run's own spend is reflected.
    if total_cost_usd <= 0:
        total_cost_usd = cost_from_tokens

    _link_reasoning_to_channels(reasoning=reasoning, messages=messages)

    if timestamp is None:
        raise ValueError(f"No SimulationStarted event found in {log_path}")

    if status is None:
        status = unended_run_status(run_dir=run_dir)
    report_path = evaluation_report_path(run_dir=run_dir, scenario_name=scenario_name)
    evaluation = await load_evaluation_report(report_path=report_path)
    protocol_agreement = await read_protocol_agreement(run_dir=run_dir)
    eval_manifest = read_eval_manifest(run_dir=run_dir)
    evaluation_in_progress = eval_manifest is not None
    has_eval_log_file = (run_dir / "eval_stdout.log").exists()

    extension = scenario_extension(scenario_name=scenario_name)
    if extension is not None:
        scenario_extras = extension.build_extras(
            events=events, agents_by_id=agents_by_id, messages=messages
        )
    else:
        scenario_extras = None

    primary_channel_ids = resolve_recorded_primary_channels(
        scenario_name=scenario_name, scenario_config=scenario_config, events=events
    ).channel_ids

    labels = await asyncio.to_thread(read_run_labels, run_dir=run_dir)
    note = await _read_note(run_dir=run_dir)

    # For forked / replace-agent runs, the displayed start time is when
    # the derived run was created, not when the original parent started.
    if fork_source is not None:
        timestamp = fork_source.forked_at
    elif replace_agent_source is not None:
        timestamp = replace_agent_source.replaced_at
    elif cross_run_replace_agent_source is not None:
        timestamp = cross_run_replace_agent_source.replaced_at
    elif fork_at_round_source is not None:
        timestamp = fork_at_round_source.forked_at

    return RunDetailResponse(
        run_id=run_id,
        scenario_name=scenario_name,
        scenario_description=scenario_description,
        scenario_config=scenario_config,
        timestamp=timestamp,
        total_messages=total_messages,
        total_cost_usd=total_cost_usd,
        agent_token_usage=agent_tokens,
        duration_seconds=duration_seconds,
        status=status,
        channel_ids=channel_ids,
        primary_channel_ids=primary_channel_ids,
        provider=provider,
        agents=agents,
        agent_swap_events=agent_swap_events,
        context_compaction_events=context_compaction_events,
        messages=messages,
        reasoning=reasoning,
        tool_use=tool_use,
        run_cycle_failures=run_cycle_failures,
        closing_exchanges=closing_exchanges,
        evaluation=evaluation,
        protocol_agreement=protocol_agreement,
        evaluation_in_progress=evaluation_in_progress,
        has_eval_log_file=has_eval_log_file,
        fork_source=fork_source,
        replace_agent_source=replace_agent_source,
        cross_run_replace_agent_source=cross_run_replace_agent_source,
        fork_at_round_source=fork_at_round_source,
        children=children,
        labels=labels,
        note=note,
        round_endings=round_endings,
        round_results=round_results,
        round_injections=round_injections,
        unrecognized_events=unrecognized_events,
        scenario_extras=scenario_extras,
    )


def _add_token_usage(totals: AgentTokenUsageResponse, usage: TokenUsage) -> None:
    """Add one model exchange's token counts to the run's totals."""
    totals.input_tokens += usage.input_tokens
    totals.output_tokens += usage.output_tokens
    totals.reasoning_tokens += usage.reasoning_tokens
    totals.cache_read_input_tokens += usage.cache_read_input_tokens
    totals.cache_creation_input_tokens += usage.cache_creation_input_tokens


def _priced_usage(billed: BilledModel | None, at: datetime, usage: TokenUsage) -> float:
    """``usage`` priced for the agent's billed model at ``at``, adding nothing when unpriced."""
    if billed is None:
        return 0.0
    cost = usage_cost_usd(
        model=billed.model,
        provider=billed.provider,
        at=at,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_input_tokens,
        cache_write_tokens=usage.cache_creation_input_tokens,
    )
    if cost is None:
        return 0.0
    return cost


def _closing_exchange_entry(
    event: ClosingPromptAnswered | ClosingPromptFailed,
) -> ClosingExchangeEntry:
    """One agent's closing exchange as the run page shows it."""
    if isinstance(event, ClosingPromptAnswered):
        return ClosingExchangeEntry(
            message_id=event.event_id,
            agent_id=event.agent_id,
            model=event.model,
            prompt=event.prompt,
            status=ClosingExchangeStatus.ANSWERED,
            answer=event.answer,
            failure=None,
            timestamp=event.timestamp,
            round_number=event.round_number,
        )
    return ClosingExchangeEntry(
        message_id=event.event_id,
        agent_id=event.agent_id,
        model=event.model,
        prompt=event.prompt,
        status=ClosingExchangeStatus.FAILED,
        answer=None,
        failure=_failure_text(error_type=event.error_type, message=event.message),
        timestamp=event.timestamp,
        round_number=event.round_number,
    )


def _failure_text(error_type: str, message: str) -> str:
    """The error type, followed by its message when it has one.

    A timeout and a cancellation carry an empty message, which would otherwise
    leave a dangling colon.
    """
    if not message:
        return error_type
    return f"{error_type}: {message}"


async def _read_note(run_dir: Path) -> str | None:
    """Read note.md from the run directory, returning None if it does not exist."""
    note_path = run_dir / "note.md"
    if not note_path.exists():
        return None
    async with aiofiles.open(note_path, mode="r") as f:
        return await f.read()
