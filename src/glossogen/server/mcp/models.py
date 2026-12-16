"""Pydantic response models for MCP tool outputs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from glossogen.models.canvas import CanvasDrawing


class McpScenario(BaseModel):
    """A single scenario entry for the list_scenarios response."""

    name: str
    knobs_files: list[str]
    metrics: list[str]


class McpModel(BaseModel):
    """A supported model entry."""

    model_prefix: str
    provider: str


class McpListScenariosResult(BaseModel):
    """Response for list_scenarios."""

    scenarios: list[McpScenario]
    models: list[McpModel]
    providers: list[str]


class McpAgentModel(BaseModel):
    """Per-agent model info for run summaries."""

    agent_id: str
    role_name: str
    model: str
    provider: str


class McpForkSource(BaseModel):
    """Fork provenance info."""

    source_run_id: str
    target_message_id: str
    forked_at: datetime


class McpReplaceAgentSource(BaseModel):
    """Provenance for a run created via the replace-agent flow.

    Rounds 1..``after_round`` stay complete and the replacement agent
    enters round ``after_round + 1``.
    """

    source_run_id: str
    after_round: int
    replaced_agent_id: str
    replacement_model: str
    replacement_provider: str
    replaced_at: datetime


class McpForkAtRoundSource(BaseModel):
    """Provenance for a run created via the fork-at-round flow (no agent replaced).

    Rounds 1..``after_round`` stay complete and the fork plays
    ``rounds_after`` new rounds past the boundary.
    """

    source_run_id: str
    after_round: int
    rounds_after: int
    forked_at: datetime


class McpCrossRunReplaceAgentSource(BaseModel):
    """Provenance for a run created via the cross-run replace-agent flow.

    ``source_a_run_id`` is the timeline parent; ``source_b_run_id`` is the run
    the imported agent came from.
    """

    source_a_run_id: str
    source_b_run_id: str
    after_round: int
    source_b_round_end: int
    replaced_agent_id: str
    imported_model: str
    imported_provider: str
    replaced_at: datetime


class McpHistoryTransferSeat(BaseModel):
    """One seat of a history-transfer run and the source agent whose history it carries."""

    agent_id: str
    source_agent_id: str
    source_model: str
    source_provider: str


class McpHistoryTransferSource(BaseModel):
    """Provenance for a fresh run whose agents started with histories built in another run.

    ``source_round_end`` is the last source round whose events feed the
    transferred histories. The run has no timeline parent: it does not continue
    the source's rounds.
    """

    source_run_id: str
    source_round_end: int
    seats: list[McpHistoryTransferSeat]


class McpRunEntry(BaseModel):
    """A single run entry for the list_runs response.

    ``parent_run_id`` is the timeline parent for any derived run (fork,
    replace-agent, fork-at-round, or cross-run source A), or ``None`` for a
    natively-launched run. ``is_forked`` is true only for a run forked at a
    message (``fork_source``); the other derived runs have it false.
    ``total_messages`` counts the run's ``message_sent`` events, including any a
    derived run copied from its source. ``total_cost_usd`` is None when the run's
    spend is not known, and ``duration_seconds`` is None for a run that has not ended.
    """

    run_id: str
    scenario_name: str
    status: str
    timestamp: datetime
    total_messages: int
    total_cost_usd: float | None
    duration_seconds: float | None
    provider: str
    models: list[str]
    is_forked: bool
    has_evaluation: bool
    agent_models: list[McpAgentModel]
    fork_source: McpForkSource | None
    parent_run_id: str | None
    labels: list[str]


class McpListRunsResult(BaseModel):
    """Response for list_runs."""

    runs: list[McpRunEntry]
    total: int
    offset: int
    limit: int


class McpHeadlineMeasurement(BaseModel):
    """Compact eval measurement surfaced inline on a derived run entry."""

    metric_name: str
    score: float
    score_unit: str
    summary: str


class McpDerivedRun(BaseModel):
    """One child run derived from a parent run.

    A child is any run whose timeline parent is the queried run: created via
    ``replace-agent`` (``derivation_type == "replace_agent"``),
    ``fork-at-round`` (``"fork_at_round"``), or ``cross-run-replace-agent``
    with the queried run as source A (``"cross_run_replace_agent"``).
    ``after_round`` is the fork boundary and ``rounds_after`` the number of
    new rounds the child plays past it.
    """

    run_id: str
    derivation_type: Literal["replace_agent", "fork_at_round", "cross_run_replace_agent"]
    after_round: int
    rounds_after: int
    replaced_agent_id: str | None
    replacement_model: str | None
    replacement_provider: str | None
    imported_model: str | None
    imported_provider: str | None
    source_b_run_id: str | None
    source_b_round_end: int | None
    created_at: datetime
    status: str
    current_round: int
    target_round_count: int | None
    total_messages: int
    total_cost_usd: float | None
    labels: list[str]
    has_evaluation: bool
    headline_measurements: list[McpHeadlineMeasurement]


class McpListDerivedRunsResult(BaseModel):
    """Response for list_derived_runs."""

    parent_run_id: str
    derived_runs: list[McpDerivedRun]
    total: int


class McpRoundObservation(BaseModel):
    """Per-round observation for an evaluation measurement."""

    round_number: int
    value: float
    note: str


class McpAgentObservation(BaseModel):
    """Per-agent observation for an evaluation measurement."""

    agent_id: str
    value: float
    note: str


class McpMeasurement(BaseModel):
    """A single evaluation measurement."""

    metric_name: str
    score: float
    score_unit: str
    summary: str
    per_round: list[McpRoundObservation]
    per_agent: list[McpAgentObservation]


class McpRunMetadata(BaseModel):
    """Response for get_run_metadata.

    ``parent_run_id`` is the timeline parent for any derived run, normalized
    across the fork / replace-agent / fork-at-round / cross-run (source A)
    provenance variants. The structured ``*_source`` fields carry the full
    boundary detail for whichever derivation produced this run; at most one is
    non-null. ``history_transfer_source`` is set for a run whose agents started
    with histories from another run, which leaves ``parent_run_id`` null. The
    counts have the meaning :class:`McpRunEntry` gives them.
    """

    run_id: str
    scenario_name: str
    status: str
    timestamp: datetime
    total_messages: int
    total_cost_usd: float | None
    duration_seconds: float | None
    provider: str
    models: list[str]
    is_forked: bool
    scenario_config: dict[str, Any]
    agent_models: list[McpAgentModel]
    fork_source: McpForkSource | None
    replace_agent_source: McpReplaceAgentSource | None
    fork_at_round_source: McpForkAtRoundSource | None
    cross_run_replace_agent_source: McpCrossRunReplaceAgentSource | None
    history_transfer_source: McpHistoryTransferSource | None
    parent_run_id: str | None
    labels: list[str]
    evaluation: list[McpMeasurement] | None


class McpMessage(BaseModel):
    """A channel message in the get_run response.

    ``drawing`` is set on a message sent as a canvas drawing, whose ``text`` is empty.
    """

    message_id: str
    channel_id: str
    sender_agent_id: str
    text: str
    timestamp: datetime
    round_number: int
    drawing: CanvasDrawing | None


class McpReasoning(BaseModel):
    """An LLM reasoning entry."""

    message_id: str
    sender_agent_id: str
    text: str
    timestamp: datetime
    round_number: int


class McpToolCall(BaseModel):
    """A tool invocation entry."""

    message_id: str
    sender_agent_id: str
    tool_name: str
    arguments: dict[str, Any]
    result: str | None
    timestamp: datetime
    round_number: int


class McpAgent(BaseModel):
    """Agent info with optional system prompt."""

    agent_id: str
    role_name: str
    model: str
    provider: str
    tool_names: list[str]
    channel_ids: list[str]
    system_prompt: str | None


class McpDebugLog(BaseModel):
    """A debug log entry."""

    timestamp: str
    logger_name: str
    level: str
    message: str


class McpGetRunResult(BaseModel):
    """Response for get_run.

    ``messages`` is one page of the filtered messages. The optional sections are
    ``None`` unless requested; ``reasoning`` and ``tool_use`` hold the first 50
    entries and ``debug_logs`` the last 100, with no count of those dropped.
    """

    run_id: str
    scenario_name: str
    messages: list[McpMessage]
    total_messages: int
    message_offset: int
    message_limit: int
    agents: list[McpAgent] | None
    reasoning: list[McpReasoning] | None
    tool_use: list[McpToolCall] | None
    debug_logs: list[McpDebugLog] | None


class McpGetKnobsSchemaResult(BaseModel):
    """Response for get_knobs_schema."""

    scenario_name: str
    knobs_schema: dict[str, Any]
    knobs_files: list[str]


class McpGetKnobsPresetResult(BaseModel):
    """Response for get_knobs_preset."""

    scenario_name: str
    knobs_file: str
    knobs: dict[str, Any]


class McpStartRunResult(BaseModel):
    """Response for start_run."""

    status: str
    scenario_name: str
    model: str
    provider: str


class McpExportArtifactsResult(BaseModel):
    """Response for export_run_artifacts."""

    run_id: str
    scenario_name: str
    download_url: str
    filename: str
