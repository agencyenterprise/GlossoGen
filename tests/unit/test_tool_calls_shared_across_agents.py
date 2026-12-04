"""Two agents of a run that log the same ``call_id`` keep their own tool calls.

A provider numbers ``call_id`` within one agent's conversation, so player A and
player B can both make a call ``read_notifications:28``. Each reader that looks
up a call across the run must find that agent's call, not the other agent's.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic_ai.messages import ModelResponse, ToolCallPart

from glossogen.models.event import (
    LLMResponseReceived,
    RoundAdvanced,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
    StopReason,
    ToolCallInvoked,
    ToolResultReceived,
)
from glossogen.models.event_base import EventBase, TokenUsage
from glossogen.models.tool_definition import ToolCallRequest
from glossogen.run_derivation.run_jsonl_rewriter import insert_responses_cut_at_boundary
from glossogen.run_export.run_transcript import render_run_transcript
from glossogen.run_replay.message_history_builder import build_message_history
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.scenario_contract.platform_runner_prompts import platform_runner_prompts
from glossogen.server.runs.detail_reader import load_run_detail
from tests.fakes.local_app import write_event_log

SCENARIO = "signal_game"
SHARED_ID = "read_notifications:28"


def stamped(events: list[SimulationEvent]) -> list[SimulationEvent]:
    """Give each event a distinct increasing timestamp, in list order."""
    start = datetime(2026, 12, 1, tzinfo=UTC)
    out: list[SimulationEvent] = []
    for index, event in enumerate(events):
        assert isinstance(event, EventBase)
        out.append(event.model_copy(update={"timestamp": start + timedelta(seconds=index)}))
    return out


def started() -> SimulationStarted:
    return SimulationStarted(
        round_number=0,
        run_id=f"{SCENARIO}/1770000100",
        scenario_name=SCENARIO,
        scenario_description="",
        channel_ids=[],
        scenario_config={},
        provider="self-hosted",
    )


def invoked(agent_id: str, round_number: int) -> ToolCallInvoked:
    return ToolCallInvoked(
        round_number=round_number,
        agent_id=agent_id,
        call_id=SHARED_ID,
        tool_name="read_notifications",
        arguments={},
    )


def returned(agent_id: str, round_number: int, result: str) -> ToolResultReceived:
    return ToolResultReceived(
        round_number=round_number,
        agent_id=agent_id,
        tool_name="read_notifications",
        call_id=SHARED_ID,
        arguments={},
        result=result,
    )


def response(agent_id: str, round_number: int, text: str) -> LLMResponseReceived:
    return LLMResponseReceived(
        round_number=round_number,
        agent_id=agent_id,
        text=text,
        tool_calls=[
            ToolCallRequest(call_id=SHARED_ID, tool_name="read_notifications", arguments={})
        ],
        stop_reason=StopReason.TOOL_USE,
        usage=TokenUsage(
            input_tokens=1,
            output_tokens=1,
            reasoning_tokens=0,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
    )


async def test_run_detail_gives_each_agent_its_own_result(tmp_path: Path) -> None:
    """Player B calls with player A's id while A's call waits; each call keeps its result."""
    events = stamped(
        events=[
            started(),
            invoked(agent_id="player_a", round_number=1),
            invoked(agent_id="player_b", round_number=1),
            returned(agent_id="player_a", round_number=1, result="for a"),
            returned(agent_id="player_b", round_number=1, result="for b"),
            SimulationEnded(
                round_number=1,
                reason=RunStatus.SCENARIO_COMPLETE,
                total_messages=0,
                total_cost_usd=0.0,
            ),
        ]
    )
    run_dir = write_event_log(
        runs_dir=tmp_path,
        scenario_name=SCENARIO,
        run_dir_name="1770000100",
        events=list(events),
        extra_records=[],
    )

    detail = await load_run_detail(
        log_path=event_log_path(run_dir=run_dir, scenario_name=SCENARIO), children=[]
    )

    assert [(entry.sender_agent_id, entry.result) for entry in detail.tool_use] == [
        ("player_a", "for a"),
        ("player_b", "for b"),
    ]


def test_history_replay_reads_the_round_of_the_agents_own_call() -> None:
    """Player B's later call with the same id does not push player A's call past the cutoff."""
    events = stamped(
        events=[
            started(),
            invoked(agent_id="player_a", round_number=1),
            returned(agent_id="player_a", round_number=1, result="for a"),
            response(agent_id="player_a", round_number=1, text="A reads."),
            RoundAdvanced(trigger="idle", round_number=3),
            invoked(agent_id="player_b", round_number=3),
            returned(agent_id="player_b", round_number=3, result="for b"),
            response(agent_id="player_b", round_number=3, text="B reads."),
        ]
    )

    history = build_message_history(
        events=events,
        agent_id="player_a",
        system_prompt="play",
        runner_prompts=platform_runner_prompts(role_name="player"),
        target_timestamp=events[-1].timestamp,
        cutoff_round=2,
        tool_calls_only=False,
        channel_visibility={},
        history_floor_round=None,
        filter_below_round=None,
        split_parallel_tool_calls=False,
    )

    kept_calls = [
        part.tool_call_id
        for message in history
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    ]
    assert kept_calls == [SHARED_ID]


async def test_a_fork_keeps_the_cut_response_of_one_agent_when_another_used_its_id(
    tmp_path: Path,
) -> None:
    """Player B's whole turn before the cut does not hide player A's cut call."""
    before = stamped(
        events=[
            started(),
            invoked(agent_id="player_b", round_number=1),
            returned(agent_id="player_b", round_number=1, result="for b"),
            response(agent_id="player_b", round_number=1, text="B reads."),
            invoked(agent_id="player_a", round_number=1),
            RoundAdvanced(trigger="idle", round_number=2),
        ]
    )
    head = b"".join(event.model_dump_json().encode() + b"\n" for event in before)
    after = response(agent_id="player_a", round_number=1, text="A reads.")
    source = tmp_path / "source.jsonl"
    source.write_bytes(head + after.model_dump_json().encode() + b"\n")
    copy = tmp_path / "copy.jsonl"
    copy.write_bytes(head)

    inserted = await insert_responses_cut_at_boundary(
        source_log_path=source, log_path=copy, truncate_after_offset=len(head)
    )

    assert inserted == 1
    responses = [
        event
        for event in await load_events(log_path=copy)
        if isinstance(event, LLMResponseReceived)
    ]
    assert [event.agent_id for event in responses] == ["player_b", "player_a"]


def test_the_transcript_prints_each_call_after_its_own_agents_response() -> None:
    """Player B's call with the same id, which never ran, still prints and keeps its own text."""
    events = stamped(
        events=[
            started(),
            invoked(agent_id="player_a", round_number=1),
            returned(agent_id="player_a", round_number=1, result="for a"),
            response(agent_id="player_a", round_number=1, text="A reads."),
            response(agent_id="player_b", round_number=1, text="B reads."),
        ]
    )

    text = render_run_transcript(events=events)[-1].text

    assert text.index("[player_a writes]\nA reads.") < text.index(
        "[player_a calls] read_notifications"
    )
    assert "[player_b calls] read_notifications" in text
