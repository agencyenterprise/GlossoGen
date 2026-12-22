"""The ``read_notifications`` tool.

The call parks the agent in the runtime's wait registry and returns once a
condition of its ``wait_for`` holds. While parked, the agent makes no model
request, and a scenario that simulates time sees the agent as parked rather than
as a tool call in flight. pydantic-ai reports the call and its result as for any
tool, so the event log, history reconstruction and history cleanup handle it
like any other tool.

A call issued alongside other tool calls does not park. The siblings run, and
this call answers ``no_activity`` asking the agent to call it on its own.
"""

import logging
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_ai import RunContext, Tool
from pydantic_ai.messages import ModelResponse, ToolCallPart

from glossogen.models.event import AgentResumed, RunStatus, ToolResultReceived, WaitRegistered
from glossogen.models.read_notifications_schema import (
    FINISH_DESCRIPTION,
    FINISH_ROUND_TOOL_NAME,
    READ_NOTIFICATIONS_TOOL_NAME,
    SILENT_FINISH_DESCRIPTION,
    ReadNotificationsArguments,
    event_wait_model,
    read_notifications_arguments_model,
    read_notifications_description,
    read_notifications_tool_definition,
)
from glossogen.models.tool_definition import RecordedToolDefinition
from glossogen.run_replay.message_rewind import PendingTimer
from glossogen.runtime.session_notification_inbox import SessionNotificationInbox
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.scenario_contract.notification_delivery import Wake, render_parallel_rejection
from glossogen.scenario_contract.parked_wait import WakeReason

logger = logging.getLogger(__name__)


class RunTermination:
    """Set when a resumed wait ended the run for this agent; the runner stops after that cycle.

    ``reason`` is the done notification's: the run's ``RunStatus`` value when the
    run itself stopped, ``agent_swap`` when only this agent was replaced.
    """

    def __init__(self) -> None:
        self._reason: str | None = None

    def set(self, reason: str) -> None:
        """Record that the run is over for this agent, and why."""
        self._reason = reason

    @property
    def is_set(self) -> bool:
        """True once a wait resumed with the run over."""
        return self._reason is not None

    @property
    def scenario_completed(self) -> bool:
        """True when the run ended because the scenario completed, not a swap or a kill."""
        return self._reason == RunStatus.SCENARIO_COMPLETE.value


def _called_with_siblings(messages: list[Any]) -> bool:
    """True when the response that issued this call also issued other tool calls."""
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            calls = [part for part in message.parts if isinstance(part, ToolCallPart)]
            return len(calls) > 1
    return False


def wait_definitions(runtime: SimulationRuntime, messaging: bool) -> list[RecordedToolDefinition]:
    """The exact wait contracts sent to the model and recorded for replay."""
    scenario = runtime.scenario
    knobs = scenario.get_knobs()
    if knobs.wait_protocol == "legacy":
        return [
            read_notifications_tool_definition(
                scenario_description=scenario.read_notifications_description(),
                wait_reasoning=knobs.wait_reasoning,
            )
        ]
    finish_description = SILENT_FINISH_DESCRIPTION
    if messaging:
        finish_description = FINISH_DESCRIPTION
    return [
        RecordedToolDefinition(
            name=name,
            description=read_notifications_description(
                scenario_description=description, wait_reasoning=knobs.wait_reasoning
            ),
            input_schema=event_wait_model(
                virtual=virtual, reasoning=knobs.wait_reasoning
            ).model_json_schema(),
        )
        for name, description, virtual in (
            (FINISH_ROUND_TOOL_NAME, finish_description, False),
            (
                READ_NOTIFICATIONS_TOOL_NAME,
                scenario.read_notifications_description(),
                scenario.supports_virtual_waits(),
            ),
        )
    ]


def build_wait_tool(
    runtime: SimulationRuntime,
    agent_id: str,
    termination: RunTermination,
    definition: RecordedToolDefinition,
) -> Tool[None]:
    """Bind a wait contract to the shared registry and notification renderer."""
    knobs = runtime.scenario.get_knobs()
    finishing = definition.name == FINISH_ROUND_TOOL_NAME
    arguments_model: type[BaseModel]
    if knobs.wait_protocol == "legacy":
        arguments_model = read_notifications_arguments_model(wait_reasoning=knobs.wait_reasoning)
    else:
        arguments_model = event_wait_model(
            virtual=not finishing and runtime.scenario.supports_virtual_waits(),
            reasoning=knobs.wait_reasoning,
        )

    async def read_notifications(ctx: RunContext[None], **arguments: Any) -> str:
        try:
            validated = arguments_model.model_validate(arguments)
            values = validated.model_dump()
            if finishing:
                values["wait_for"] = "next_round"
            canonical = read_notifications_arguments_model(wait_reasoning=knobs.wait_reasoning)
            parsed = canonical.model_validate(values)
        except ValidationError as error:
            logger.exception("Agent %s passed invalid %s arguments", agent_id, definition.name)
            return f"Invalid arguments for {definition.name}: {error}"
        session = runtime.resolve_session(agent_id=agent_id)
        if _called_with_siblings(messages=ctx.messages):
            logger.info("Agent %s %s rejected: parallel call", agent_id, definition.name)
            inbox = SessionNotificationInbox(session=session, channel_router=runtime.channel_router)
            return render_parallel_rejection(
                current_round=runtime.current_round,
                pending_count=inbox.remaining(),
                tool_name=definition.name,
            )
        return await park_and_render(
            runtime=runtime,
            agent_id=agent_id,
            arguments=parsed,
            termination=termination,
            restored_timer=None,
        )

    return Tool.from_schema(
        function=read_notifications,
        name=definition.name,
        description=definition.description,
        json_schema=definition.input_schema,
        takes_ctx=True,
    )


async def park_and_render(
    runtime: SimulationRuntime,
    agent_id: str,
    arguments: ReadNotificationsArguments,
    termination: RunTermination,
    restored_timer: PendingTimer | None,
) -> str:
    """Park the agent, wait for its wake, and return the scenario's rendering of it."""
    registry = runtime.wait_registry
    registration = None
    if restored_timer is not None:
        registration = restored_timer.wait
    wait = registry.register(
        agent_id=agent_id,
        wait_for=arguments.wait_kind,
        deadline_s=arguments.timeout_s,
        restored_timer=registration,
    )
    try:
        if restored_timer is None:
            virtual_deadline_s = None
            if wait.deadline_s is not None and runtime.scenario.supports_virtual_waits():
                virtual_deadline_s = wait.registered_at + wait.deadline_s
            await runtime.event_logger.log(
                event=WaitRegistered(
                    agent_id=agent_id,
                    round_number=runtime.current_round,
                    wait_id=wait.wait_id,
                    wait_for=arguments.wait_kind,
                    deadline_s=wait.deadline_s,
                    virtual_deadline_s=virtual_deadline_s,
                    reasoning=arguments.stated_reasoning,
                )
            )
        signal = await wait.future
    finally:
        # A cancelled runner cancels the future it awaits, so a cancelled future
        # is the case to clean up, alongside one that never resolved.
        if not wait.future.done() or wait.future.cancelled():
            registry.cancel(wait=wait)
    session = runtime.resolve_session(agent_id=agent_id)
    terminated = WakeReason.DONE in signal.reasons
    wake = Wake(
        wait_for=arguments.wait_kind,
        reasons=signal.reasons,
        waited_seconds=signal.waited_seconds,
        inbox=SessionNotificationInbox(session=session, channel_router=runtime.channel_router),
        terminated=terminated,
        done_reason=session.done_reason,
        release_detail=signal.release_detail,
    )
    rendered = await runtime.scenario.read_notifications(agent_id=agent_id, wake=wake)
    if restored_timer is not None:
        # No live pydantic-ai tool invocation remains to log this return.
        # Persist it before closing the wait so a second resume can replay it.
        call = restored_timer.call
        await runtime.event_logger.log(
            event=ToolResultReceived(
                agent_id=agent_id,
                round_number=runtime.current_round,
                call_id=call.call_id,
                tool_name=call.tool_name,
                arguments=call.arguments,
                result=rendered,
                channel_read_counts=session.channel_read_counts(),
            )
        )
    await runtime.event_logger.log(
        event=AgentResumed(
            agent_id=agent_id,
            round_number=runtime.current_round,
            wait_id=wait.wait_id,
            wake_reasons=[reason.value for reason in signal.reasons],
            waited_seconds=signal.waited_seconds,
            terminated=terminated,
        )
    )
    if terminated:
        termination.set(reason=session.done_reason)
    return rendered


async def resume_timer(
    runtime: SimulationRuntime, timer: PendingTimer, termination: RunTermination
) -> str:
    """Continue an interrupted timer before the runner makes its next request.

    Older logs store relative seconds only. New virtual clocks store an
    absolute deadline against the scenario's restored clock.
    """
    return await park_and_render(
        runtime=runtime,
        agent_id=timer.wait.agent_id,
        termination=termination,
        arguments=ReadNotificationsArguments.model_validate(
            {"wait_for": timer.wait.wait_for.value, "timeout_s": timer.wait.deadline_s}
        ),
        restored_timer=timer,
    )
