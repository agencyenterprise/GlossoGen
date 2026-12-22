"""The tools one agent is offered, built as pydantic-ai function tools.

Every tool runs in the runner's process, in the calling agent's own task. The
agent id is bound when the tool is built: an executor receives it as its
``agent_id`` argument and the model never supplies it, so the remaining
parameters are the schema the model sees. A tool refuses a call by raising
``ValueError``, which reaches the model as the tool's error in the executor's
words; any other exception is logged here and reaches the model as
``Error executing tool <name>``. A result that attaches images, such as a
``read_channel`` result listing drawings, reaches the model with the images
after its JSON.

The tools themselves are the runtime's ``ToolSpec`` list
(:mod:`glossogen.runtime.agent_tool_specs`). ``list_offered_tool_definitions``
and ``list_tool_definitions`` describe them with the schema that pydantic-ai
sends the model. ``list_offered_tool_definitions`` lists one agent's tools in the
order that ``build_agent_tools`` builds them. The entry point hands it to the
supervisor for the ``agent_registered`` event. ``list_tool_definitions`` lists
every tool that any agent of the scenario can be offered, and the ATIF export
calls it.
"""

import asyncio
import inspect
import json
import logging
import typing
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel
from pydantic_ai import ModelRetry, Tool

from glossogen.models.communication_tool_names import READ_CHANNEL_TOOL_NAME, SEND_MESSAGE_TOOL_NAME
from glossogen.models.mcp_responses import CarriesImages, ReadChannelResult
from glossogen.models.read_notifications_schema import ReadNotificationsArguments
from glossogen.models.tool_definition import RecordedToolDefinition
from glossogen.run_replay.tool_return_images import tool_return_with_images
from glossogen.runners.read_notifications_tool import (
    RunTermination,
    build_wait_tool,
    park_and_render,
    wait_definitions,
)
from glossogen.runtime.agent_tool_specs import (
    Executor,
    ToolSpec,
    offered_tool_specs,
    tool_specs,
)
from glossogen.runtime.simulation_state import SimulationRuntime

logger = logging.getLogger(__name__)

TOOL_ERROR_RETRY_LIMIT = 1_000_000
"""How many tool errors one agent cycle may carry before pydantic-ai aborts it.

A refusal is the scenario telling the agent what it did wrong, not a fault of
the run, so a cycle is not aborted however many an agent collects.
"""

AGENT_ID_PARAMETER = "agent_id"


def build_agent_tools(
    runtime: SimulationRuntime, agent_id: str, termination: RunTermination
) -> list[Tool[None]]:
    """The tools that ``agent_id`` is offered, in the order that the model receives them.

    They are the specs that ``offered_tool_specs`` keeps, then the protocol's wait tools.
    """
    specs = offered_tool_specs(runtime=runtime, agent_id=agent_id)
    tools = [
        _bind(spec=spec, runtime=runtime, agent_id=agent_id, termination=termination)
        for spec in specs
    ]
    tools.extend(
        build_wait_tool(
            runtime=runtime, agent_id=agent_id, termination=termination, definition=definition
        )
        for definition in wait_definitions(
            runtime=runtime, messaging=any(spec.name == SEND_MESSAGE_TOOL_NAME for spec in specs)
        )
    )
    return tools


def list_offered_tool_definitions(
    runtime: SimulationRuntime, agent_id: str
) -> list[RecordedToolDefinition]:
    """The definitions of the tools that ``build_agent_tools`` builds for ``agent_id``.

    They are in the same order as the tools.
    """
    return _definitions_with_waits(
        runtime=runtime, specs=offered_tool_specs(runtime=runtime, agent_id=agent_id)
    )


def list_tool_definitions(runtime: SimulationRuntime) -> list[RecordedToolDefinition]:
    """Every tool that an agent can be offered, with the schema that the model would see."""
    return _definitions_with_waits(runtime=runtime, specs=tool_specs(runtime=runtime))


def _definitions_with_waits(
    runtime: SimulationRuntime, specs: list[ToolSpec]
) -> list[RecordedToolDefinition]:
    """The definitions of ``specs`` in their order, followed by the wait tools."""
    definitions = [_definition_of(spec=spec) for spec in specs]
    definitions.extend(
        wait_definitions(
            runtime=runtime, messaging=any(spec.name == SEND_MESSAGE_TOOL_NAME for spec in specs)
        )
    )
    return definitions


def _definition_of(spec: ToolSpec) -> RecordedToolDefinition:
    """``spec`` with the input schema that pydantic-ai builds for it."""

    async def describe(**arguments: Any) -> Any:
        raise NotImplementedError("a tool definition is never called")

    tool = Tool(
        _with_schema_of(function=describe, spec=spec),
        takes_ctx=False,
        name=spec.name,
        description=spec.description,
    )
    return RecordedToolDefinition(
        name=spec.name,
        description=spec.description,
        input_schema=tool.tool_def.parameters_json_schema,
    )


def _bind(
    spec: ToolSpec, runtime: SimulationRuntime, agent_id: str, termination: RunTermination
) -> Tool[None]:
    """A pydantic-ai tool that runs ``spec.executor`` as ``agent_id``."""

    async def call(**arguments: Any) -> Any:
        session = runtime.resolve_session(agent_id=agent_id)
        if session.terminated:
            # The agent is being torn down for its swapped-in successor; a
            # state-mutating call now would land under the new occupant.
            raise ModelRetry(
                f"Agent '{agent_id}' is being swapped out; tool '{spec.name}' rejected. "
                "Read your notifications to exit cleanly."
            )
        try:
            if spec.timeout_s is None:
                result = await spec.executor(agent_id=agent_id, **arguments)
            else:
                result = await asyncio.wait_for(
                    spec.executor(agent_id=agent_id, **arguments), timeout=spec.timeout_s
                )
        except ValueError as exc:
            raise ModelRetry(str(exc)) from exc
        except asyncio.TimeoutError:
            logger.exception(
                "Tool %s for agent %s exceeded %.0fs and was cancelled to free the agent",
                spec.name,
                agent_id,
                spec.timeout_s,
            )
            return (
                f"The '{spec.name}' action timed out after {spec.timeout_s:.0f} seconds "
                "and was cancelled. Try again."
            )
        except ModelRetry:
            raise
        except Exception as exc:
            logger.exception("Tool %s raised for agent %s", spec.name, agent_id)
            raise ModelRetry(f"Error executing tool {spec.name}") from exc
        if (
            spec.name == READ_CHANNEL_TOOL_NAME
            and isinstance(result, ReadChannelResult)
            and session.repeated_read(channel_id=arguments["channel_id"], result=result)
        ):
            return await park_and_render(
                runtime=runtime,
                agent_id=agent_id,
                arguments=ReadNotificationsArguments(),
                restored_timer=None,
                termination=termination,
            )
        return _model_content(result=result)

    return Tool(
        _with_schema_of(function=call, spec=spec),
        takes_ctx=False,
        name=spec.name,
        description=spec.description,
        max_retries=TOOL_ERROR_RETRY_LIMIT,
    )


def _model_content(result: Any) -> Any:
    """What the model receives for an executor's result.

    A result that attaches images becomes its JSON followed by the images, so
    the model sees each image itself. Any other model is sent as a mapping.
    """
    if isinstance(result, CarriesImages) and result.attached_images:
        return tool_return_with_images(
            text=json.dumps(result.model_dump()), images=result.attached_images
        )
    if isinstance(result, BaseModel):
        return result.model_dump()
    return result


def _with_schema_of(function: Callable[..., Awaitable[Any]], spec: ToolSpec) -> Executor:
    """Give ``function`` the executor's signature and annotations, less ``agent_id``.

    pydantic-ai builds a tool's schema from these, so the model sees the
    executor's own parameters and types, and not the agent id the runner binds.
    """
    signature = inspect.signature(spec.executor)
    if AGENT_ID_PARAMETER not in signature.parameters:
        raise ValueError(f"tool {spec.name!r}: its executor must take {AGENT_ID_PARAMETER}")
    hints = typing.get_type_hints(spec.executor)
    parameters = [
        parameter for name, parameter in signature.parameters.items() if name != AGENT_ID_PARAMETER
    ]
    annotations = {
        name: hints[name]
        for name in signature.parameters
        if name != AGENT_ID_PARAMETER and name in hints
    }
    if "return" in hints:
        annotations["return"] = hints["return"]
    function.__signature__ = signature.replace(parameters=parameters)  # type: ignore[attr-defined]  # pyright: ignore[reportFunctionMemberAccess]
    function.__annotations__ = annotations
    function.__name__ = spec.name
    function.__doc__ = None
    return function
