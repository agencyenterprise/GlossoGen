"""Agent trajectories as an Inspect-format log, which Docent imports with Upload Inspect Log.

Each ATIF trajectory becomes one sample, and each sample holds one agent's messages
in Inspect's chat message shape. The log holds the fields that Docent's Inspect
importer reads: ``samples``, and each sample's ``id``, ``epoch``, ``messages`` and
``metadata``. Inspect's own tools need more fields than these and do not open it.
"""

import io
from typing import IO, Annotated, Any, Literal

from pydantic import BaseModel, Field

from glossogen.atif_export.atif_models import AtifStep, AtifStepSource, AtifTrajectory
from glossogen.atif_export.step_tool_results import step_tool_results

INSPECT_LOG_FILE_NAME = "inspect_log.json"


class InspectContentText(BaseModel):
    """Text that a model wrote."""

    type: Literal["text"] = "text"
    text: str


class InspectContentReasoning(BaseModel):
    """Reasoning that a model returned."""

    type: Literal["reasoning"] = "reasoning"
    reasoning: str


class InspectToolCall(BaseModel):
    """One tool call in an assistant message."""

    id: str
    type: Literal["function"] = "function"
    function: str
    arguments: dict[str, Any]


class InspectSystemMessage(BaseModel):
    """A system prompt, or a context compaction summary."""

    role: Literal["system"] = "system"
    content: str
    metadata: dict[str, Any]


class InspectUserMessage(BaseModel):
    """A prompt that the runner gave the agent."""

    role: Literal["user"] = "user"
    content: str
    metadata: dict[str, Any]


class InspectAssistantMessage(BaseModel):
    """One model response: its reasoning, text and tool calls."""

    role: Literal["assistant"] = "assistant"
    content: list[InspectContentReasoning | InspectContentText]
    tool_calls: list[InspectToolCall] | None
    model: str | None
    metadata: dict[str, Any]


class InspectToolMessage(BaseModel):
    """The result of one tool call."""

    role: Literal["tool"] = "tool"
    content: str
    tool_call_id: str
    function: str
    metadata: dict[str, Any]


InspectMessage = Annotated[
    InspectSystemMessage | InspectUserMessage | InspectAssistantMessage | InspectToolMessage,
    Field(discriminator="role"),
]


class InspectSample(BaseModel):
    """One agent's trajectory through one run, as one sample."""

    id: str
    epoch: int
    messages: list[InspectMessage]
    metadata: dict[str, Any]


class InspectLog(BaseModel):
    """An Inspect-format log holding one sample per trajectory."""

    samples: list[InspectSample]


def build_inspect_samples(trajectories: list[AtifTrajectory]) -> list[InspectSample]:
    """One sample per trajectory, in the order given."""
    return [_build_sample(trajectory=trajectory) for trajectory in trajectories]


class InspectLogWriter:
    """Writes an Inspect log to a binary stream, one batch of samples at a time.

    A log of thousands of runs is several gigabytes, so the raw export writes each
    run's samples as soon as they are built rather than holding the whole log.
    ``close`` ends the JSON; the stream stays open.
    """

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream = stream
        self._sample_count = 0
        stream.write(b'{"samples":[')

    def write_samples(self, samples: list[InspectSample]) -> None:
        """Append samples to the log, with unset optional fields omitted."""
        for sample in samples:
            if self._sample_count > 0:
                self._stream.write(b",")
            self._stream.write(sample.model_dump_json(exclude_none=True).encode("utf-8"))
            self._sample_count += 1

    def close(self) -> None:
        """End the log's JSON."""
        self._stream.write(b"]}")


def serialize_inspect_log(log: InspectLog) -> str:
    """The log as JSON, with unset optional fields omitted."""
    buffer = io.BytesIO()
    writer = InspectLogWriter(stream=buffer)
    writer.write_samples(samples=log.samples)
    writer.close()
    return buffer.getvalue().decode("utf-8")


def _build_sample(trajectory: AtifTrajectory) -> InspectSample:
    """A trajectory's steps as messages, with the run, agent and model as metadata."""
    messages: list[InspectMessage] = []
    for step in trajectory.steps:
        messages.extend(_step_messages(step=step))
    return InspectSample(
        id=trajectory.trajectory_id,
        epoch=1,
        messages=messages,
        metadata={
            "glossogen_run": trajectory.session_id,
            "scenario": trajectory.extra["scenario_name"],
            "agent_id": trajectory.agent.extra["agent_id"],
            "model": trajectory.agent.model_name,
            "provider": trajectory.agent.extra["provider"],
            "generation": trajectory.extra["generation"],
            "scenario_config": trajectory.extra["scenario_config"],
        },
    )


def _step_messages(step: AtifStep) -> list[InspectMessage]:
    """A system or user step as one message; an agent step as its response and its results."""
    metadata = _step_metadata(step=step)
    if step.source == AtifStepSource.SYSTEM:
        return [InspectSystemMessage(content=step.message, metadata=metadata)]
    if step.source == AtifStepSource.USER:
        return [InspectUserMessage(content=step.message, metadata=metadata)]
    return [_assistant_message(step=step, metadata=metadata), *_tool_messages(step=step)]


def _step_metadata(step: AtifStep) -> dict[str, Any]:
    """The step's id, whether it is copied context, and the step's own ``extra``."""
    return {
        "step_id": step.step_id,
        "is_copied_context": step.is_copied_context is True,
        **step.extra,
    }


def _assistant_message(step: AtifStep, metadata: dict[str, Any]) -> InspectAssistantMessage:
    """An agent step's reasoning, text and tool calls."""
    content: list[InspectContentReasoning | InspectContentText] = []
    if step.reasoning_content:
        content.append(InspectContentReasoning(reasoning=step.reasoning_content))
    if step.message:
        content.append(InspectContentText(text=step.message))
    tool_calls = None
    if step.tool_calls:
        tool_calls = [
            InspectToolCall(
                id=call.tool_call_id, function=call.function_name, arguments=call.arguments
            )
            for call in step.tool_calls
        ]
    return InspectAssistantMessage(
        content=content,
        tool_calls=tool_calls,
        model=step.model_name,
        metadata=metadata,
    )


def _tool_messages(step: AtifStep) -> list[InspectToolMessage]:
    """One message per tool result of an agent step, named after the call it answers."""
    return [
        InspectToolMessage(
            content=result.content,
            tool_call_id=result.tool_call_id,
            function=result.function_name,
            metadata={"step_id": step.step_id},
        )
        for result in step_tool_results(step=step)
    ]
