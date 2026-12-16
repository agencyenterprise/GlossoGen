"""MCP server for browsing simulation runs, mounted inside the FastAPI app.

Exposes tools over Streamable HTTP for listing scenarios and runs, inspecting
run metadata and content, exporting run artifacts and per-agent threads, and
launching runs (full set in ``_TOOL_DEFS``). Designed for LLM clients (Claude
Code, Cursor) to query run data programmatically. All tools return structured
JSON.

Server construction is deferred to :func:`mount_mcp_browser` so that
OAuth configuration (which depends on environment variables) can be
injected at startup.
"""

import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl

from glossogen.atif_export.atif_models import AtifAgentExport
from glossogen.atif_export.atif_trajectory_builder import build_agent_trajectories_from_run_dir
from glossogen.evaluation.metric_core.metric_registry import available_metrics
from glossogen.model_catalog.provider_catalog import list_models, list_providers
from glossogen.run_export.export_run_record import load_export_run_record
from glossogen.run_storage.run_file_paths import debug_log_path, event_log_path
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.scenario_contract.loader import get_scenario_class, iter_scenario_classes
from glossogen.server.mcp.asgi_context import McpRunContextMiddleware
from glossogen.server.mcp.mcp_tool_rejection import surface_value_errors
from glossogen.server.mcp.models import (
    McpAgent,
    McpAgentModel,
    McpAgentObservation,
    McpCrossRunReplaceAgentSource,
    McpDebugLog,
    McpDerivedRun,
    McpExportArtifactsResult,
    McpForkAtRoundSource,
    McpForkSource,
    McpGetKnobsPresetResult,
    McpGetKnobsSchemaResult,
    McpGetRunResult,
    McpHeadlineMeasurement,
    McpHistoryTransferSeat,
    McpHistoryTransferSource,
    McpListDerivedRunsResult,
    McpListRunsResult,
    McpListScenariosResult,
    McpMeasurement,
    McpMessage,
    McpModel,
    McpReasoning,
    McpReplaceAgentSource,
    McpRoundObservation,
    McpRunEntry,
    McpRunMetadata,
    McpScenario,
    McpStartRunResult,
    McpToolCall,
)
from glossogen.server.mcp.oauth_provider import GlossoGenOAuthProvider
from glossogen.server.mcp.run_context import get_run_context
from glossogen.server.run_launcher import launch_simulation
from glossogen.server.runs.derived_run_references import (
    build_derived_run_references,
    timeline_parent_run_id,
)
from glossogen.server.runs.detail_reader import load_debug_logs, load_run_detail
from glossogen.server.runs.listing import list_runs_owned_by_group
from glossogen.server.runs.models import DerivedRunReference, RunDetailResponse
from glossogen.thread_export.export_agent_thread import (
    ThreadExportFormat,
    export_agent_thread_from_run_dir,
)
from glossogen.thread_export.thread_export_models import ThreadExport

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _list_runs_for_active_group(scenario_filter: str | None) -> list[RunSummary]:
    """Return summaries for every run owned by the active group on this request."""
    ctx = get_run_context()
    return await list_runs_owned_by_group(
        pool=ctx.pool,
        runs_dir=ctx.runs_dir,
        group_id=ctx.group_id,
        scenario_filter=scenario_filter,
    )


async def _find_run_by_prefix(run_id_prefix: str) -> RunSummary:
    """Find the run (within the active group) named by ``run_id_prefix``.

    A run whose run_id equals ``run_id_prefix`` is returned even when other run
    ids start with it, as a same-second sibling's dedup suffix does
    (``veyru/1776443092`` and ``veyru/1776443092_2``). Otherwise the prefix must
    match exactly one run. Raises ValueError if zero or multiple runs match.
    """
    all_runs = await _list_runs_for_active_group(scenario_filter=None)
    for run in all_runs:
        if run.run_id == run_id_prefix:
            return run
    matches = [r for r in all_runs if r.run_id.startswith(run_id_prefix)]
    if len(matches) == 0:
        raise ValueError(f"No run found matching prefix '{run_id_prefix}'")
    if len(matches) > 1:
        ids = ", ".join(r.run_id for r in matches[:5])
        if len(matches) > 5:
            ids += ", ..."
        raise ValueError(f"Ambiguous prefix '{run_id_prefix}' matches {len(matches)} runs: {ids}")
    return matches[0]


async def _load_detail(run_summary: RunSummary) -> RunDetailResponse:
    """Load full run detail from a RunSummary."""
    run_dir = Path(run_summary.run_dir)
    jsonl_path = event_log_path(run_dir=run_dir, scenario_name=run_summary.scenario_name)
    return await load_run_detail(log_path=jsonl_path, children=[])


def _run_summary_to_entry(run: RunSummary) -> McpRunEntry:
    """Convert a RunSummary to an McpRunEntry."""
    fork_source: McpForkSource | None = None
    if run.fork_source is not None:
        fork_source = McpForkSource(
            source_run_id=run.fork_source.source_run_id,
            target_message_id=run.fork_source.target_message_id,
            forked_at=run.fork_source.forked_at,
        )
    return McpRunEntry(
        run_id=run.run_id,
        scenario_name=run.scenario_name,
        status=run.status.value,
        timestamp=run.timestamp,
        total_messages=run.total_messages,
        total_cost_usd=run.total_cost_usd,
        duration_seconds=run.duration_seconds,
        provider=run.provider,
        models=run.models,
        is_forked=run.fork_source is not None,
        has_evaluation=run.has_evaluation,
        agent_models=[
            McpAgentModel(
                agent_id=a.agent_id,
                role_name=a.role_name,
                model=a.model,
                provider=a.provider,
            )
            for a in run.agent_models
        ],
        fork_source=fork_source,
        parent_run_id=timeline_parent_run_id(summary=run),
        labels=run.labels,
    )


def _replace_agent_source_of(run: RunSummary) -> McpReplaceAgentSource | None:
    """Convert a run's replace-agent provenance, or None if not a replace-agent run."""
    source = run.replace_agent_source
    if source is None:
        return None
    return McpReplaceAgentSource(
        source_run_id=source.source_run_id,
        after_round=source.after_round,
        replaced_agent_id=source.replaced_agent_id,
        replacement_model=source.replacement_model,
        replacement_provider=source.replacement_provider,
        replaced_at=source.replaced_at,
    )


def _fork_at_round_source_of(run: RunSummary) -> McpForkAtRoundSource | None:
    """Convert a run's fork-at-round provenance, or None if not a fork-at-round run."""
    source = run.fork_at_round_source
    if source is None:
        return None
    return McpForkAtRoundSource(
        source_run_id=source.source_run_id,
        after_round=source.after_round,
        rounds_after=source.rounds_after,
        forked_at=source.forked_at,
    )


def _cross_run_source_of(run: RunSummary) -> McpCrossRunReplaceAgentSource | None:
    """Convert a run's cross-run replace-agent provenance, or None if not a cross-run run."""
    source = run.cross_run_replace_agent_source
    if source is None:
        return None
    return McpCrossRunReplaceAgentSource(
        source_a_run_id=source.source_a_run_id,
        source_b_run_id=source.source_b_run_id,
        after_round=source.after_round,
        source_b_round_end=source.source_b_round_end,
        replaced_agent_id=source.replaced_agent_id,
        imported_model=source.imported_model,
        imported_provider=source.imported_provider,
        replaced_at=source.replaced_at,
    )


def _history_transfer_source_of(run: RunSummary) -> McpHistoryTransferSource | None:
    """Convert a run's history-transfer provenance, or None if no seat carries a history."""
    source = run.history_transfer_source
    if source is None:
        return None
    return McpHistoryTransferSource(
        source_run_id=source.source_run_id,
        source_round_end=source.source_round_end,
        seats=[
            McpHistoryTransferSeat(
                agent_id=seat.agent_id,
                source_agent_id=seat.source_agent_id,
                source_model=seat.source_model,
                source_provider=seat.source_provider,
            )
            for seat in source.seats
        ],
    )


def _derived_run_to_entry(reference: DerivedRunReference) -> McpDerivedRun:
    """Convert a DerivedRunReference to an McpDerivedRun."""
    return McpDerivedRun(
        run_id=reference.run_id,
        derivation_type=reference.derivation_type,
        after_round=reference.after_round,
        rounds_after=reference.rounds_after,
        replaced_agent_id=reference.replaced_agent_id,
        replacement_model=reference.replacement_model,
        replacement_provider=reference.replacement_provider,
        imported_model=reference.imported_model,
        imported_provider=reference.imported_provider,
        source_b_run_id=reference.source_b_run_id,
        source_b_round_end=reference.source_b_round_end,
        created_at=reference.created_at,
        status=reference.status.value,
        current_round=reference.current_round,
        target_round_count=reference.target_round_count,
        total_messages=reference.total_messages,
        total_cost_usd=reference.total_cost_usd,
        labels=reference.labels,
        has_evaluation=reference.has_evaluation,
        headline_measurements=[
            McpHeadlineMeasurement(
                metric_name=measurement.metric_name,
                score=measurement.score,
                score_unit=measurement.score_unit,
                summary=measurement.summary,
            )
            for measurement in reference.headline_measurements
        ],
    )


async def _load_evaluation_measurements(run_summary: RunSummary) -> list[McpMeasurement] | None:
    """Load the run's evaluation measurements, or None when its report is absent or unreadable."""
    report = (await load_export_run_record(summary=run_summary)).report
    if report is None:
        return None

    return [
        McpMeasurement(
            metric_name=m.metric_name,
            score=m.score,
            score_unit=m.score_unit,
            summary=m.summary,
            per_round=[
                McpRoundObservation(round_number=obs.round_number, value=obs.value, note=obs.note)
                for obs in m.per_round
            ],
            per_agent=[
                McpAgentObservation(agent_id=obs.agent_id, value=obs.value, note=obs.note)
                for obs in m.per_agent
            ],
        )
        for m in report.measurements
    ]


# ---------------------------------------------------------------------------
# MCP tool implementations (plain async functions, registered in mount)
# ---------------------------------------------------------------------------


_INSTRUCTIONS = """\
GlossoGen simulation platform. Browse and launch multi-agent simulations.

## Browsing runs

1. `list_scenarios` — see available scenarios, knobs files, metrics, \
and supported models.
2. `list_runs` — browse runs with optional filters (scenario, model, \
status, is_forked, labels). `labels` is AND-matched. `is_forked` means \
forked at a message only: replace-agent, fork-at-round and \
cross-run-replace-agent runs count as not forked, so `is_forked=false` \
includes them; use `parent_run_id` to tell any derived run apart. \
Paginate with offset/limit.
3. `get_run_metadata` — inspect a single run's config, agents, and \
evaluation results without loading messages. Pass a full run_id \
(e.g. `veyru/1776801080`) or a unique prefix of it.
4. `list_derived_runs` — list every run derived from a parent run \
(replace-agent, fork-at-round, cross-run-replace-agent). Each entry \
carries derivation type, round boundaries, swapped/imported models, \
labels, and headline round_success scores. Pass a full run_id or prefix.
5. `get_run` — load messages (paginated). Add flags for extra sections:
   - `with_reasoning=true` — LLM thinking/reasoning text: the run's first \
50 entries only (after the `agent_id` filter), not paginated
   - `with_tool_use=true` — tool invocations and results: the run's first \
50 entries only (after the `agent_id` filter), not paginated
   - `with_system_prompts=true` — full agent system prompts
   - `with_debug_logs=true` — backend debug log entries: the last 100 only
   - `agent_id` — filter everything to one agent
   - `channel_id` — filter messages to one channel

## Starting runs

1. `get_knobs_schema` — get the JSON Schema for a scenario's knobs \
(field names, types, enum values, descriptions) and available presets.
2. `get_knobs_preset` — load a preset file to use as a starting point.
3. `start_run` — launch a simulation with a model, provider, and knobs.

## Tips

- Run IDs accept unique prefixes (e.g. "veyru/17" instead of the full id). \
A full run id always names its own run, even when another id extends it \
(e.g. "veyru/1776443092" beside "veyru/1776443092_2").
- `get_run` truncates `reasoning` and `tool_use` to their first 50 entries \
and `debug_logs` to the last 100, without saying how many were dropped. \
Pass `agent_id` to narrow them to one agent.
- `list_runs` returns newest runs first. Each entry carries `labels` and \
`parent_run_id` (the timeline parent for derived runs, else null).
- `get_run_metadata` carries full lineage provenance: `parent_run_id` plus \
the structured `fork_source` / `replace_agent_source` / \
`fork_at_round_source` / `cross_run_replace_agent_source` (at most one set). \
`history_transfer_source` names the run a fresh run's agents took their \
histories from; such a run has no `parent_run_id`.
- `total_cost_usd` is null when a run's spend is not known (a self-hosted or \
unpriced model, or no token usage logged), and `duration_seconds` is null for \
a run that has not ended.
- `parent_run_id` reflects the run's registered timeline parent. Lineage \
grouping labels like `src=<run_id>` are separate orchestrator tags that may \
span an entire experiment family, so they can match more runs than \
`list_derived_runs` returns for the same parent.
- `get_run` messages are paginated: use `message_offset` and \
`message_limit` to page through.
- Evaluation measurements include numeric scores plus per-round and \
per-agent observations.
- Use `get_knobs_preset` to load a baseline, modify fields, then pass \
to `start_run`.
"""


async def _tool_list_scenarios() -> McpListScenariosResult:
    """List available scenarios, models, and providers."""
    scenarios: list[McpScenario] = []
    for name, scenario_cls in iter_scenario_classes():
        scenarios.append(
            McpScenario(
                name=name,
                knobs_files=scenario_cls.knobs_preset_names(),
                metrics=sorted(available_metrics(scenario_cls=scenario_cls)),
            )
        )

    models = [
        McpModel(model_prefix=prefix, provider=provider) for prefix, provider in list_models()
    ]

    return McpListScenariosResult(
        scenarios=scenarios,
        models=models,
        providers=[provider.value for provider in list_providers()],
    )


async def _tool_list_runs(
    offset: int = 0,
    limit: int = 20,
    scenario: str | None = None,
    model: str | None = None,
    is_forked: bool | None = None,
    status: str | None = None,
    labels: list[str] | None = None,
) -> McpListRunsResult:
    """List simulation runs with filtering and pagination.

    ``labels`` filters with AND semantics: a run is kept only if every
    requested label is present in its label set.
    """
    all_runs = await _list_runs_for_active_group(scenario_filter=None)

    filtered = all_runs
    if scenario is not None:
        scenario_lower = scenario.lower()
        filtered = [r for r in filtered if scenario_lower in r.scenario_name.lower()]
    if model is not None:
        model_lower = model.lower()
        filtered = [r for r in filtered if any(model_lower in m.lower() for m in r.models)]
    if is_forked is not None:
        if is_forked:
            filtered = [r for r in filtered if r.fork_source is not None]
        else:
            filtered = [r for r in filtered if r.fork_source is None]
    if status is not None:
        status_lower = status.lower()
        filtered = [r for r in filtered if r.status.value.lower() == status_lower]
    if labels is not None:
        filtered = [r for r in filtered if all(label in r.labels for label in labels)]

    total = len(filtered)
    page = filtered[offset : offset + limit]

    return McpListRunsResult(
        runs=[_run_summary_to_entry(run=r) for r in page],
        total=total,
        offset=offset,
        limit=limit,
    )


async def _tool_get_run_metadata(run_id: str) -> McpRunMetadata:
    """Get run metadata without loading full event log."""
    run = await _find_run_by_prefix(run_id_prefix=run_id)

    fork_source: McpForkSource | None = None
    if run.fork_source is not None:
        fork_source = McpForkSource(
            source_run_id=run.fork_source.source_run_id,
            target_message_id=run.fork_source.target_message_id,
            forked_at=run.fork_source.forked_at,
        )

    return McpRunMetadata(
        run_id=run.run_id,
        scenario_name=run.scenario_name,
        status=run.status.value,
        timestamp=run.timestamp,
        total_messages=run.total_messages,
        total_cost_usd=run.total_cost_usd,
        duration_seconds=run.duration_seconds,
        provider=run.provider,
        models=run.models,
        is_forked=run.fork_source is not None,
        scenario_config=run.scenario_config,
        agent_models=[
            McpAgentModel(
                agent_id=a.agent_id,
                role_name=a.role_name,
                model=a.model,
                provider=a.provider,
            )
            for a in run.agent_models
        ],
        fork_source=fork_source,
        replace_agent_source=_replace_agent_source_of(run=run),
        fork_at_round_source=_fork_at_round_source_of(run=run),
        cross_run_replace_agent_source=_cross_run_source_of(run=run),
        history_transfer_source=_history_transfer_source_of(run=run),
        parent_run_id=timeline_parent_run_id(summary=run),
        labels=run.labels,
        evaluation=await _load_evaluation_measurements(run_summary=run),
    )


async def _tool_list_derived_runs(run_id: str) -> McpListDerivedRunsResult:
    """List every run derived from a parent run, newest first."""
    parent = await _find_run_by_prefix(run_id_prefix=run_id)
    parent_scenario, parent_run_dir_name = parent.run_id.split("/", 1)

    ctx = get_run_context()
    references = await build_derived_run_references(
        pool=ctx.pool,
        runs_dir=ctx.runs_dir,
        group_id=ctx.group_id,
        parent_scenario=parent_scenario,
        parent_run_dir_name=parent_run_dir_name,
    )

    derived_runs = [_derived_run_to_entry(reference=reference) for reference in references]
    return McpListDerivedRunsResult(
        parent_run_id=parent.run_id,
        derived_runs=derived_runs,
        total=len(derived_runs),
    )


async def _tool_get_run(
    run_id: str,
    agent_id: str | None = None,
    channel_id: str | None = None,
    with_reasoning: bool = False,
    with_tool_use: bool = False,
    with_debug_logs: bool = False,
    with_system_prompts: bool = False,
    message_limit: int = 50,
    message_offset: int = 0,
) -> McpGetRunResult:
    """Get detailed run content with opt-in sections and filtering."""
    run_summary = await _find_run_by_prefix(run_id_prefix=run_id)
    detail = await _load_detail(run_summary=run_summary)

    # Filter by agent across all sections
    if agent_id is not None:
        detail = RunDetailResponse(
            run_id=detail.run_id,
            scenario_name=detail.scenario_name,
            scenario_description=detail.scenario_description,
            scenario_config=detail.scenario_config,
            timestamp=detail.timestamp,
            total_messages=detail.total_messages,
            total_cost_usd=detail.total_cost_usd,
            agent_token_usage=detail.agent_token_usage,
            duration_seconds=detail.duration_seconds,
            status=detail.status,
            channel_ids=detail.channel_ids,
            primary_channel_ids=detail.primary_channel_ids,
            provider=detail.provider,
            agent_swap_events=[s for s in detail.agent_swap_events if s.agent_id == agent_id],
            context_compaction_events=[
                c for c in detail.context_compaction_events if c.agent_id == agent_id
            ],
            agents=[a for a in detail.agents if a.agent_id == agent_id],
            messages=[m for m in detail.messages if m.sender_agent_id == agent_id],
            reasoning=[r for r in detail.reasoning if r.sender_agent_id == agent_id],
            tool_use=[t for t in detail.tool_use if t.sender_agent_id == agent_id],
            run_cycle_failures=[f for f in detail.run_cycle_failures if f.agent_id == agent_id],
            closing_exchanges=[c for c in detail.closing_exchanges if c.agent_id == agent_id],
            evaluation=detail.evaluation,
            protocol_agreement=detail.protocol_agreement,
            evaluation_in_progress=detail.evaluation_in_progress,
            has_eval_log_file=detail.has_eval_log_file,
            fork_source=detail.fork_source,
            replace_agent_source=detail.replace_agent_source,
            cross_run_replace_agent_source=detail.cross_run_replace_agent_source,
            fork_at_round_source=detail.fork_at_round_source,
            history_transfer_source=detail.history_transfer_source,
            children=detail.children,
            labels=detail.labels,
            note=detail.note,
            round_endings=detail.round_endings,
            round_results=detail.round_results,
            round_injections=[i for i in detail.round_injections if i.agent_id == agent_id],
            unrecognized_events=detail.unrecognized_events,
            scenario_extras=detail.scenario_extras,
        )

    # Filter messages by channel
    messages = detail.messages
    if channel_id is not None:
        messages = [m for m in messages if m.channel_id == channel_id]

    # Paginate messages
    total_messages = len(messages)
    page = messages[message_offset : message_offset + message_limit]

    # Build optional sections
    agents: list[McpAgent] | None = None
    if with_system_prompts:
        agents = [
            McpAgent(
                agent_id=a.agent_id,
                role_name=a.role_name,
                model=a.model,
                provider=a.provider,
                tool_names=a.tool_names,
                channel_ids=a.channel_ids,
                system_prompt=a.system_prompt,
            )
            for a in detail.agents
        ]

    reasoning: list[McpReasoning] | None = None
    if with_reasoning:
        reasoning = [
            McpReasoning(
                message_id=r.message_id,
                sender_agent_id=r.sender_agent_id,
                text=r.text,
                timestamp=r.timestamp,
                round_number=r.round_number,
            )
            for r in detail.reasoning[:50]
        ]

    tool_use: list[McpToolCall] | None = None
    if with_tool_use:
        tool_use = [
            McpToolCall(
                message_id=t.message_id,
                sender_agent_id=t.sender_agent_id,
                tool_name=t.tool_name,
                arguments=t.arguments,
                result=t.result,
                timestamp=t.timestamp,
                round_number=t.round_number,
            )
            for t in detail.tool_use[:50]
        ]

    debug_logs: list[McpDebugLog] | None = None
    if with_debug_logs:
        run_dir = Path(run_summary.run_dir)
        raw_debug_logs = await load_debug_logs(
            debug_log_path=debug_log_path(run_dir=run_dir, scenario_name=run_summary.scenario_name)
        )
        debug_logs = [
            McpDebugLog(
                timestamp=d.timestamp,
                logger_name=d.logger_name,
                level=d.level,
                message=d.message,
            )
            for d in raw_debug_logs[-100:]
        ]

    return McpGetRunResult(
        run_id=detail.run_id,
        scenario_name=detail.scenario_name,
        messages=[
            McpMessage(
                message_id=m.message_id,
                channel_id=m.channel_id,
                sender_agent_id=m.sender_agent_id,
                text=m.text,
                timestamp=m.timestamp,
                round_number=m.round_number,
                drawing=m.drawing,
            )
            for m in page
        ],
        total_messages=total_messages,
        message_offset=message_offset,
        message_limit=message_limit,
        agents=agents,
        reasoning=reasoning,
        tool_use=tool_use,
        debug_logs=debug_logs,
    )


async def _tool_get_knobs_schema(scenario_name: str) -> McpGetKnobsSchemaResult:
    """Get the knobs JSON schema and available presets for a scenario."""
    scenario_cls = get_scenario_class(name=scenario_name)
    return McpGetKnobsSchemaResult(
        scenario_name=scenario_name,
        knobs_schema=scenario_cls.knobs_json_schema(),
        knobs_files=scenario_cls.knobs_preset_names(),
    )


async def _tool_get_knobs_preset(
    scenario_name: str,
    knobs_file: str,
) -> McpGetKnobsPresetResult:
    """Load a knobs preset file."""
    scenario_cls = get_scenario_class(name=scenario_name)
    knobs = scenario_cls.load_knobs_preset(preset_name=knobs_file)
    return McpGetKnobsPresetResult(
        scenario_name=scenario_name,
        knobs_file=knobs_file,
        knobs=knobs,
    )


async def _tool_start_run(
    scenario_name: str,
    model: str,
    provider: str,
    knobs: dict[str, Any] | None = None,
) -> McpStartRunResult:
    """Validate config and launch a simulation subprocess."""
    scenario_cls = get_scenario_class(name=scenario_name)
    ctx = get_run_context()

    launch_simulation(
        scenario_name=scenario_name,
        model=model,
        provider=provider,
        scenario_cls=scenario_cls,
        knobs=knobs,
        runs_dir=ctx.runs_dir,
        group_slug=ctx.group_slug,
    )

    return McpStartRunResult(
        status="started",
        scenario_name=scenario_name,
        model=model,
        provider=provider,
    )


async def _tool_export_run_artifacts(run_id: str) -> McpExportArtifactsResult:
    """Return a download URL for exporting the run as a tar.gz bundle."""
    run_summary = await _find_run_by_prefix(run_id_prefix=run_id)
    ctx = get_run_context()
    full_run_id = run_summary.run_id
    run_dir_name = full_run_id.split("/", 1)[1]
    filename = f"{run_summary.scenario_name}_{run_dir_name}_bundle.tar.gz"
    download_url = (
        f"/api/g/{ctx.group_slug}/runs/{run_summary.scenario_name}" f"/{run_dir_name}/export/bundle"
    )
    return McpExportArtifactsResult(
        run_id=full_run_id,
        scenario_name=run_summary.scenario_name,
        download_url=download_url,
        filename=filename,
    )


def _resolve_thread_export_format(output_format: str | None) -> ThreadExportFormat | None:
    """Map the tool's ``anthropic``/``openai`` choice to the internal export format.

    ``None`` defers to the agent's own provider inside the orchestrator.
    """
    if output_format is None:
        return None
    if output_format == "anthropic":
        return "anthropic_messages"
    if output_format == "openai":
        return "openai_chat"
    raise ValueError(f"output_format must be 'anthropic' or 'openai', got {output_format!r}")


async def _tool_export_agent_thread(
    run_id: str,
    agent_id: str,
    cutoff_round: int | None = None,
    output_format: str | None = None,
    include_thinking: bool = False,
    flatten_tools: bool = False,
) -> ThreadExport:
    """Export one agent's reconstructed thread as a drop-in provider request body."""
    run_summary = await _find_run_by_prefix(run_id_prefix=run_id)
    return await export_agent_thread_from_run_dir(
        run_dir=Path(run_summary.run_dir),
        scenario_name=run_summary.scenario_name,
        agent_id=agent_id,
        cutoff_round=cutoff_round,
        output_format=_resolve_thread_export_format(output_format=output_format),
        include_thinking=include_thinking,
        flatten_tools=flatten_tools,
    )


async def _tool_export_agent_atif(
    run_id: str,
    agent_id: str,
    cutoff_round: int | None = None,
) -> AtifAgentExport:
    """Export one agent as ATIF trajectories, one per generation of its seat."""
    run_summary = await _find_run_by_prefix(run_id_prefix=run_id)
    trajectories = await build_agent_trajectories_from_run_dir(
        run_dir=Path(run_summary.run_dir),
        scenario_name=run_summary.scenario_name,
        agent_id=agent_id,
        cutoff_round=cutoff_round,
    )
    return AtifAgentExport(trajectories=trajectories)


# ---------------------------------------------------------------------------
# Tool registration table
# ---------------------------------------------------------------------------

_TOOL_DEFS: list[tuple[str, str, Any]] = [
    (
        "list_scenarios",
        "List all available simulation scenarios with their "
        "knobs files, metrics, and supported models/providers.",
        _tool_list_scenarios,
    ),
    (
        "list_runs",
        "List simulation runs with pagination and optional filtering. "
        "Returns runs sorted by timestamp (newest first). is_forked means forked "
        "at a message only: replace-agent, fork-at-round and cross-run-replace-agent "
        "runs have is_forked=false; a non-null parent_run_id marks any derived run.",
        _tool_list_runs,
    ),
    (
        "get_run_metadata",
        "Get lightweight metadata for a single run: header info, agents, "
        "configuration, and evaluation results. Does not load messages or "
        "reasoning. Accepts a full run_id or a unique prefix.",
        _tool_get_run_metadata,
    ),
    (
        "list_derived_runs",
        "List every run derived from a parent run: replace-agent, "
        "fork-at-round, and cross-run-replace-agent (with the parent as "
        "source A). Each entry carries the derivation type, round boundaries, "
        "swapped/imported models, labels, and headline round_success scores. "
        "Accepts a full run_id or a unique prefix.",
        _tool_list_derived_runs,
    ),
    (
        "get_run",
        "Get detailed run content including messages. Optionally include "
        "reasoning, tool use, debug logs, and system prompts via flags. "
        "Filter by agent_id or channel_id. Messages are paginated via "
        "message_offset/message_limit. reasoning and tool_use are not paginated: "
        "each holds only the run's first 50 entries (after the agent_id filter), and "
        "debug_logs only the last 100; nothing in the result says entries were dropped.",
        _tool_get_run,
    ),
    (
        "get_knobs_schema",
        "Get the JSON Schema for a scenario's knobs configuration. "
        "Returns field names, types, enum values with descriptions, "
        "and the list of available preset files.",
        _tool_get_knobs_schema,
    ),
    (
        "get_knobs_preset",
        "Load the contents of a knobs preset file for a scenario. "
        "Use this to get a baseline configuration, then modify "
        "individual fields before passing to start_run.",
        _tool_get_knobs_preset,
    ),
    (
        "start_run",
        "Launch a new simulation as a background process. "
        "Requires scenario_name, model, and provider. "
        "Pass knobs from a preset (via get_knobs_preset) with "
        "any modifications applied.",
        _tool_start_run,
    ),
    (
        "export_run_artifacts",
        "Get a download URL for exporting all run artifacts as a tar.gz bundle. "
        "Returns a relative URL path that can be fetched from the backend server. "
        "Accepts a full run_id or a unique prefix.",
        _tool_export_run_artifacts,
    ),
    (
        "export_agent_thread",
        "Export one agent's reconstructed conversation thread from a finished run as a "
        "drop-in provider-native API request body (Anthropic Messages or OpenAI Chat). "
        "Set cutoff_round=R to cut the history before round R (keeps rounds 1..R-1); omit "
        "for the full end-of-run thread. output_format defaults to the agent's own provider; "
        "pass 'anthropic' or 'openai' to override. The returned 'request' is ready to POST — "
        "append your own trailing user message (and max_tokens for Anthropic) and send it to "
        "the provider. Accepts a full run_id or a unique prefix.",
        _tool_export_agent_thread,
    ),
    (
        "export_agent_atif",
        "Export one agent from a run as ATIF (Agent Trajectory Interchange Format) "
        "trajectories: system prompt, scenario injections as user steps, each LLM response "
        "with its tool calls and their results, and token usage and cost. A seat swapped to "
        "another model mid-run yields one trajectory per generation. Set cutoff_round=R to "
        "keep rounds 1..R-1. Accepts a full run_id or a unique prefix.",
        _tool_export_agent_atif,
    ),
]


# ---------------------------------------------------------------------------
# Factory & mount
# ---------------------------------------------------------------------------


def _build_mcp_server(oauth_provider: GlossoGenOAuthProvider, issuer_url: str) -> MCPServer:
    """Construct the MCP server instance with OAuth authentication."""
    auth_settings = AuthSettings(
        issuer_url=AnyHttpUrl(issuer_url),
        resource_server_url=AnyHttpUrl(issuer_url),
        validate_token_resource=True,
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=["read", "write"],
            default_scopes=["read", "write"],
        ),
        revocation_options=RevocationOptions(enabled=True),
        required_scopes=["read"],
    )

    # The transport settings this server is mounted with, stated here so the
    # server and the app it produces are described in one place. They are passed
    # to `streamable_http_app`, which is where the transport is decided.
    server = MCPServer(
        "glossogen-runs-browser",
        instructions=_INSTRUCTIONS,
        auth=auth_settings,
        auth_server_provider=oauth_provider,
    )

    for tool_name, tool_desc, tool_fn in _TOOL_DEFS:
        server.tool(name=tool_name, description=tool_desc)(surface_value_errors(tool_fn=tool_fn))

    return server


def mount_mcp_browser(
    app: FastAPI,
    runs_dir: Path,
    oauth_provider: GlossoGenOAuthProvider,
    issuer_url: str,
) -> None:
    """Mount the MCP runs browser on the FastAPI app at /mcp.

    Wraps the server's Starlette sub-app with :class:`McpRunContextMiddleware`,
    which primes the per-request :class:`RunContext` (runs_dir, pool,
    group_id, group_slug) from the OAuth token before each tool runs. The
    session manager is stored so the main app lifespan can start it (sub-app
    lifespans do not run when mounted inside FastAPI).

    The path is ``/`` because this app is mounted at ``/mcp`` by the caller, and
    DNS rebinding protection is off because the host header a client sends is
    whatever the deployment is addressed by.
    """
    mcp = _build_mcp_server(oauth_provider=oauth_provider, issuer_url=issuer_url)
    starlette_app = mcp.streamable_http_app(
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
        ),
    )
    wrapped = McpRunContextMiddleware(
        app=starlette_app,
        oauth_provider=oauth_provider,
        get_pool=lambda: app.state.db_pool,
        get_runs_dir=lambda: runs_dir,
    )
    app.mount("/mcp", wrapped)
    app.state.mcp_session_manager = mcp.session_manager
    logger.info("MCP runs browser mounted at /mcp")
