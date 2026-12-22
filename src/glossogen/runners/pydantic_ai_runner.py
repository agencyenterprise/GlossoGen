"""Pydantic AI agent runner using the pydantic-ai framework.

Launches a Pydantic AI agent whose tools run against the simulation runtime
in this process, and which participates autonomously in the scenario. Drives
``agent.iter`` with an ``event_stream_handler`` that accumulates
reasoning text and tool calls for the event log.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterable, Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
from typing import Any, NamedTuple, cast

from langfuse import propagate_attributes
from pydantic_ai import Agent, _agent_graph
from pydantic_ai.agent import AgentRunResult as PydanticAIAgentRunResult
from pydantic_ai.agent.abstract import EventStreamHandler
from pydantic_ai.capabilities import AgentCapability, ProcessHistory
from pydantic_ai.messages import (
    AgentStreamEvent,
    CompactionPart,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.anthropic import AnthropicCompaction
from pydantic_ai.models.openai import OpenAICompaction
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RunUsage, UsageLimits
from pydantic_graph import End

from glossogen.llm.pydantic_ai_model_factory import (
    agent_model_settings,
    build_pydantic_ai_model,
)
from glossogen.llm.run_usage_projection import simulation_token_usage
from glossogen.llm.self_hosted_chat_model import (
    PROMPT_TOKEN_IDS_DETAIL,
    TOKEN_IDS_DETAIL,
    TOKEN_LOGPROBS_DETAIL,
)
from glossogen.model_catalog.token_pricing import compute_token_cost_usd, find_pricing
from glossogen.models.agent_config import AgentConfig
from glossogen.models.communication_tool_names import READ_CHANNEL_TOOL_NAME
from glossogen.models.event import (
    AgentRunCycleFailed,
    ClosingPromptAnswered,
    ClosingPromptFailed,
    ContextCompacted,
    LLMResponseReceived,
    StopReason,
    ToolCallInvoked,
    ToolResultReceived,
)
from glossogen.models.event_base import TokenUsage
from glossogen.models.thinking_part_record import ThinkingPartRecord
from glossogen.models.tool_definition import ToolCallRequest
from glossogen.run_replay.tool_return_images import SplitToolReturn, split_tool_return
from glossogen.runners.agent_run_retry import agent_run_retry
from glossogen.runners.agent_tools import build_agent_tools
from glossogen.runners.closing_prompt import answer_closing_prompt
from glossogen.runners.history_cleanup_processor import clean_history
from glossogen.runners.open_model_anti_corruption_layer import open_model_capabilities
from glossogen.runners.read_notifications_tool import RunTermination, resume_timer
from glossogen.runners.token_id_log import TokenIdLog
from glossogen.runtime.agent_run_result import AgentRunResult
from glossogen.runtime.agent_runner import AgentRunner
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.event_bus import EventBus
from glossogen.runtime.event_logger import EventLogger
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.runtime.streaming_event import AgentCostUpdated
from glossogen.scenario_contract.platform_runner_prompts import (
    COMPACTION_INSTRUCTIONS,
    live_prompts,
)
from glossogen.telemetry.telemetry_round_processor import current_round_source

logger = logging.getLogger(__name__)


def _log_task_exception(task: asyncio.Task[None]) -> None:
    """Log exceptions from fire-and-forget event logging tasks."""
    if not task.cancelled() and task.exception() is not None:
        logger.error("Background log task failed", exc_info=task.exception())


def _serialize_tool_result(content: object) -> str:
    """Serialize a tool result to a string, using JSON for dicts and lists."""
    if isinstance(content, (dict, list)):
        try:
            return json.dumps(content)  # pyright: ignore[reportUnknownArgumentType]
        except TypeError, ValueError:
            logger.exception("Failed to JSON-serialize tool result, falling back to str()")
    return str(content)  # pyright: ignore[reportUnknownArgumentType]


def _recorded_tool_result(content: object) -> SplitToolReturn:
    """A tool result's text and attached images, as the event log records them."""
    split = split_tool_return(content=content)
    if split is not None:
        return split
    return SplitToolReturn(text=_serialize_tool_result(content=content), images=[])


def tool_call_arguments(
    agent_id: str, tool_name: str, raw_args: str | dict[str, Any] | None
) -> dict[str, Any]:
    """The arguments of a streamed tool call as a dict.

    A provider streams a call to a tool that takes no arguments with an empty
    string, which means no arguments. A non-empty string is parsed as JSON; one
    that is not a JSON object is logged and treated as no arguments.
    """
    if isinstance(raw_args, dict):
        return raw_args
    if raw_args is None or raw_args.strip() == "":
        return {}
    try:
        parsed = json.loads(raw_args)
    except json.JSONDecodeError:
        logger.exception(
            "Agent %s tool call %s arguments are not JSON; logging them empty",
            agent_id,
            tool_name,
        )
        return {}
    if isinstance(parsed, dict):
        return cast(dict[str, Any], parsed)
    logger.error(
        "Agent %s tool call %s arguments are JSON but not an object; logging them empty",
        agent_id,
        tool_name,
    )
    return {}


def tool_call_request(agent_id: str, part: ToolCallPart) -> ToolCallRequest:
    """A tool call of a model response as the platform's ``ToolCallRequest``."""
    return ToolCallRequest(
        call_id=part.tool_call_id,
        tool_name=part.tool_name,
        arguments=tool_call_arguments(
            agent_id=agent_id, tool_name=part.tool_name, raw_args=part.args
        ),
    )


class _AttemptMark(NamedTuple):
    """How much of each accumulator was already present when an attempt began."""

    thinking: int
    text: int
    tool_calls: int


class _ThinkingAccumulator:
    """A thinking part assembled from its stream events.

    ``part_index`` is the part's index within its model response, which is how
    a delta names the part it extends. The content and the provider's
    identifiers arrive in separate events: OpenAI sends the reasoning item's
    encrypted content when the item is done, Anthropic streams the block's
    signature as its last delta.
    """

    def __init__(self, part_index: int, part: ThinkingPart) -> None:
        self.part_index = part_index
        self.content = part.content
        self.id = part.id
        self.signature = part.signature
        self.provider_name = part.provider_name
        self.provider_details = part.provider_details

    def apply(self, delta: ThinkingPartDelta) -> None:
        """Extend the content and take over any identifier the delta carries."""
        if delta.content_delta:
            self.content += delta.content_delta
        if delta.signature_delta is not None:
            self.signature = delta.signature_delta
        if delta.provider_name is not None:
            self.provider_name = delta.provider_name
        if delta.provider_details is not None:
            if callable(delta.provider_details):
                details = delta.provider_details(self.provider_details)
            else:
                details = delta.provider_details
            prior_details: dict[str, Any] = {}
            if self.provider_details is not None:
                prior_details = self.provider_details
            merged_details = {**prior_details, **details}
            self.provider_details = merged_details
            if not merged_details:
                self.provider_details = None

    def to_record(self) -> ThinkingPartRecord:
        """The part as the event log stores it."""
        return ThinkingPartRecord(
            content=self.content,
            id=self.id,
            signature=self.signature,
            provider_name=self.provider_name,
            provider_details=self.provider_details,
        )


class _ResponseTokenIds(NamedTuple):
    """The token ids of one response's prompt and answer, and the logprob of each answer token,
    as the server returned them."""

    prompt_ids: list[int]
    token_ids: list[int]
    token_logprobs: list[float]


class _StreamingState:
    """Mutable state shared between the event handler and the outer run loop.

    Tracks accumulated reasoning parts and pending tool calls. Whether the
    agent should stop is ``RunTermination``'s, set by ``read_notifications``.
    ``token_id_log`` lives as long as the agent's runner, across cycles, and
    ``response_token_ids`` holds the token ids and logprobs of the response not logged yet.
    """

    def __init__(self, token_id_log: TokenIdLog) -> None:
        self.token_id_log = token_id_log
        self.response_token_ids: _ResponseTokenIds | None = None
        self.pending_tool_calls: dict[str, ToolCallRequest] = {}
        self.accumulated_thinking: list[_ThinkingAccumulator] = []
        self.accumulated_text = ""
        self.accumulated_tool_calls: list[ToolCallRequest] = []
        self.accumulated_compaction = ""
        self.compaction_occurred = False
        self.compaction_has_details = False
        self.compaction_provider_name = "unknown"
        self.compaction_id: str | None = None
        self.compaction_provider_details: dict[str, Any] | None = None
        self.compaction_round = 0
        self.background_tasks: list[asyncio.Task[None]] = []
        self._attempt_mark = _AttemptMark(thinking=0, text=0, tool_calls=0)
        # The round and time the response being accumulated began in. It is
        # logged later, once the next response starts or the cycle ends, and by
        # then its tool calls may have waited into a later round.
        self.response_round: int | None = None
        self.response_started_at: datetime | None = None

    def note_response_start(self, round_number: int) -> None:
        """Remember when the response being accumulated began, the first time it is called."""
        if self.response_round is not None:
            return
        self.response_round = round_number
        self.response_started_at = datetime.now(tz=UTC)

    def forget_response_start(self) -> None:
        """Clear the recorded start once the response is logged or discarded."""
        self.response_round = None
        self.response_started_at = None

    def mark_attempt_start(self) -> None:
        """Remember how much is accumulated, so a failed attempt's share can be dropped."""
        self._attempt_mark = _AttemptMark(
            thinking=len(self.accumulated_thinking),
            text=len(self.accumulated_text),
            tool_calls=len(self.accumulated_tool_calls),
        )

    def note_token_ids(self, details: dict[str, Any] | None) -> None:
        """Keep the token ids and logprobs that a self-hosted model's response carries, if it
        carries token ids. ``SelfHostedChatModel`` sets the logprobs whenever it sets the ids."""
        if details is None:
            return
        prompt_ids = details.get(PROMPT_TOKEN_IDS_DETAIL)
        token_ids = details.get(TOKEN_IDS_DETAIL)
        if prompt_ids is None or token_ids is None:
            return
        self.response_token_ids = _ResponseTokenIds(
            prompt_ids=prompt_ids,
            token_ids=token_ids,
            token_logprobs=details[TOKEN_LOGPROBS_DETAIL],
        )

    def discard_failed_attempt(self) -> None:
        """Drop what a failed or cancelled attempt accumulated and has not logged.

        A response holding tool calls is kept whole: a tool call is accumulated
        as it starts to run, so the response has acted on the world and is
        logged even though its attempt did not complete.
        """
        if self.accumulated_tool_calls:
            return
        self.response_token_ids = None
        mark = self._attempt_mark
        del self.accumulated_thinking[mark.thinking :]
        self.accumulated_text = self.accumulated_text[: mark.text]
        del self.accumulated_tool_calls[mark.tool_calls :]
        if (
            not self.accumulated_thinking
            and not self.accumulated_text
            and not (self.accumulated_tool_calls)
        ):
            self.forget_response_start()

    def start_thinking_part(self, part_index: int, part: ThinkingPart) -> None:
        """Begin accumulating a thinking part the stream just opened."""
        self.accumulated_thinking.append(_ThinkingAccumulator(part_index=part_index, part=part))

    def apply_thinking_delta(self, part_index: int, delta: ThinkingPartDelta) -> None:
        """Extend the open thinking part at ``part_index`` with a delta.

        The newest accumulator with that index is the open one: an earlier
        response's parts were flushed or, on a retried attempt, discarded
        before the stream reused the index.
        """
        for accumulator in reversed(self.accumulated_thinking):
            if accumulator.part_index == part_index:
                accumulator.apply(delta=delta)
                return
        logger.warning(
            "Thinking delta for part %d arrived before its part start; keeping its content",
            part_index,
        )
        opened = _ThinkingAccumulator(part_index=part_index, part=ThinkingPart(content=""))
        opened.apply(delta=delta)
        self.accumulated_thinking.append(opened)

    def thinking_text(self) -> str:
        """The accumulated reasoning as one text, for display."""
        return "".join(accumulator.content for accumulator in self.accumulated_thinking).strip()

    def thinking_records(self) -> list[ThinkingPartRecord]:
        """The accumulated reasoning part by part, skipping parts with nothing in them."""
        return [
            accumulator.to_record()
            for accumulator in self.accumulated_thinking
            if accumulator.content or accumulator.signature
        ]

    def spawn_log_task(self, coro: object) -> None:
        """Create a fire-and-forget logging task and track it for later cleanup."""
        task: asyncio.Task[None] = asyncio.get_running_loop().create_task(coro)  # type: ignore[arg-type]
        task.add_done_callback(_log_task_exception)
        self.background_tasks.append(task)


class _RunCheckpoint:
    """The latest point an agent run can resume from after a failed model request.

    A cycle can span a whole round of tool calls, so a retry that restarted from
    the cycle's input would execute every tool call made since a second time.
    Before each model request the runner records the history ending in that
    pending request, with no prompt. pydantic-ai re-sends a trailing
    ``ModelRequest`` when it is given no user prompt, so a retry resumes at the
    request that failed.
    """

    def __init__(self, messages: list[ModelMessage] | None, prompt: str | None) -> None:
        self.messages = messages
        self.prompt = prompt

    def save_pending_request(self, history: list[ModelMessage], request: ModelRequest) -> None:
        """Record ``history`` plus the request about to be sent as the resume point."""
        self.messages = [*history, request]
        self.prompt = None


def _cycle_start_checkpoint(
    history: list[ModelMessage] | None, initial: str, continuation: str
) -> _RunCheckpoint:
    """Where a cycle starts from a completed history.

    No history starts on the initial prompt. A history ending in a request that
    already holds a user prompt, such as a transferred history's opening message,
    starts by sending that request with no further prompt. Any other history,
    including one ending in tool results, starts on the continuation prompt.
    """
    if history is None:
        return _RunCheckpoint(messages=None, prompt=initial)
    if _ends_in_user_prompt(history=history):
        return _RunCheckpoint(messages=history, prompt=None)
    return _RunCheckpoint(messages=history, prompt=continuation)


def _ends_in_user_prompt(history: list[ModelMessage]) -> bool:
    """Whether ``history``'s last message is a request carrying a user prompt."""
    if not history:
        return False
    last = history[-1]
    if not isinstance(last, ModelRequest):
        return False
    return any(isinstance(part, UserPromptPart) for part in last.parts)


@agent_run_retry
async def _run_agent_call(
    *,
    agent: Agent[None, str],
    checkpoint: _RunCheckpoint,
    event_stream_handler: EventStreamHandler[None],
    record_usage: Callable[[RunUsage], None],
    non_streaming_model_requests: bool,
    state: _StreamingState,
    before_model_request: Callable[[RunUsage], Awaitable[bool]],
    gate_model_response: Callable[[ModelResponse], Awaitable[None]],
) -> PydanticAIAgentRunResult[str] | None:
    """Drive ``agent.iter`` so cumulative usage is captured even on cancellation.

    ``record_usage`` is invoked once per attempt, from a ``finally`` block, with
    that attempt's cumulative ``RunUsage``, so the caller sees the usage of a
    cycle that never reaches a clean completion (the supervisor cancelling the
    agent task at scenario end, or an attempt that raised).

    When ``non_streaming_model_requests`` is true, model-request nodes bypass
    pydantic-ai's streaming path and use the non-streaming ``model.request()``.
    This works around https://github.com/vllm-project/vllm/issues/31871, where
    vLLM's hermes tool parser leaks raw ``<tool_call>`` XML into the content
    field instead of populating ``tool_calls`` whenever ``stream=True``.
    Tool-execution nodes still stream so ``FunctionToolCallEvent`` /
    ``FunctionToolResultEvent`` continue to drive logging; text and thinking
    parts are accumulated directly from ``model_response.parts``.

    Each attempt starts from ``checkpoint`` and advances it before every model
    request, so a tenacity retry resumes at the failed request instead of
    replaying the cycle from its first prompt. A failure after a response
    arrived, in ``gate_model_response``, in the event handler or in a tool,
    resumes at the request that produced that response, which is sent again.
    A response whose tool calls started to run stays in ``state`` and is logged
    before the next request, or when the cycle ends. Anything else the failed
    or cancelled attempt accumulated and had not logged is discarded, so a
    response that is asked for again is logged once.

    ``before_model_request`` runs as each model request is issued, and
    ``gate_model_response`` is awaited once per response before anything the
    response asked for runs. A response whose tool calls are still accumulated
    in ``state`` is logged by ``before_model_request`` before the next
    request, so each model response is one ``LLMResponseReceived``, including
    consecutive responses that hold only tool calls.
    """
    state.mark_attempt_start()
    async with agent.iter(
        user_prompt=checkpoint.prompt,
        message_history=checkpoint.messages,
        usage_limits=UsageLimits(request_limit=None),
    ) as agent_run:
        try:
            node = agent_run.next_node
            last_gated_response: ModelResponse | None = None
            while not isinstance(node, End):
                if (
                    Agent.is_call_tools_node(node)
                    and node.model_response is not last_gated_response
                ):
                    last_gated_response = node.model_response
                    await gate_model_response(node.model_response)
                if Agent.is_model_request_node(node):
                    if not await before_model_request(agent_run.usage):
                        return None
                    checkpoint.save_pending_request(
                        history=agent_run.all_messages(),
                        request=node.request,
                    )
                if Agent.is_model_request_node(node) and non_streaming_model_requests:
                    next_node = await agent_run.next(node)
                    if Agent.is_call_tools_node(next_node):
                        for part_index, part in enumerate(next_node.model_response.parts):
                            if isinstance(part, TextPart):
                                state.accumulated_text += part.content
                            elif isinstance(part, ThinkingPart):
                                state.start_thinking_part(part_index=part_index, part=part)
                        state.note_token_ids(details=next_node.model_response.provider_details)
                    node = next_node
                    continue
                if Agent.is_model_request_node(node) or Agent.is_call_tools_node(node):
                    run_ctx = _agent_graph.build_run_context(agent_run.ctx)
                    async with node.stream(agent_run.ctx) as stream:
                        await event_stream_handler(run_ctx, stream)
                node = await agent_run.next(node)
            assert agent_run.result is not None
            return agent_run.result
        except BaseException:
            state.discard_failed_attempt()
            raise
        finally:
            record_usage(agent_run.usage)


class PydanticAIRunner(AgentRunner):
    """Runs a single Pydantic AI agent as an autonomous participant.

    Drives ``agent.iter`` with an ``event_stream_handler``, so the agent
    executes all tool calls to completion while reasoning text and tool
    results are accumulated for JSONL logging.
    """

    def __init__(
        self,
        max_turns: int,
        event_bus: EventBus,
        run_id: str,
        scenario_name: str,
        telemetry_enabled: bool,
    ) -> None:
        self._max_turns = max_turns
        self._event_bus = event_bus
        self._run_id = run_id
        self._scenario_name = scenario_name
        self._telemetry_enabled = telemetry_enabled

    def _agent_trace_context(self, agent_config: AgentConfig) -> AbstractContextManager[Any]:
        """Return a Langfuse attribute-propagation context for this agent's spans.

        Groups every agent in the simulation under one Langfuse session
        (``session_id`` = run id) and tags each span with the agent's identity.
        Returns a no-op context when telemetry is disabled so the run path adds
        no overhead.
        """
        if not self._telemetry_enabled:
            return nullcontext()
        return propagate_attributes(
            session_id=self._run_id,
            metadata={
                "agent_id": agent_config.agent_id,
                "role_name": agent_config.role_name,
                "model": agent_config.model,
                "provider": agent_config.provider,
                "scenario": self._scenario_name,
            },
            tags=[self._scenario_name, agent_config.provider, agent_config.model, "glossogen"],
        )

    async def start(
        self,
        agent_config: AgentConfig,
        runtime: SimulationRuntime,
        cost_tracker: dict[str, float],
    ) -> AgentRunResult:
        """Launch a Pydantic AI agent that loops until it receives a done notification.

        When the run completed and the agent's runner prompts carry a closing
        prompt, the agent is sent it before the runner returns.
        """
        event_logger = runtime.event_logger
        agent_id = agent_config.agent_id
        provider = agent_config.provider
        if self._telemetry_enabled:
            # Round is global across agents; every runner points the telemetry
            # round source at the same live runtime value. The span processor
            # reads it when each generation span opens.
            current_round_source.set_provider(provider=lambda: runtime.current_round)
        logger.info(
            "Starting Pydantic AI agent %s (%s) max_turns=%d provider=%s model=%s",
            agent_id,
            agent_config.role_name,
            self._max_turns,
            provider,
            agent_config.model,
        )
        all_background_tasks: list[asyncio.Task[None]] = []
        try:
            prompts = live_prompts(scenario=runtime.scenario, agent_config=agent_config)
            runner_prompts = prompts.runner_prompts

            termination = RunTermination()
            capabilities: list[AgentCapability[None]] = [ProcessHistory(clean_history)]
            capabilities.extend(open_model_capabilities(provider=provider, agent_id=agent_id))
            if agent_config.compaction.enabled:
                if provider == "anthropic":
                    capabilities.append(
                        AnthropicCompaction(
                            token_threshold=agent_config.compaction.token_threshold,
                            instructions=COMPACTION_INSTRUCTIONS,
                        )
                    )
                elif provider == "openai":
                    capabilities.append(
                        OpenAICompaction(
                            token_threshold=agent_config.compaction.token_threshold,
                        )
                    )

            model_settings = agent_model_settings(
                provider=provider,
                model=agent_config.model,
                settings=agent_config.model_settings,
                run_id=self._run_id,
                agent_id=agent_id,
                record_token_ids=agent_config.record_token_ids,
            )
            agent: Agent[None, str] = Agent(
                model=build_pydantic_ai_model(
                    model=agent_config.model,
                    provider=provider,
                    self_hosted_strict_tools=agent_config.self_hosted_strict_tools,
                ),
                deps_type=type(None),
                system_prompt=prompts.full_system_prompt,
                tools=build_agent_tools(
                    runtime=runtime, agent_id=agent_id, termination=termination
                ),
                model_settings=model_settings,
                capabilities=capabilities,
            )

            # vLLM's hermes tool parser drops <tool_call> XML on the floor when
            # streaming (https://github.com/vllm-project/vllm/issues/31871), so the
            # self-hosted path runs model requests in non-streaming mode.
            non_streaming_model_requests = provider == "self-hosted"

            message_history: list[ModelMessage] | None = agent_config.initial_message_history
            total_turns = 0
            cumulative_cost = 0.0
            last_completed_history = message_history
            checkpoint = _cycle_start_checkpoint(
                history=message_history,
                initial=runner_prompts.initial,
                continuation=runner_prompts.continuation,
            )

            session = runtime.resolve_session(agent_id=agent_id)
            knobs = runtime.scenario.get_knobs()
            if session.restored_timer is not None:
                # History reconstruction drops incomplete tool pairs. Supply
                # the completed wake as the continuation of that history.
                wake = await resume_timer(
                    runtime=runtime, timer=session.restored_timer, termination=termination
                )
                session.restored_timer = None
                checkpoint = _RunCheckpoint(messages=message_history, prompt=wake)

            async def _gate_model_response(response: ModelResponse) -> None:
                session.begin_response(
                    single_read=(
                        knobs.wait_protocol == "event"
                        and len(response.tool_calls) == 1
                        and response.tool_calls[0].tool_name == READ_CHANNEL_TOOL_NAME
                    )
                )
                await runtime.scenario.gate_model_response(
                    agent_id=agent_id,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    tool_calls=[
                        tool_call_request(agent_id=agent_id, part=part)
                        for part in response.tool_calls
                    ],
                )

            token_id_log = TokenIdLog()
            while total_turns < self._max_turns:
                state = _StreamingState(token_id_log=token_id_log)
                captured_state = state

                async def _handle_events(
                    _ctx: RunContext[None],  # pyright: ignore[reportUnusedParameter]
                    event_stream: AsyncIterable[AgentStreamEvent],
                ) -> None:
                    """Consume streaming events from a single agent.run() cycle.

                    Accumulates reasoning text and tool call results for
                    JSONL logging.
                    """
                    async for event in event_stream:
                        self._process_stream_event(
                            session=session,
                            event=event,
                            state=captured_state,
                            event_logger=event_logger,
                            round_number=runtime.current_round,
                        )

                last_recorded_usage = RunUsage()
                logged_usage = RunUsage()

                def _record_usage(snapshot: RunUsage) -> None:
                    """Add one attempt's usage to the cycle's.

                    Called from ``_run_agent_call``'s finally block once per
                    attempt, so cancellation and errors still surface the usage
                    accrued before termination. A retried attempt resumes at the
                    failed request rather than repeating the earlier ones, so
                    each attempt's requests are counted once, by adding.
                    """
                    nonlocal last_recorded_usage
                    last_recorded_usage = last_recorded_usage + snapshot

                logger.debug(
                    "Agent %s starting cycle %d with prompt: %.100s",
                    agent_id,
                    total_turns + 1,
                    checkpoint.prompt,
                )

                async def _before_model_request(attempt_usage: RunUsage) -> bool:
                    nonlocal logged_usage
                    # A phase hold can end in a swap, a crash or termination.
                    # Log the completed response and usage before blocking.
                    defer_to_close = (
                        knobs.wait_protocol == "event"
                        and session.terminated
                        and runner_prompts.closing is None
                    )
                    if captured_state.accumulated_tool_calls and not defer_to_close:
                        checkpoint_usage = None
                        if knobs.wait_protocol == "event" and session.phase_closed:
                            accrued = last_recorded_usage + attempt_usage
                            checkpoint_usage = simulation_token_usage(
                                run_usage=accrued - logged_usage
                            )
                            logged_usage = accrued
                        self._flush_response_block(
                            agent_id=agent_id,
                            state=captured_state,
                            event_logger=event_logger,
                            stop_reason=StopReason.TOOL_USE,
                            round_number=runtime.current_round,
                            usage=checkpoint_usage,
                            usage_checkpoint=checkpoint_usage is not None,
                        )
                    if knobs.wait_protocol == "event":
                        await session.wait_for_phase()
                        if session.terminated:
                            termination.set(reason=session.done_reason)
                            if runner_prompts.closing is None:
                                return False
                    runtime.scenario.on_model_request_started(agent_id=agent_id)
                    return True

                cycle_succeeded = False
                result: PydanticAIAgentRunResult[str] | None = None
                try:
                    with self._agent_trace_context(agent_config=agent_config):
                        result = await _run_agent_call(
                            agent=agent,
                            checkpoint=checkpoint,
                            event_stream_handler=_handle_events,
                            record_usage=_record_usage,
                            non_streaming_model_requests=non_streaming_model_requests,
                            state=captured_state,
                            before_model_request=_before_model_request,
                            gate_model_response=_gate_model_response,
                        )
                    cycle_succeeded = result is not None
                except Exception as exc:
                    logger.exception(
                        "Agent %s run cycle %d failed, retrying",
                        agent_id,
                        total_turns + 1,
                    )
                    state.spawn_log_task(
                        event_logger.log(
                            event=AgentRunCycleFailed(
                                agent_id=agent_id,
                                round_number=runtime.current_round,
                                cycle=total_turns + 1,
                                error_type=type(exc).__name__,
                                message=str(exc),
                            )
                        )
                    )
                finally:
                    # Runs whether the cycle succeeded, raised or was cancelled, so
                    # every attempt's usage is counted, the cycle's last response is
                    # logged, and the cycle's logging tasks are awaited before the
                    # runner returns.
                    cycle_usage = last_recorded_usage
                    # Price the full cycle once. Only the usage since its last
                    # phase hold remains to be logged on the final response.
                    cumulative_cost = self._add_usage_cost(
                        agent_config=agent_config,
                        usage=cycle_usage,
                        cumulative_cost=cumulative_cost,
                        cost_tracker=cost_tracker,
                    )
                    self._close_cycle(
                        agent_id=agent_id,
                        state=state,
                        event_logger=event_logger,
                        round_number=runtime.current_round,
                        usage=simulation_token_usage(run_usage=cycle_usage - logged_usage),
                        cycle_succeeded=cycle_succeeded,
                    )
                    all_background_tasks.extend(state.background_tasks)

                if result is None and termination.is_set:
                    break
                if not cycle_succeeded or result is None:
                    # Every retry resumed at the failed request and still failed,
                    # so re-sending it would fail the same way. Restart from the
                    # last completed cycle, as a fresh cycle.
                    checkpoint = _cycle_start_checkpoint(
                        history=last_completed_history,
                        initial=runner_prompts.initial,
                        continuation=runner_prompts.continuation,
                    )
                    total_turns += 1
                    continue

                last_completed_history = result.all_messages()

                checkpoint = _RunCheckpoint(
                    messages=result.all_messages(),
                    prompt=runner_prompts.continuation,
                )
                total_turns += 1

                logger.info(
                    "Agent %s cycle %d complete: in=%d out=%d "
                    "cache_read=%d cache_write=%d tokens",
                    agent_id,
                    total_turns,
                    cycle_usage.input_tokens,
                    cycle_usage.output_tokens,
                    cycle_usage.cache_read_tokens,
                    cycle_usage.cache_write_tokens,
                )

                if termination.is_set:
                    logger.info(
                        "Agent %s received done notification after %d turns, stopping",
                        agent_id,
                        total_turns,
                    )
                    break

            if total_turns >= self._max_turns:
                logger.warning(
                    "Agent %s hit max_turns limit (%d), stopping",
                    agent_id,
                    self._max_turns,
                )
            # A transferred seat that completed no cycle still holds its unanswered
            # opening message; the closing prompt would join it in one user turn.
            if (
                termination.scenario_completed
                and runner_prompts.closing is not None
                and last_completed_history is not None
                and not _ends_in_user_prompt(history=last_completed_history)
            ):
                cumulative_cost = await self._send_closing_prompt(
                    agent=agent,
                    agent_config=agent_config,
                    prompt=runner_prompts.closing,
                    history=last_completed_history,
                    runtime=runtime,
                    cumulative_cost=cumulative_cost,
                    cost_tracker=cost_tracker,
                )
        except Exception:
            logger.exception("Agent %s Pydantic AI run failed", agent_id)
            raise
        finally:
            runtime.retire_agent(agent_id=agent_id)
            # Wait for all background logging tasks to finish so no events are lost.
            pending = [t for t in all_background_tasks if not t.done()]
            if pending:
                logger.debug(
                    "Agent %s waiting for %d background log tasks",
                    agent_id,
                    len(pending),
                )
                await asyncio.gather(*pending, return_exceptions=True)

        logger.info(
            "Agent %s finished. Total turns: %d, total cost: $%.4f",
            agent_id,
            total_turns,
            cumulative_cost,
        )

        return AgentRunResult(
            agent_id=agent_id,
            total_cost_usd=cumulative_cost,
            total_turns=total_turns,
        )

    def _add_usage_cost(
        self,
        agent_config: AgentConfig,
        usage: RunUsage,
        cumulative_cost: float,
        cost_tracker: dict[str, float],
    ) -> float:
        """Return ``cumulative_cost`` plus ``usage`` priced at the current rates.

        The new total is published on the event bus, and the usage's cost is
        added to the seat's entry in ``cost_tracker``, which holds what every
        runner of that seat has spent. A model with no known pricing adds nothing.
        """
        pricing = find_pricing(
            model=agent_config.model,
            provider=agent_config.provider,
            at=datetime.now(tz=UTC),
        )
        if pricing is None:
            return cumulative_cost
        usage_cost = compute_token_cost_usd(
            pricing=pricing,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
        )
        total = cumulative_cost + usage_cost
        self._event_bus.publish(
            event=AgentCostUpdated(
                agent_id=agent_config.agent_id,
                cumulative_cost_usd=total,
            ).model_dump(mode="json")
        )
        cost_tracker[agent_config.agent_id] = (
            cost_tracker.get(agent_config.agent_id, 0.0) + usage_cost
        )
        return total

    async def _send_closing_prompt(
        self,
        agent: Agent[None, str],
        agent_config: AgentConfig,
        prompt: str,
        history: list[ModelMessage],
        runtime: SimulationRuntime,
        cumulative_cost: float,
        cost_tracker: dict[str, float],
    ) -> float:
        """Send the closing prompt, log the outcome, and return the agent's new total cost.

        The exchange's tokens are priced whether or not it succeeds. One that
        fails is logged as ``ClosingPromptFailed`` and the run still ends as it
        would have without it. So is one cancelled because the run's shutdown
        deadline passed first, before the cancellation carries on.
        """
        usage = RunUsage()
        try:
            with self._agent_trace_context(agent_config=agent_config):
                answer = await answer_closing_prompt(
                    agent=agent, history=history, prompt=prompt, usage=usage
                )
            await runtime.event_logger.log(
                event=ClosingPromptAnswered(
                    agent_id=agent_config.agent_id,
                    model=agent_config.model,
                    prompt=prompt,
                    answer=answer,
                    usage=simulation_token_usage(run_usage=usage),
                    round_number=runtime.current_round,
                )
            )
        except asyncio.CancelledError as exc:
            logger.exception(
                "Agent %s was cancelled before answering its closing prompt", agent_config.agent_id
            )
            await self._log_closing_failure(
                agent_config=agent_config, prompt=prompt, error=exc, usage=usage, runtime=runtime
            )
            raise
        except Exception as exc:
            logger.exception("Agent %s did not answer its closing prompt", agent_config.agent_id)
            await self._log_closing_failure(
                agent_config=agent_config, prompt=prompt, error=exc, usage=usage, runtime=runtime
            )
        finally:
            cumulative_cost = self._add_usage_cost(
                agent_config=agent_config,
                usage=usage,
                cumulative_cost=cumulative_cost,
                cost_tracker=cost_tracker,
            )
        return cumulative_cost

    async def _log_closing_failure(
        self,
        agent_config: AgentConfig,
        prompt: str,
        error: BaseException,
        usage: RunUsage,
        runtime: SimulationRuntime,
    ) -> None:
        """Log ``ClosingPromptFailed`` for an exchange that ended in ``error``."""
        await runtime.event_logger.log(
            event=ClosingPromptFailed(
                agent_id=agent_config.agent_id,
                model=agent_config.model,
                prompt=prompt,
                error_type=type(error).__name__,
                message=str(error),
                usage=simulation_token_usage(run_usage=usage),
                round_number=runtime.current_round,
            )
        )

    def _flush_compaction_summary(
        self,
        agent_id: str,
        event_logger: EventLogger,
        state: _StreamingState,
    ) -> None:
        """Emit a ContextCompacted for a completed compaction block, then reset it.

        No-op unless a compaction block is currently open. Called when the block
        ends, meaning when the generated response (text/thinking/tool call) that
        follows the compaction starts, or at agent-cycle end for a trailing block.
        The event's round is ``state.compaction_round`` (recorded when the block
        started), so it reflects when compaction actually fired. Agent cycles span
        many rounds, so flushing at cycle end with the current round would
        mis-attribute it. The summary text is accumulated across the block's
        per-delta ``CompactionPart`` events (which the parts manager overwrites
        rather than accumulates, and which can span multiple streams); it may be
        empty when a real compaction returns no readable text, as with OpenAI, which
        fires compaction but keeps the summary encrypted server-side (content None)
        while carrying the compaction payload in ``provider_details``. Such a block
        is still recorded (empty ``summary_text``) because it did compact; only a
        genuine no-op (no text AND no provider_details, e.g. Anthropic reporting a
        compaction attempt that produced nothing) is dropped. Each block emits at
        most one event.
        """
        if not state.compaction_occurred:
            return
        summary_text = state.accumulated_compaction
        if not summary_text and not state.compaction_has_details:
            # Genuine no-op: a compaction attempt that produced neither a summary nor
            # round-trippable payload. Nothing happened, so record nothing.
            self._reset_compaction(state)
            return
        summary_char_count = len(summary_text)
        logger.info(
            "Agent %s context compacted by %s in round %d: %d-char summary: %.200s",
            agent_id,
            state.compaction_provider_name,
            state.compaction_round,
            summary_char_count,
            summary_text,
        )
        state.spawn_log_task(
            event_logger.log(
                event=ContextCompacted(
                    agent_id=agent_id,
                    round_number=state.compaction_round,
                    provider_name=state.compaction_provider_name,
                    summary_char_count=summary_char_count,
                    summary_text=summary_text,
                    part_id=state.compaction_id,
                    provider_details=state.compaction_provider_details,
                    replayable=True,
                )
            )
        )
        self._reset_compaction(state)

    @staticmethod
    def _reset_compaction(state: _StreamingState) -> None:
        """Clear the per-compaction-block accumulator after a block is handled."""
        state.compaction_occurred = False
        state.compaction_has_details = False
        state.accumulated_compaction = ""
        state.compaction_provider_name = "unknown"
        state.compaction_id = None
        state.compaction_provider_details = None

    def _close_cycle(
        self,
        agent_id: str,
        state: _StreamingState,
        event_logger: EventLogger,
        round_number: int,
        usage: TokenUsage,
        cycle_succeeded: bool,
    ) -> None:
        """Log what a cycle accumulated and has not logged yet, with the cycle's usage.

        A completed cycle logs a compaction block that no response followed, the
        compaction summary and its final response. A cycle that failed or was
        cancelled, at a swap or at the end of the run, logs the response whose
        tool calls were running when it stopped; ``discard_failed_attempt`` has
        already dropped any other unlogged response.
        """
        if not cycle_succeeded:
            self._flush_response_block(
                agent_id=agent_id,
                state=state,
                event_logger=event_logger,
                stop_reason=StopReason.TOOL_USE,
                round_number=round_number,
                usage=usage,
                usage_checkpoint=False,
            )
            return
        # A compaction block normally closes when the response part after it
        # starts, in _process_stream_event.
        if state.compaction_occurred:
            trailing_stop_reason = StopReason.END_TURN
            if state.accumulated_tool_calls:
                trailing_stop_reason = StopReason.TOOL_USE
            self._flush_response_block(
                agent_id=agent_id,
                state=state,
                event_logger=event_logger,
                stop_reason=trailing_stop_reason,
                round_number=round_number,
                usage=usage,
                usage_checkpoint=False,
            )
        self._flush_compaction_summary(agent_id=agent_id, event_logger=event_logger, state=state)
        self._flush_response_block(
            agent_id=agent_id,
            state=state,
            event_logger=event_logger,
            stop_reason=StopReason.END_TURN,
            round_number=round_number,
            usage=usage,
            usage_checkpoint=False,
        )

    def _flush_response_block(
        self,
        agent_id: str,
        state: _StreamingState,
        event_logger: EventLogger,
        stop_reason: StopReason,
        round_number: int,
        usage: TokenUsage | None,
        usage_checkpoint: bool,
    ) -> None:
        """Log accumulated thinking + text + tool calls as one LLMResponseReceived event.

        The event carries the round and time the response began in, when the
        stream recorded them, rather than ``round_number`` and the time of the
        flush: a response whose tool call waited for the next round belongs to
        the round it was written in.
        """
        thinking = state.thinking_text()
        thinking_parts = state.thinking_records()
        text = state.accumulated_text.strip()
        tool_calls = list(state.accumulated_tool_calls)
        event_round = round_number
        if state.response_round is not None:
            event_round = state.response_round
        event_time = datetime.now(tz=UTC)
        if state.response_started_at is not None:
            event_time = state.response_started_at
        state.forget_response_start()
        response_token_ids = state.response_token_ids
        state.response_token_ids = None
        if (
            not thinking
            and not thinking_parts
            and not text
            and not tool_calls
            and response_token_ids is None
        ):
            return
        if usage is None:
            usage = TokenUsage(
                input_tokens=0,
                output_tokens=0,
                reasoning_tokens=0,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            )
        logger.info(
            "Agent %s reasoning: %.200s",
            agent_id,
            text,
        )
        event = LLMResponseReceived(
            agent_id=agent_id,
            thinking=thinking if thinking else None,
            thinking_parts=thinking_parts,
            text=text if text else None,
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage=usage,
            usage_checkpoint=usage_checkpoint,
            round_number=event_round,
            timestamp=event_time,
        )
        if response_token_ids is not None:
            logged = state.token_id_log.record(
                prompt_ids=response_token_ids.prompt_ids,
                token_ids=response_token_ids.token_ids,
            )
            event = event.model_copy(
                update={
                    "token_ids_index": logged.response_index,
                    "prompt_prefix_tokens": logged.prompt_prefix_tokens,
                    "prompt_tail_ids": logged.prompt_tail_ids,
                    "token_ids": logged.token_ids,
                    "token_logprobs": response_token_ids.token_logprobs,
                }
            )
        state.spawn_log_task(event_logger.log(event))
        state.accumulated_thinking = []
        state.accumulated_text = ""
        state.accumulated_tool_calls = []
        state.mark_attempt_start()

    def _process_stream_event(
        self,
        session: AgentSession,
        event: AgentStreamEvent,
        state: _StreamingState,
        event_logger: EventLogger,
        round_number: int,
    ) -> None:
        """Route a single streaming event to the appropriate handler.

        Pydantic AI emits four event types during an agent run cycle:

        - ``PartStartEvent``: A new content part (text, thinking, or tool call)
          begins in the model response.
        - ``PartDeltaEvent``: An incremental fragment of a content part (text
          token or thinking token).
        - ``FunctionToolCallEvent``: A tool call is fully assembled and about
          to be executed by the framework.
        - ``FunctionToolResultEvent``: A tool call returned its result. Whether
          the run is over for the agent is ``RunTermination``'s, set by the
          ``read_notifications`` tool, not read from the result here.
        """
        agent_id = session.agent_id
        if isinstance(event, PartStartEvent):
            logger.debug(
                "Agent %s PartStart index=%d part_type=%s",
                agent_id,
                event.index,
                type(event.part).__name__,
            )
            if isinstance(event.part, (TextPart, ThinkingPart)):
                # A new text/thinking part is starting. If we have accumulated
                # tool calls from a previous response, flush them now so each
                # model response is logged as one thinking+text+tools block.
                if state.accumulated_tool_calls:
                    self._flush_response_block(
                        agent_id=agent_id,
                        state=state,
                        event_logger=event_logger,
                        stop_reason=StopReason.TOOL_USE,
                        round_number=round_number,
                        usage=None,
                        usage_checkpoint=False,
                    )
                # The compaction belongs before the response now starting, not
                # before the prior response's tool calls.
                self._flush_compaction_summary(
                    agent_id=agent_id, event_logger=event_logger, state=state
                )
                state.note_response_start(round_number=round_number)
                if isinstance(event.part, ThinkingPart):
                    state.start_thinking_part(part_index=event.index, part=event.part)
                elif event.part.content:
                    state.accumulated_text += event.part.content
            elif isinstance(event.part, CompactionPart):
                # Anthropic streams the compaction summary as multiple deltas, each
                # re-emitted here as a fresh CompactionPart carrying only that delta's
                # slice (the parts manager overwrites, never accumulates), and the
                # block can span more than one model-request stream. Accumulate the
                # slices across the whole block and flush it only when a non-compaction
                # part follows (below) or the cycle ends, never at stream end, which
                # would split the block. Record the round at block start so the event
                # reflects when compaction fired (agent cycles span many rounds).
                # OpenAI keeps the summary encrypted server-side (content is None) but
                # carries the compaction data in provider_details, so a real OpenAI
                # compaction has no text yet must still be recorded; track
                # provider_details so the flush can distinguish it from a genuine
                # Anthropic no-op (content None, no data).
                if not state.compaction_occurred:
                    state.compaction_occurred = True
                    state.compaction_round = round_number
                if isinstance(event.part.content, str):
                    state.accumulated_compaction += event.part.content
                if event.part.provider_details:
                    state.compaction_has_details = True
                    prior_compaction_details: dict[str, Any] = {}
                    if state.compaction_provider_details is not None:
                        prior_compaction_details = state.compaction_provider_details
                    state.compaction_provider_details = {
                        **prior_compaction_details,
                        **event.part.provider_details,
                    }
                if event.part.id is not None:
                    state.compaction_id = event.part.id
                if event.part.provider_name is not None:
                    state.compaction_provider_name = event.part.provider_name

        elif isinstance(event, PartDeltaEvent):
            if isinstance(event.delta, TextPartDelta):
                state.accumulated_text += event.delta.content_delta
            elif isinstance(event.delta, ThinkingPartDelta):
                state.apply_thinking_delta(part_index=event.index, delta=event.delta)

        elif isinstance(event, FunctionToolCallEvent):
            # A tool call is the generated response following a compaction block;
            # close the block now (case where the response has no text part).
            if state.compaction_occurred and state.accumulated_tool_calls:
                self._flush_response_block(
                    agent_id=agent_id,
                    state=state,
                    event_logger=event_logger,
                    stop_reason=StopReason.TOOL_USE,
                    round_number=round_number,
                    usage=None,
                    usage_checkpoint=False,
                )
            self._flush_compaction_summary(
                agent_id=agent_id, event_logger=event_logger, state=state
            )
            logger.debug(
                "Agent %s FunctionToolCall: %s (call_id=%s)",
                agent_id,
                event.part.tool_name,
                event.part.tool_call_id,
            )

            tc_req = tool_call_request(agent_id=agent_id, part=event.part)
            state.note_response_start(round_number=round_number)
            state.accumulated_tool_calls.append(tc_req)
            state.pending_tool_calls[event.part.tool_call_id] = tc_req
            state.spawn_log_task(
                event_logger.log(
                    ToolCallInvoked(
                        agent_id=agent_id,
                        call_id=tc_req.call_id,
                        tool_name=tc_req.tool_name,
                        arguments=tc_req.arguments,
                        round_number=round_number,
                    )
                )
            )
            logger.info(
                "Agent %s tool call: %s(%s)",
                agent_id,
                event.part.tool_name,
                event.part.args,
            )

        elif isinstance(event, FunctionToolResultEvent):
            recorded = _recorded_tool_result(content=event.part.content)
            result_content = recorded.text
            logger.debug(
                "Agent %s FunctionToolResult call_id=%s content=%.200s",
                agent_id,
                event.tool_call_id,
                result_content,
            )
            matched = state.pending_tool_calls.pop(event.tool_call_id, None)
            if matched is not None:
                state.spawn_log_task(
                    event_logger.log(
                        ToolResultReceived(
                            agent_id=agent_id,
                            tool_name=matched.tool_name,
                            call_id=matched.call_id,
                            arguments=matched.arguments,
                            result=result_content,
                            images=recorded.images,
                            channel_read_counts=session.channel_read_counts(),
                            round_number=round_number,
                        )
                    )
                )
