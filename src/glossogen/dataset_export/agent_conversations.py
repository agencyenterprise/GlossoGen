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

A tool call that the log holds no result for is left out of the conversation, though
its ATIF step keeps it. The chat format needs every call answered, and an agent that
resumed after such a call was sent its history without it.
"""

from typing import Literal

import orjson
import pyarrow as pa
from pydantic import BaseModel

from glossogen.atif_export.atif_models import AtifStep, AtifStepSource, AtifTrajectory
from glossogen.atif_export.step_tool_results import step_tool_results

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


class ChatFunctionCall(BaseModel):
    """The function a tool call names, and its arguments as a JSON string."""

    name: str
    arguments: str


class ChatToolCall(BaseModel):
    """One tool call of an assistant message."""

    id: str
    type: Literal["function"]
    function: ChatFunctionCall


class ChatMessage(BaseModel):
    """One message of a conversation, with the ATIF step it came from."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    reasoning_content: str | None
    tool_calls: list[ChatToolCall] | None
    tool_call_id: str | None
    name: str | None
    step_id: int
    is_copied_context: bool


class ConversationRow(BaseModel):
    """One row of the table: the run, the agent and its model, its tools, and its messages."""

    run_id: str
    scenario_name: str
    agent_id: str
    generation: int
    trajectory_id: str
    model: str
    provider: str
    tools: str
    messages: list[ChatMessage]


def agent_conversations_table(trajectories: list[AtifTrajectory]) -> pa.Table:
    """One row per trajectory, in the order given."""
    rows = [_conversation_row(trajectory=trajectory).model_dump() for trajectory in trajectories]
    table: pa.Table = pa.Table.from_pylist(rows, schema=AGENT_CONVERSATIONS_SCHEMA)
    return table


def _conversation_row(trajectory: AtifTrajectory) -> ConversationRow:
    """The run, the agent and its model, the tools it was offered, and its messages."""
    messages: list[ChatMessage] = []
    for step in trajectory.steps:
        messages.extend(_step_messages(step=step))
    return ConversationRow(
        run_id=trajectory.session_id,
        scenario_name=trajectory.extra["scenario_name"],
        agent_id=trajectory.agent.extra["agent_id"],
        generation=trajectory.extra["generation"],
        trajectory_id=trajectory.trajectory_id,
        model=trajectory.agent.model_name,
        provider=trajectory.agent.extra["provider"],
        tools=orjson.dumps(trajectory.agent.tool_definitions).decode("utf-8"),
        messages=messages,
    )


def _step_messages(step: AtifStep) -> list[ChatMessage]:
    """A system or user step as one message; an agent step as its response and its results."""
    if step.source == AtifStepSource.SYSTEM:
        return [_plain_message(role="system", step=step)]
    if step.source == AtifStepSource.USER:
        return [_plain_message(role="user", step=step)]
    return [_assistant_message(step=step), *_tool_messages(step=step)]


def _plain_message(role: Literal["system", "user"], step: AtifStep) -> ChatMessage:
    """A system or user message holding the step's text."""
    return ChatMessage(
        role=role,
        content=step.message,
        reasoning_content=None,
        tool_calls=None,
        tool_call_id=None,
        name=None,
        step_id=step.step_id,
        is_copied_context=step.is_copied_context is True,
    )


def _assistant_message(step: AtifStep) -> ChatMessage:
    """An agent step's text, reasoning and the tool calls that have a result."""
    answered = {result.tool_call_id for result in step_tool_results(step=step)}
    tool_calls = [
        ChatToolCall(
            id=call.tool_call_id,
            type="function",
            function=ChatFunctionCall(
                name=call.function_name,
                arguments=orjson.dumps(call.arguments).decode("utf-8"),
            ),
        )
        for call in step.tool_calls or []
        if call.tool_call_id in answered
    ]
    return ChatMessage(
        role="assistant",
        content=step.message,
        reasoning_content=step.reasoning_content,
        tool_calls=tool_calls or None,
        tool_call_id=None,
        name=None,
        step_id=step.step_id,
        is_copied_context=step.is_copied_context is True,
    )


def _tool_messages(step: AtifStep) -> list[ChatMessage]:
    """One message per tool result of an agent step, named after the call it answers."""
    return [
        ChatMessage(
            role="tool",
            content=result.content,
            reasoning_content=None,
            tool_calls=None,
            tool_call_id=result.tool_call_id,
            name=result.function_name,
            step_id=step.step_id,
            is_copied_context=step.is_copied_context is True,
        )
        for result in step_tool_results(step=step)
    ]
