"""The ``agent_conversations`` table: one row per agent generation, holding its chat messages.

Each row holds what one model was sent and what it returned, in the message shape
that OpenAI's chat format and Hugging Face's TRL use: ``system``, ``user``,
``assistant`` messages with ``tool_calls``, and ``tool`` messages that answer a call by
``tool_call_id``. A call's ``arguments`` are a JSON string, as in that format, so the
column has one type whatever the tool takes. ``reasoning_content`` holds a response's
reasoning where the model returned it.

The rows are built from the ATIF trajectories, so a swapped seat has one row per
generation and a step that the agent received as history from another run is marked
``is_copied_context``. The other agents' channel messages and the scenario's briefings
appear where that agent read them: as the results of its own tool calls.
"""

from typing import Any

import orjson
import pyarrow as pa

from glossogen.atif_export.atif_models import AtifStep, AtifStepSource, AtifTrajectory

AGENT_CONVERSATIONS_TABLE_NAME = "agent_conversations"

_TOOL_CALL_TYPE = pa.struct(
    [
        ("id", pa.string()),
        ("type", pa.string()),
        ("function", pa.struct([("name", pa.string()), ("arguments", pa.string())])),
    ]
)

_MESSAGE_TYPE = pa.struct(
    [
        ("role", pa.string()),
        ("content", pa.string()),
        ("reasoning_content", pa.string()),
        ("tool_calls", pa.list_(_TOOL_CALL_TYPE)),
        ("tool_call_id", pa.string()),
        ("name", pa.string()),
        ("step_id", pa.int64()),
        ("is_copied_context", pa.bool_()),
    ]
)

AGENT_CONVERSATIONS_SCHEMA = pa.schema(
    [
        ("run_id", pa.string()),
        ("scenario_name", pa.string()),
        ("agent_id", pa.string()),
        ("generation", pa.int64()),
        ("trajectory_id", pa.string()),
        ("model", pa.string()),
        ("provider", pa.string()),
        ("tools", pa.string()),
        ("messages", pa.list_(_MESSAGE_TYPE)),
    ]
)


def agent_conversations_table(trajectories: list[AtifTrajectory]) -> pa.Table:
    """One row per trajectory, in the order given."""
    rows = [_conversation_row(trajectory=trajectory) for trajectory in trajectories]
    return pa.Table.from_pylist(rows, schema=AGENT_CONVERSATIONS_SCHEMA)


def _conversation_row(trajectory: AtifTrajectory) -> dict[str, Any]:
    """The run, the agent and its model, the tools it was offered, and its messages."""
    messages: list[dict[str, Any]] = []
    for step in trajectory.steps:
        messages.extend(_step_messages(step=step))
    return {
        "run_id": trajectory.session_id,
        "scenario_name": trajectory.extra["scenario_name"],
        "agent_id": trajectory.agent.extra["agent_id"],
        "generation": trajectory.extra["generation"],
        "trajectory_id": trajectory.trajectory_id,
        "model": trajectory.agent.model_name,
        "provider": trajectory.agent.extra["provider"],
        "tools": orjson.dumps(trajectory.agent.tool_definitions).decode("utf-8"),
        "messages": messages,
    }


def _message(
    role: str,
    content: str,
    step: AtifStep,
    reasoning_content: str | None,
    tool_calls: list[dict[str, Any]] | None,
    tool_call_id: str | None,
    name: str | None,
) -> dict[str, Any]:
    """One chat message, with the ATIF step it came from."""
    return {
        "role": role,
        "content": content,
        "reasoning_content": reasoning_content,
        "tool_calls": tool_calls,
        "tool_call_id": tool_call_id,
        "name": name,
        "step_id": step.step_id,
        "is_copied_context": step.is_copied_context is True,
    }


def _step_messages(step: AtifStep) -> list[dict[str, Any]]:
    """A system or user step as one message; an agent step as its response and its results."""
    if step.source == AtifStepSource.SYSTEM:
        return [_plain_message(role="system", step=step)]
    if step.source == AtifStepSource.USER:
        return [_plain_message(role="user", step=step)]
    return [_assistant_message(step=step), *_tool_messages(step=step)]


def _plain_message(role: str, step: AtifStep) -> dict[str, Any]:
    """A system or user message holding the step's text."""
    return _message(
        role=role,
        content=step.message,
        step=step,
        reasoning_content=None,
        tool_calls=None,
        tool_call_id=None,
        name=None,
    )


def _assistant_message(step: AtifStep) -> dict[str, Any]:
    """An agent step's text, reasoning and tool calls."""
    tool_calls = None
    if step.tool_calls:
        tool_calls = [
            {
                "id": call.tool_call_id,
                "type": "function",
                "function": {
                    "name": call.function_name,
                    "arguments": orjson.dumps(call.arguments).decode("utf-8"),
                },
            }
            for call in step.tool_calls
        ]
    return _message(
        role="assistant",
        content=step.message,
        step=step,
        reasoning_content=step.reasoning_content,
        tool_calls=tool_calls,
        tool_call_id=None,
        name=None,
    )


def _tool_messages(step: AtifStep) -> list[dict[str, Any]]:
    """One message per tool result of an agent step, named after the call it answers."""
    if step.observation is None or step.tool_calls is None:
        return []
    function_by_call_id = {call.tool_call_id: call.function_name for call in step.tool_calls}
    return [
        _message(
            role="tool",
            content=result.content,
            step=step,
            reasoning_content=None,
            tool_calls=None,
            tool_call_id=result.source_call_id,
            name=function_by_call_id[result.source_call_id],
        )
        for result in step.observation.results
    ]
