"""A self-hosted seat's rebuilt history holds one tool call per model turn.

vLLM's tool parsers reject a request whose history has a turn with more than one
tool call, so a history rebuilt for a self-hosted seat splits each parallel turn
into one response per call, each followed by its own result. Replace-agent and
cross-run replace-agent turn the split on from the manifest's provider; a hosted
provider keeps the turn whole. Nothing fails before launch when the wiring
breaks: the fork starts and its first request to the vLLM server is refused.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import orjson
import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
)

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    LLMResponseReceived,
    RoundAdvanced,
    SimulationEvent,
    SimulationStarted,
    StopReason,
    ToolCallInvoked,
    ToolResultReceived,
)
from glossogen.models.event_base import EventBase, TokenUsage
from glossogen.models.thinking_part_record import ThinkingPartRecord
from glossogen.models.tool_definition import ToolCallRequest
from glossogen.run_replay.message_history_builder import build_message_history
from glossogen.run_replay.resume_state_loader import (
    ForkProgress,
    ReplaceManifestInfo,
    load_resume_state,
    rebuild_fork_state,
    seeded_seat_filters,
)
from glossogen.run_storage.cross_run_replace_manifest import (
    CROSS_RUN_REPLACE_MANIFEST_FILENAME,
    CrossRunReplaceManifest,
)
from glossogen.scenario_contract.platform_runner_prompts import platform_runner_prompts

_AGENT = "seat"
_FIRST = ToolCallRequest(call_id="call-a", tool_name="record_finding", arguments={"finding": "a"})
_SECOND = ToolCallRequest(call_id="call-b", tool_name="record_finding", arguments={"finding": "b"})


def _stamped(events: list[SimulationEvent]) -> list[SimulationEvent]:
    """Give each event a distinct increasing timestamp, in list order."""
    start = datetime(2026, 8, 1, tzinfo=UTC)
    stamped: list[SimulationEvent] = []
    for index, event in enumerate(events):
        assert isinstance(event, EventBase)
        stamped.append(event.model_copy(update={"timestamp": start + timedelta(seconds=index)}))
    return stamped


def _started() -> SimulationStarted:
    return SimulationStarted(
        round_number=0,
        run_id="smoke/1",
        scenario_name="smoke",
        scenario_description="",
        channel_ids=["link"],
        scenario_config={"round_count": 3},
        provider="anthropic",
    )


def _registered() -> AgentRegistered:
    return AgentRegistered(
        round_number=0,
        agent_id=_AGENT,
        role_name="Seat",
        system_prompt="do things",
        channel_ids=["link"],
        tool_names=["record_finding"],
        model="scripted",
        provider="anthropic",
        model_settings=AgentModelSettings(max_tokens=1024),
    )


def _invoked(call: ToolCallRequest) -> ToolCallInvoked:
    return ToolCallInvoked(
        round_number=1,
        agent_id=_AGENT,
        call_id=call.call_id,
        tool_name=call.tool_name,
        arguments=call.arguments,
    )


def _result(call: ToolCallRequest) -> ToolResultReceived:
    return ToolResultReceived(
        round_number=1,
        agent_id=_AGENT,
        call_id=call.call_id,
        tool_name=call.tool_name,
        arguments=call.arguments,
        result=f"recorded {call.call_id}",
    )


def _response(calls: list[ToolCallRequest]) -> LLMResponseReceived:
    return LLMResponseReceived(
        round_number=1,
        agent_id=_AGENT,
        thinking="Two findings at once.",
        thinking_parts=[
            ThinkingPartRecord(
                content="Two findings at once.",
                id=None,
                signature="sig",
                provider_name="anthropic",
            )
        ],
        text="Recording both.",
        tool_calls=calls,
        stop_reason=StopReason.TOOL_USE,
        usage=TokenUsage(
            input_tokens=1,
            output_tokens=1,
            reasoning_tokens=0,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
    )


def _parallel_turn() -> list[SimulationEvent]:
    """One model turn in round 1 that made two tool calls, both of which returned."""
    return [
        _invoked(call=_FIRST),
        _invoked(call=_SECOND),
        _result(call=_FIRST),
        _result(call=_SECOND),
        _response(calls=[_FIRST, _SECOND]),
    ]


def _history(events: list[SimulationEvent], split: bool) -> list[ModelMessage]:
    stamped = _stamped(events=events)
    return build_message_history(
        events=stamped,
        agent_id=_AGENT,
        system_prompt="do things",
        runner_prompts=platform_runner_prompts(role_name="Seat"),
        target_timestamp=stamped[-1].timestamp,
        cutoff_round=None,
        tool_calls_only=False,
        channel_visibility={},
        history_floor_round=None,
        filter_below_round=None,
        split_parallel_tool_calls=split,
    )


def _shape(history: list[ModelMessage]) -> list[tuple[str, list[str]]]:
    """Each message after the opening request as its kind and its parts, named.

    A thinking part reads ``thinking``, a text part ``text``, a call ``call:<id>``
    and a tool result ``return:<id>``.
    """
    shape: list[tuple[str, list[str]]] = []
    for message in history:
        parts: list[str] = []
        for part in message.parts:
            if isinstance(part, ThinkingPart):
                parts.append("thinking")
            elif isinstance(part, TextPart):
                parts.append("text")
            elif isinstance(part, ToolCallPart):
                parts.append(f"call:{part.tool_call_id}")
            elif isinstance(part, ToolReturnPart):
                parts.append(f"return:{part.tool_call_id}")
            elif isinstance(part, SystemPromptPart):
                parts.append("system")
            else:
                parts.append(type(part).__name__)
        if isinstance(message, ModelResponse):
            shape.append(("response", parts))
        else:
            assert isinstance(message, ModelRequest)
            shape.append(("request", parts))
    return shape[1:]


def test_a_split_history_gives_each_parallel_call_its_own_turn_and_result() -> None:
    """The turn's thinking and text stay with its first call."""
    history = _history(events=[_started(), *_parallel_turn()], split=True)

    assert _shape(history=history) == [
        ("response", ["thinking", "text", "call:call-a"]),
        ("request", ["return:call-a"]),
        ("response", ["call:call-b"]),
        ("request", ["return:call-b"]),
    ]


def test_an_unsplit_history_keeps_the_parallel_turn_whole() -> None:
    history = _history(events=[_started(), *_parallel_turn()], split=False)

    assert _shape(history=history) == [
        ("response", ["thinking", "text", "call:call-a", "call:call-b"]),
        ("request", ["return:call-a", "return:call-b"]),
    ]


def test_a_single_call_turn_is_the_same_split_or_not() -> None:
    events: list[SimulationEvent] = [
        _started(),
        _invoked(call=_FIRST),
        _result(call=_FIRST),
        _response(calls=[_FIRST]),
    ]

    assert _shape(history=_history(events=events, split=True)) == _shape(
        history=_history(events=events, split=False)
    )


def _replace_info(replacement_provider: str | None) -> ReplaceManifestInfo:
    """A replace-agent manifest that swaps the seat in at round 2."""
    return ReplaceManifestInfo(
        replaced_agent_id=_AGENT,
        channel_visibility={},
        history_floor_round=None,
        target_event_id="e-anchor",
        entry_round=2,
        replacement_provider=replacement_provider,
    )


def _played_round_one() -> list[SimulationEvent]:
    """A source that played one parallel turn in round 1 and advanced into round 2."""
    return _stamped(
        events=[
            _started(),
            _registered(),
            RoundAdvanced(round_number=1, trigger="simulation_start"),
            *_parallel_turn(),
            RoundAdvanced(event_id="e-anchor", round_number=2, trigger="all_agents_idle"),
        ]
    )


async def _replaced_seat_shape(replacement_provider: str | None) -> list[tuple[str, list[str]]]:
    manifest_info = _replace_info(replacement_provider=replacement_provider)
    state = rebuild_fork_state(
        events=_played_round_one(),
        manifest_info=manifest_info,
        progress=ForkProgress.PRISTINE,
        agent_filters=await seeded_seat_filters(manifest_info=manifest_info),
    )
    return _shape(history=state.agent_message_histories[_AGENT])


async def test_a_self_hosted_replacement_is_seeded_with_one_call_per_turn() -> None:
    """The replaced seat keeps only its predecessor's calls, split for vLLM."""
    shape = await _replaced_seat_shape(replacement_provider=Provider.SELF_HOSTED.value)

    assert shape == [
        ("response", ["call:call-a"]),
        ("request", ["return:call-a"]),
        ("response", ["call:call-b"]),
        ("request", ["return:call-b"]),
    ]


@pytest.mark.parametrize("replacement_provider", [Provider.ANTHROPIC.value, None])
async def test_a_hosted_replacement_is_seeded_with_the_parallel_turn_whole(
    replacement_provider: str | None,
) -> None:
    shape = await _replaced_seat_shape(replacement_provider=replacement_provider)

    assert shape == [
        ("response", ["call:call-a", "call:call-b"]),
        ("request", ["return:call-a", "return:call-b"]),
    ]


@pytest.mark.parametrize(
    ("imported_provider", "expected_shape"),
    [
        (
            Provider.SELF_HOSTED.value,
            [
                ("response", ["thinking", "text", "call:call-a"]),
                ("request", ["return:call-a"]),
                ("response", ["call:call-b"]),
                ("request", ["return:call-b"]),
            ],
        ),
        (
            Provider.ANTHROPIC.value,
            [
                ("response", ["thinking", "text", "call:call-a", "call:call-b"]),
                ("request", ["return:call-a", "return:call-b"]),
            ],
        ),
    ],
)
async def test_an_imported_agent_is_split_only_for_a_self_hosted_model(
    tmp_path: Path,
    imported_provider: str,
    expected_shape: list[tuple[str, list[str]]],
) -> None:
    """A cross-run fork rebuilds the imported seat from source B's log, split for vLLM only."""
    imported_path = tmp_path / "imported_history_source.jsonl"
    imported_path.write_bytes(
        b"".join(event.model_dump_json().encode() + b"\n" for event in _played_round_one())
    )
    manifest = CrossRunReplaceManifest(
        source_a_run_id="smoke/1",
        source_a_run_dir="/runs/smoke/1",
        source_b_run_id="smoke/2",
        source_b_run_dir="/runs/smoke/2",
        imported_history_source=imported_path.name,
        round_start=2,
        rounds_after_swap=0,
        target_event_id="e-anchor",
        source_b_round_end=1,
        source_b_cutoff_event_id="e-anchor",
        replaced_agent_id=_AGENT,
        imported_model="qwen",
        imported_provider=imported_provider,
        channels_with_visible_history=[],
        blocked_tool_call_channels=[],
        replaced_at=1_700_000_000.0,
    )
    (tmp_path / CROSS_RUN_REPLACE_MANIFEST_FILENAME).write_bytes(
        orjson.dumps(manifest.model_dump())
    )

    state = await load_resume_state(run_dir=tmp_path, events=_played_round_one())

    assert _shape(history=state.agent_message_histories[_AGENT]) == expected_shape
