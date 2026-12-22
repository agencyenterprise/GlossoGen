"""Pydantic models for the platform's own simulation events, and parsers over event types.

A scenario declares its own event types through ``event_types()``
(:mod:`glossogen.scenario_contract.protocol`). A run is parsed with the platform's
events plus the events its scenario declares: :func:`parser_for` builds that
parser, and :mod:`glossogen.run_storage.event_parsing` picks the one for a run.

A logged event of a type the run's parser does not read comes back as an
:class:`UnrecognizedEvent`, which keeps the line's decoded JSON object.

``EventBase`` and ``TokenUsage`` live in :mod:`glossogen.models.event_base`.
"""

from enum import Enum, StrEnum
from typing import (
    Annotated,
    Any,
    Literal,
    Self,
    TypeAlias,
    Union,
    cast,
    get_args,
    get_origin,
)

from pydantic import Discriminator, Field, TypeAdapter, model_serializer, model_validator

from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.canvas import ToolResultImage
from glossogen.models.channel_visibility import ChannelVisibility
from glossogen.models.event_base import EventBase, TokenUsage
from glossogen.models.glossogen_build import GlossogenBuild
from glossogen.models.message import SimulationMessage
from glossogen.models.runner_prompts import RunnerPrompts
from glossogen.models.thinking_part_record import ThinkingPartRecord
from glossogen.models.tool_definition import RecordedToolDefinition, ToolCallRequest
from glossogen.models.wait_for import WaitFor


def _is_unset(value: object) -> bool:
    """Whether an optional field is left out of the JSON: an unset one was not recorded."""
    return value is None


class SimulationStarted(EventBase):
    """Emitted once when a simulation begins, recording the scenario, channels, and config.

    ``glossogen_build`` is the glossogen code that started the run. A derived run
    (a fork or an agent replacement) records the code that derived it; the rounds
    that it copied from its source were written by the build in the source's log.
    A run continued with ``--resume`` keeps the build that started it. The field
    is None in a log written before glossogen recorded it.
    """

    event_type: Literal["simulation_started"] = "simulation_started"
    run_id: str
    scenario_name: str
    scenario_description: str
    channel_ids: list[str]
    scenario_config: dict[str, Any] = {}
    provider: str
    glossogen_build: GlossogenBuild | None = None


class AgentRegistered(EventBase):
    """Emitted when an agent joins the simulation, capturing its
    role, prompt, channels, and tools.

    ``tool_names`` lists the agent's tools, and ``tool_definitions`` holds the
    schema of every tool in ``tool_names``, in the same order. ``tool_definitions``
    defaults to empty so that logs recorded before schemas were logged still parse.

    The order of ``tool_names`` depends on the glossogen version that wrote the line:

    - v0.31.19 or later: the order in which the model receives the tools.
    - v0.1.14 to v0.31.18: alphabetical order.
    - before v0.1.14: the base tools, then the tools that the agent's config
      listed. A base tool that the config also listed appears twice. From
      31 Mar 2026, the base tools came in an order that varied from one process
      to the next.

    Nothing in a line says which version wrote it.

    ``runner_prompts`` holds the scenario's replacement for the runner prompts,
    or None when the agent ran with the platform's. It is left out of the JSON
    when None.

    ``model_settings`` is what every request the agent made was sent with. A
    line logged before it existed carries only ``max_tokens``, and is read into
    ``model_settings`` with nothing else set.
    """

    event_type: Literal["agent_registered"] = "agent_registered"
    agent_id: str
    role_name: str
    system_prompt: str
    channel_ids: list[str]
    tool_names: list[str]
    model: str
    provider: str
    model_settings: AgentModelSettings
    tool_definitions: list[RecordedToolDefinition] = []
    runner_prompts: RunnerPrompts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_max_tokens(cls, data: Any) -> Any:
        """Read a line logged before ``model_settings`` from its ``max_tokens``."""
        if not isinstance(data, dict):
            return data
        raw = cast(dict[str, Any], data)
        if "model_settings" in raw:
            return raw
        legacy = dict(raw)
        settings: dict[str, Any] = {}
        if "max_tokens" in legacy:
            settings["max_tokens"] = legacy.pop("max_tokens")
        legacy["model_settings"] = settings
        return legacy


class AgentConnected(EventBase):
    """Emitted when an autonomous agent connects to the simulation runtime."""

    event_type: Literal["agent_connected"] = "agent_connected"
    agent_id: str
    role_name: str
    model: str


class MessageSent(EventBase):
    """Emitted when an agent sends a message to a channel."""

    event_type: Literal["message_sent"] = "message_sent"
    message: SimulationMessage
    token_count: int


class StopReason(StrEnum):
    """Why one LLM response block ended: more tool calls follow, or the turn is over."""

    END_TURN = "end_turn"
    TOOL_USE = "tool_use"


class LLMResponseReceived(EventBase):
    """Emitted when the LLM returns a response, including generated
    text, tool calls, stop reason, and token usage.

    ``thinking`` is the response's reasoning as one text, for display.
    ``thinking_parts`` holds the same reasoning part by part with each part's
    provider identifiers, which is what a reconstructed history sends back.
    It defaults to empty so logs recorded before parts were logged still parse.

    The four token id fields and ``token_logprobs`` are set when the run's
    ``record_token_ids`` knob is on and the agent's model is self-hosted, and are
    left out of the JSON otherwise. ``token_ids`` are the ids of the tokens that
    the model wrote, as the server returned them, and ``token_logprobs`` holds the
    log-probability that the server gave each of them, one per id. An event can
    hold ``token_ids`` without ``token_logprobs``.
    ``token_ids_index`` counts the agent's recorded responses from 0, and starts
    again at 0 when the agent's runner starts again, after a resume or a swap.
    The request's prompt is the first
    ``prompt_prefix_tokens`` ids of the agent's previous recorded prompt and
    answer, followed by ``prompt_tail_ids``; at index 0 the prefix is empty.
    ``glossogen.run_storage.recorded_token_ids`` rebuilds the full prompts.
    """

    event_type: Literal["llm_response_received"] = "llm_response_received"
    agent_id: str
    thinking: str | None = None
    thinking_parts: list[ThinkingPartRecord] = []
    text: str | None
    tool_calls: list[ToolCallRequest]
    stop_reason: StopReason
    usage: TokenUsage
    usage_checkpoint: bool = Field(default=False, exclude_if=lambda value: not value)
    """Usage recorded before a phase hold, which need not end the runner's cycle."""
    token_ids_index: int | None = Field(default=None, exclude_if=_is_unset)
    prompt_prefix_tokens: int | None = Field(default=None, exclude_if=_is_unset)
    prompt_tail_ids: list[int] | None = Field(default=None, exclude_if=_is_unset)
    token_ids: list[int] | None = Field(default=None, exclude_if=_is_unset)
    token_logprobs: list[float] | None = Field(default=None, exclude_if=_is_unset)


class ToolCallInvoked(EventBase):
    """Emitted when an agent invokes a tool, before it executes. Provides the
    authoritative timestamp for the ToolUseEntry rendered in the UI, since the
    enclosing LLMResponseReceived is only logged after the full turn completes.
    """

    event_type: Literal["tool_call_invoked"] = "tool_call_invoked"
    agent_id: str
    call_id: str
    tool_name: str
    arguments: dict[str, Any]


class ToolResultReceived(EventBase):
    """Emitted when a tool call completes and the result is returned to the agent.

    ``images`` are the images attached to the result, such as the drawings a
    ``read_channel`` result lists, in the order the agent received them.
    """

    event_type: Literal["tool_result_received"] = "tool_result_received"
    agent_id: str
    tool_name: str
    call_id: str
    arguments: dict[str, Any]
    result: str
    channel_read_counts: dict[str, int] | None = Field(default=None, exclude_if=_is_unset)
    """Read positions at delivery, including channels a scenario rendered inline."""
    images: list[ToolResultImage] = Field(
        default_factory=list[ToolResultImage], exclude_if=lambda images: not images
    )


class ContextCompacted(EventBase):
    """Emitted when the provider compacts an agent's message history into a summary.

    Emitted once per compaction, in the round where it fired (flushed when the
    model request that compacted finishes streaming, not at agent-cycle end,
    cycles span many rounds). ``summary_text`` is reconstructed from the streamed
    ``CompactionPart`` deltas; it may be empty even when a compaction fired (e.g.
    OpenAI stores an encrypted summary server-side and returns no text).
    ``part_id`` and ``provider_details`` preserve the provider payload needed to
    use this compaction as a boundary after a run is resumed. ``replayable`` is
    false for older logs whose text was recorded for display, not provider replay.
    """

    event_type: Literal["context_compacted"] = "context_compacted"
    agent_id: str
    provider_name: str
    summary_char_count: int
    summary_text: str
    part_id: str | None = None
    provider_details: dict[str, Any] | None = None
    replayable: bool = False


class RoundAdvanced(EventBase):
    """Emitted when the game clock advances to a new round in autonomous mode.

    ``trigger`` is a ``RoundEndTrigger`` value.
    """

    event_type: Literal["round_advanced"] = "round_advanced"
    trigger: str


class AgentRunCycleFailed(EventBase):
    """Emitted when agent.run() raised an exception in the runner's retry loop.

    Covers every pydantic_ai exception class (ContentFilterError, ModelHTTPError,
    UsageLimitExceeded, UnexpectedModelBehavior, etc.) and any other exception
    raised by the underlying agent.run() call. The runner retries after emission,
    so each event represents one wasted cycle, not a fatal simulation error.
    """

    event_type: Literal["agent_run_cycle_failed"] = "agent_run_cycle_failed"
    agent_id: str
    cycle: int
    error_type: str
    message: str


class DeadlockRecovery(EventBase):
    """One attempt to break a round's deadlock, shared by all agents woken."""

    event_type: Literal["deadlock_recovery"] = "deadlock_recovery"
    attempt: int
    agent_ids: list[str]


class RoundEnded(EventBase):
    """Emitted when a round's main phase ends, before any postmortem phase begins.

    Distinct from ``RoundAdvanced.trigger``, which describes
    why the most recent phase (round OR postmortem) ended immediately before
    the clock advances to the next round.
    """

    event_type: Literal["round_ended"] = "round_ended"
    trigger: str
    """A ``RoundEndTrigger`` value, or the scenario's own early round-end trigger."""


class RoundResultRecorded(EventBase):
    """Structured per-round result emitted by the scenario.

    Emitted by the game clock immediately after ``on_round_ended`` runs,
    one event per result returned by
    :meth:`SimulationScenario.judge_round_result`. Single-team
    scenarios emit one event per round with ``team_id=None``;
    multi-team scenarios emit one event per team with ``team_id`` set.
    Scenarios that do not override the hook emit nothing.
    """

    event_type: Literal["round_result_recorded"] = "round_result_recorded"
    round_number: int
    success: bool
    team_id: str | None
    reason: str


class InjectionDelivered(EventBase):
    """Emitted when a scenario injection is delivered to an agent."""

    event_type: Literal["injection_delivered"] = "injection_delivered"
    agent_id: str
    text: str


class RunStatus(str, Enum):
    """Status of a simulation run."""

    SCENARIO_COMPLETE = "scenario_complete"
    IN_PROGRESS = "in_progress"
    STARTING = "starting"
    ERROR = "error"
    KILLED = "killed"


class WorldEventDelivered(EventBase):
    """Emitted when a world simulation pushes a notification to an agent."""

    event_type: Literal["world_event_delivered"] = "world_event_delivered"
    agent_id: str
    text: str


class PostmortemStarted(EventBase):
    """Emitted when the game clock enters a postmortem discussion phase after a round."""

    event_type: Literal["postmortem_started"] = "postmortem_started"


class PostmortemEnded(EventBase):
    """Emitted when a round's postmortem discussion phase ends.

    The postmortem-phase counterpart of :class:`RoundEnded`. ``trigger`` records
    why the postmortem terminated (``all_agents_idle`` or ``postmortem_timeout``).
    Emitted for every postmortem phase, including the final round's, which is not
    followed by a ``RoundAdvanced`` and would otherwise have no event capturing why
    it ended.
    """

    event_type: Literal["postmortem_ended"] = "postmortem_ended"
    trigger: str
    """A ``RoundEndTrigger`` value."""


class ChannelHistoryCleared(EventBase):
    """Emitted when a channel's message history is wiped mid-run."""

    event_type: Literal["channel_history_cleared"] = "channel_history_cleared"
    channel_id: str
    reason: str


class ChannelMembershipChanged(EventBase):
    """Emitted when a channel's member agent list is reassigned mid-run."""

    event_type: Literal["channel_membership_changed"] = "channel_membership_changed"
    channel_id: str
    member_agent_ids: list[str]
    reason: str


class ChannelCreated(EventBase):
    """Emitted when a channel is created during the run, such as a direct channel.

    A direct channel is created the first time an agent addresses a set of
    teammates no existing channel has as its exact membership.
    """

    event_type: Literal["channel_created"] = "channel_created"
    channel_id: str
    name: str
    member_agent_ids: list[str]


class ClosingPromptAnswered(EventBase):
    """Emitted when an agent answers the closing prompt its runner prompts carry.

    The runner sends ``prompt`` once the run has completed, after the agent's last
    turn, in the agent's own conversation and with no tool call allowed.
    ``answer`` is the text it replied with and ``usage`` that exchange's tokens.
    No ``LLMResponseReceived`` carries the exchange, so history replay and the run
    exports leave it out; the run page and the MCP run browser show it. Its cost
    is included in ``SimulationEnded.total_cost_usd``.
    """

    event_type: Literal["closing_prompt_answered"] = "closing_prompt_answered"
    agent_id: str
    model: str
    prompt: str
    answer: str
    usage: TokenUsage


class ClosingPromptFailed(EventBase):
    """Emitted when an agent was sent its closing prompt and no answer came back.

    ``error_type`` and ``message`` describe the last attempt's error. An exchange
    that ran past ``CLOSING_PROMPT_TIMEOUT_SECONDS`` is a ``TimeoutError``, and one
    cut short by the run's shutdown deadline a ``CancelledError``; both carry an
    empty message. ``usage`` is the tokens spent on the attempts, which
    ``SimulationEnded.total_cost_usd`` includes.
    """

    event_type: Literal["closing_prompt_failed"] = "closing_prompt_failed"
    agent_id: str
    model: str
    prompt: str
    error_type: str
    message: str
    usage: TokenUsage


class SimulationEnded(EventBase):
    """Emitted when the simulation finishes, with termination reason, message count, and cost.

    ``total_cost_usd`` is the run's spend up to this event, across every process
    that wrote the log. A derived run's leaves out the source it was cloned from.
    """

    event_type: Literal["simulation_ended"] = "simulation_ended"
    reason: RunStatus
    total_messages: int
    total_cost_usd: float


class AgentSwappedMidRun(EventBase):
    """Emitted when the in-run scheduler swaps one agent for a fresh instance.

    Captures the swap-time round, the agent_id whose seat changed, the
    new model/provider, and the per-channel history visibility config
    used when reconstructing the new agent's pydantic-ai history. Used
    by resume-aware metrics to compute per-swap performance windows
    (replaces ``replace_manifest.json`` for in-run swaps).

    ``system_prompt`` is the base prompt the swapped-in agent was seeded with:
    the swap's own when it set one, otherwise the seat's registered prompt. It
    defaults to ``None`` so that logs recorded before it was logged still parse.

    ``model_settings`` is what the swapped-in agent was sent, or ``None`` for a
    swap logged before it was recorded.
    """

    event_type: Literal["agent_swapped_mid_run"] = "agent_swapped_mid_run"
    agent_id: str
    new_model: str
    new_provider: str
    channel_visibility: dict[str, ChannelVisibility]
    system_prompt: str | None = None
    model_settings: AgentModelSettings | None = None


class PostmortemDisabledMidRun(EventBase):
    """Emitted when the in-run scheduler disables postmortem at a round boundary.

    The world's ``disable_postmortem_globally()`` flag is flipped at
    this point; subsequent postmortem injections and phase entries are
    skipped for the rest of the run.
    """

    event_type: Literal["postmortem_disabled_mid_run"] = "postmortem_disabled_mid_run"


class CaseInjectedMidRun(EventBase):
    """Emitted when the in-run scheduler fires an ``InjectCase`` event.

    The scenario decodes ``scenario_payload`` into its own case-data shape
    and arranges for the round-``round_number`` injection to render that
    case instead of the natural-cycle pick. Mirrors ``AgentSwappedMidRun``
    and ``PostmortemDisabledMidRun`` so the resume-anchored metrics +
    ``RewindState.completed_scheduler_event_count_by_round`` tracker treats this
    boundary the same way (skip re-firing on resume past it).
    """

    event_type: Literal["case_injected_mid_run"] = "case_injected_mid_run"
    scenario_payload: dict[str, Any]


class WaitRegistered(EventBase):
    """Emitted when an agent's ``read_notifications`` call parks it.

    ``deadline_s`` is the timeout in seconds, or None for a wait with none.
    ``reasoning`` is the sentence the agent gave with the call under the run's
    ``wait_reasoning`` knob; None when the knob is off, and in runs recorded
    before it existed.
    """

    event_type: Literal["wait_registered"] = "wait_registered"
    agent_id: str
    wait_id: str
    wait_for: WaitFor
    deadline_s: float | None
    virtual_deadline_s: float | None = Field(default=None, exclude_if=_is_unset)
    """Absolute simulation time, so a resumed timer only waits its remaining duration."""
    reasoning: str | None = None


class AgentResumed(EventBase):
    """Emitted when a parked agent resumes, with why and how long it waited."""

    event_type: Literal["agent_resumed"] = "agent_resumed"
    agent_id: str
    wait_id: str
    wake_reasons: list[str]
    waited_seconds: float
    terminated: bool


class UnrecognizedEvent(EventBase):
    """A logged event of a type that neither the platform nor the run's loaded scenario declares.

    A reader builds one for such a line instead of dropping it: the run's scenario
    may not be loaded in this process, or may no longer declare the type.
    ``payload`` is the whole line as it was logged, and serializing the event
    gives back an equal JSON object, keys in the same order. A line the event
    logger wrote comes back byte for byte; one spelled otherwise (other
    whitespace, escaped characters, ``1e0``) comes back in orjson's spelling.
    ``event_id`` and ``timestamp`` are read from the line; ``round_number`` is
    the line's own, or the round a reader backfilled for a legacy line that lacks
    it, which ``payload`` does not gain.

    No parser dispatches to it and the event logger refuses it, so it is never
    emitted live.
    """

    event_type: str
    payload: dict[str, Any]

    @classmethod
    def from_record(cls, record: dict[str, Any], round_number: int) -> Self:
        """Wrap one logged line whose ``event_type`` this process does not read.

        Raises ``ValidationError`` when the line has no ``event_id`` or
        ``timestamp``, which every logged event carries.
        """
        return cls.model_validate(
            {
                "event_id": record.get("event_id"),
                "timestamp": record.get("timestamp"),
                "round_number": round_number,
                "event_type": record.get("event_type"),
                "payload": record,
            }
        )

    @model_serializer(mode="plain")
    def _serialize_as_logged(self) -> dict[str, Any]:
        """Serialize to the line as it was logged."""
        return self.payload


_CORE_EVENT_TYPES: tuple[type[EventBase], ...] = (
    SimulationStarted,
    AgentRegistered,
    AgentConnected,
    MessageSent,
    LLMResponseReceived,
    ToolCallInvoked,
    ToolResultReceived,
    ContextCompacted,
    RoundAdvanced,
    AgentRunCycleFailed,
    DeadlockRecovery,
    RoundEnded,
    RoundResultRecorded,
    InjectionDelivered,
    PostmortemStarted,
    PostmortemEnded,
    ChannelHistoryCleared,
    ChannelMembershipChanged,
    ChannelCreated,
    WorldEventDelivered,
    ClosingPromptAnswered,
    ClosingPromptFailed,
    SimulationEnded,
    AgentSwappedMidRun,
    PostmortemDisabledMidRun,
    CaseInjectedMidRun,
    WaitRegistered,
    AgentResumed,
)


# Statically-typed alias used by consumers. ``EventBase`` declares the
# ``event_type`` discriminator, so type-checked code can read it on a generic
# event without narrowing to a concrete subclass via ``isinstance`` first.
# Concrete-subclass-specific fields still require ``isinstance`` narrowing.
SimulationEvent: TypeAlias = EventBase


def fixed_event_type(event_cls: type[EventBase]) -> str | None:
    """Return the ``event_type`` an event class always logs, or None when it has none.

    A class that a parser can dispatch to declares ``event_type`` as a
    ``Literal`` of one string, with that string as its default.
    """
    field = event_cls.model_fields.get("event_type")
    if field is None or not isinstance(field.default, str):
        return None
    if get_origin(field.annotation) is not Literal or get_args(field.annotation) != (
        field.default,
    ):
        return None
    return field.default


def core_event_types() -> tuple[type[EventBase], ...]:
    """Return the event types the platform itself declares.

    Every run's parser includes these. A scenario's own types are checked against
    them: a discriminator that repeats one of them cannot share a parser with it.
    """
    return _CORE_EVENT_TYPES


def parser_for(event_types: tuple[type[EventBase], ...]) -> TypeAdapter[EventBase]:
    """Build a parser over exactly these event types.

    Constructing one is itself a check: pydantic refuses a discriminated union whose
    members repeat a discriminator or whose ``event_type`` is not a literal.
    """
    union: Any = Union[event_types]
    form: Any = Annotated[union, Discriminator("event_type")]
    return TypeAdapter[EventBase](form)
